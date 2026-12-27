"""Compare frozen device rows and invalidate dependent reviews before reuse."""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any
from dataclasses import dataclass, field

from .devices import DeviceSnapshot
from .mappings import resolve_mappings
from .model import DeviceKey, Draft, Issue, ObjectKind, error, issue, key_order, pointer, sorted_issues
from .model_v2 import PlainObjectKey
from .structure import objects_by_id
from .validation import confirmation_issues


@dataclass(frozen=True)
class DeviceChange:
    key: DeviceKey
    before: dict[str, str]
    after: dict[str, str]
    kind: str


@dataclass(frozen=True)
class ObjectChange:
    object_type: str
    object_id: str
    before: dict | None
    after: dict | None
    key: Any = None


@dataclass(frozen=True)
class DeviceComparison:
    previous_sha256: str
    current_sha256: str
    device_changes: tuple[DeviceChange, ...]
    index_order_changed: bool
    affected_ids: dict[str, tuple[str, ...]]
    affected_exclusions: tuple[DeviceKey, ...]
    working_copy: Draft
    object_changes: tuple[ObjectChange, ...] = ()
    issues: tuple[Issue, ...] = field(default_factory=tuple)
    scope_changed: bool = False
    affected_keys: tuple[PlainObjectKey, ...] = ()


_KINDS = ("mapping", "node", "edge")
_REVIEW_FIELDS = ("evidence", "owner", "effective_from", "context")
_BUSINESS_FIELDS = {
    "mapping": ("node_id", "process_area", "mode", "selected_keys"),
    "node": ("kind", "line", "binding_status"),
    "edge": ("from_id", "to_id", "kind", "route_status"),
}


def _business(kind, obj):
    result = obj.model_dump(include=set(_BUSINESS_FIELDS[kind] + _REVIEW_FIELDS))
    if kind == "mapping":
        result["selected_keys"] = sorted(result["selected_keys"], key=lambda k: (k["plc"], k["tag"]))
    if kind == "node" and obj.binding_status == "not_required":
        result["note"] = obj.note
    return result


def _device_diff(before, after):
    def rows_by_key(snapshot):
        rows = defaultdict(dict)
        for row in snapshot.rows:
            rows[row.key][row.process_area] = row.rb_index
        return rows

    old_rows, new_rows = rows_by_key(before), rows_by_key(after)
    changes = []
    for key in sorted(old_rows.keys() | new_rows.keys(), key=key_order):
        old, new = old_rows.get(key, {}), new_rows.get(key, {})
        if old == new:
            continue
        if not old:
            kind = "added"
        elif not new:
            kind = "removed"
        elif old.keys() != new.keys():
            kind = "source_labels"
        else:
            kind = "display"
        changes.append(DeviceChange(key, dict(sorted(old.items())), dict(sorted(new.items())), kind))
    order_changed = [(row.process_area, row.key) for row in before.rows] != [
        (row.process_area, row.key) for row in after.rows
    ]
    return changes, order_changed


def _shrink_scope(work, reset, *, clear):
    if clear:
        for kind in _KINDS:
            setattr(work.scope, f"{kind}_ids", [])
        work.scope.purpose = "candidate"
        return
    retained_nodes = set(work.scope.node_ids) - reset["node"]
    work.scope.node_ids = [nid for nid in work.scope.node_ids if nid in retained_nodes]
    mappings = objects_by_id(work, "mapping")
    work.scope.mapping_ids = [mid for mid in work.scope.mapping_ids
                              if mid not in reset["mapping"] and mappings[mid][1].node_id in retained_nodes]
    edges = objects_by_id(work, "edge")
    work.scope.edge_ids = [eid for eid in work.scope.edge_ids if eid not in reset["edge"]
                           and {edges[eid][1].from_id, edges[eid][1].to_id} <= retained_nodes]
    if work.scope.purpose == "confirmed" and not work.scope.node_ids:
        work.scope.purpose = "candidate"


def _requested_confirmations(confirm, current):
    if confirm is None:
        return {}
    if not isinstance(confirm, Mapping):
        raise error("FORMAT_INVALID", "/confirm", "Expected confirmation IDs grouped by object type",
                    "Supply a mapping from node, edge or mapping to a collection of IDs")
    result = {}
    for kind, values in confirm.items():
        if kind not in _KINDS:
            raise error("FORMAT_INVALID", "/confirm", f"Unknown confirmation kind {kind!r}",
                        "Use node, edge or mapping")
        path = pointer("confirm", kind)
        if not isinstance(values, Iterable) or isinstance(values, (str, bytes, bytearray, Mapping)):
            raise error("FORMAT_INVALID", path, "Expected a collection of confirmation IDs",
                        "Supply each ID as a separate item")
        ids = set()
        for identity in values:
            if not isinstance(identity, str) or not identity.strip():
                raise error("FORMAT_INVALID", path, "Confirmation ID must be a nonblank string",
                            "Supply the stable ID of a model object")
            if identity not in current[kind]:
                raise error("REF_MISSING", path, f"Confirmation ID {identity!r} is absent from the draft",
                            "Select an existing object in this draft")
            ids.add(identity)
        result[kind] = ids
    return result


def reconcile_draft(original: Draft, edited: Draft, snapshot: DeviceSnapshot, *,
                    confirm: Mapping[ObjectKind, Iterable[str]] | None = None,
                    incomparable: Issue | None = None) -> DeviceComparison:
    """Reconcile a structurally valid edit against its actual persisted revision."""
    work = edited.model_copy(deep=True)
    baseline = DeviceSnapshot(original.device_sha256, tuple(original.device_index))
    if incomparable is None and baseline.sha256 == snapshot.sha256 and baseline.rows != snapshot.rows:
        incomparable = issue("BASELINE_MISSING", "device", None, "/device_index",
                             "Stored device index differs from identical configuration bytes",
                             "Rebuild a pending draft or recover a usable backup")
    invalid_baseline = incomparable is not None
    changed, order_changed = _device_diff(baseline, snapshot)
    previous = {kind: objects_by_id(original, kind) for kind in _KINDS}
    current = {kind: objects_by_id(work, kind) for kind in _KINDS}
    requested = _requested_confirmations(confirm, current)
    before = resolve_mappings(original, baseline)
    previous_exclusions = {item.key for item in original.excluded_keys}
    updated_exclusions = [
        row for row in work.excluded_keys
        if row.key in previous_exclusions
        and (invalid_baseline or baseline.labels_for(row.key) != snapshot.labels_for(row.key))
    ]
    affected_exclusions = {exclusion.key for exclusion in updated_exclusions}
    work.excluded_keys = [row for row in work.excluded_keys if row.key not in affected_exclusions]
    after = resolve_mappings(work, snapshot)
    reset = {kind: set() for kind in _KINDS}
    issues = []
    semantic_nodes = set()
    for kind in _KINDS:
        for identity in sorted(previous[kind].keys() | current[kind].keys()):
            old_item = previous[kind].get(identity)
            new_item = current[kind].get(identity)
            old = old_item[1] if old_item else None
            new = new_item[1] if new_item else None
            manually_revoked = (old is not None and new is not None
                                and old.review_status == "confirmed" and new.review_status == "draft"
                                and identity not in requested.get(kind, ()))
            if manually_revoked:
                reset[kind].add(identity)
                if kind == "mapping":
                    reset["node"].add(new.node_id)
            if old is None or new is None or _business(kind, old) != _business(kind, new):
                reset[kind].add(identity)
                if kind == "mapping":
                    reset["node"].update(item.node_id for item in (old, new) if item is not None)
                if kind == "node" and (old is None or new is None or
                                       any(getattr(old, field) != getattr(new, field)
                                           for field in _BUSINESS_FIELDS["node"])):
                    semantic_nodes.add(identity)

    for mid, (_, mapping) in current["mapping"].items():
        need_review = mid in after.invalid_mappings - before.invalid_mappings
        keys = before.mapping_keys.get(mid, ()) + after.mapping_keys.get(mid, ())
        alias_change = any(baseline.labels_for(key) != snapshot.labels_for(key) for key in keys)
        selection_lost = mapping.mode == "selected" and any(
            mapping.process_area in baseline.labels_for(key)
            and mapping.process_area not in snapshot.labels_for(key)
            for key in mapping.selected_keys
        )
        if invalid_baseline or need_review or alias_change or selection_lost:
            reset["mapping"].add(mid)
            reset["node"].add(mapping.node_id)

    baseline_changed = False
    for name, kind in (("pre_start_ids", "node"), ("spray_ids", "node"),
                       ("stopped_spray_ids", "node"), ("conditional_edge_ids", "edge")):
        old_ids = set(getattr(original.baseline, name))
        new_ids = set(getattr(work.baseline, name))
        changed_ids = old_ids ^ new_ids
        baseline_changed |= bool(changed_ids)
        reset[kind].update(changed_ids)
        if kind == "node":
            semantic_nodes.update(changed_ids)
            if (old_ids | new_ids) & semantic_nodes:
                baseline_changed = True

    context_changed = (original.scope.context, original.scope.as_of) != (work.scope.context, work.scope.as_of)
    clear_scope = invalid_baseline or baseline_changed or context_changed
    if context_changed or invalid_baseline:
        for kind in _KINDS:
            reset[kind].update(current[kind])
    if incomparable is not None:
        issues.append(incomparable)
    for oid, (_, edge) in current["edge"].items():
        if {edge.from_id, edge.to_id} & semantic_nodes:
            reset["edge"].add(oid)

    for kind in _KINDS:
        for identity, (_, item) in current[kind].items():
            was_confirmed = (
                identity in previous[kind] and previous[kind][identity][1].review_status == "confirmed"
            )
            if identity in reset[kind] or not was_confirmed:
                item.review_status = "draft"

    for kind in _KINDS:
        for identity in sorted(requested.get(kind, ())):
            current_item = current[kind].get(identity)
            if current_item is None or identity in reset[kind] or identity not in previous[kind]:
                issues.append(issue("REVIEW_REQUIRED", kind, identity, "",
                                    "Confirm a previously saved and unchanged object",
                                    "Save changes before requesting confirmation"))
                continue
            index, obj = current_item
            path = pointer({"mapping": "mappings", "node": "nodes", "edge": "edges"}[kind], index)
            problems = confirmation_issues(obj, kind, identity, path, work.scope)
            ready = True
            if kind == "mapping":
                ready = identity not in after.invalid_mappings and (
                    current["node"][obj.node_id][1].binding_status == "mapped"
                )
            elif kind == "node":
                ready = obj.binding_status != "pending" and identity not in after.invalid_nodes and all(
                    mapping.review_status == "confirmed" and not confirmation_issues(
                        mapping, "mapping", mid, path, work.scope
                    )
                    for mid, (_, mapping) in current["mapping"].items() if mapping.node_id == identity
                )
            else:
                ready = all(current["node"][nid][1].review_status == "confirmed"
                            and nid not in after.invalid_nodes
                            and not confirmation_issues(
                                current["node"][nid][1], "node", nid, path, work.scope
                            ) for nid in (obj.from_id, obj.to_id))
            if not ready:
                problems.append(issue("REVIEW_REQUIRED", kind, identity, path,
                                      "Required binding reviews are incomplete",
                                      "Confirm device mappings, then nodes, then edge endpoints"))
            if problems:
                issues.extend(problems)
            else:
                obj.review_status = "confirmed"

    # Preserve invalid requested scopes so validation can explain them. Only contract
    # a confirmed range when at least one previously selected item lost its review.
    if clear_scope or (work.scope.purpose == "confirmed" and any(
        reset[kind].intersection(getattr(work.scope, f"{kind}_ids")) for kind in _KINDS
    )):
        _shrink_scope(work, reset, clear=clear_scope)
    work.device_sha256 = snapshot.sha256
    work.device_index = list(snapshot.rows)
    affected = {}
    object_changes = []
    for kind in _KINDS:
        lost_scope = set(getattr(original.scope, f"{kind}_ids")) - set(getattr(work.scope, f"{kind}_ids"))
        affected[kind] = tuple(sorted(reset[kind] | lost_scope))
        for identity in sorted(previous[kind].keys() | current[kind].keys()):
            old_item = previous[kind].get(identity)
            new_item = current[kind].get(identity)
            old = old_item[1].model_dump() if old_item else None
            new = new_item[1].model_dump() if new_item else None
            if kind == "mapping":
                if old is not None:
                    old["resolved_keys"] = [key.model_dump() for key in before.mapping_keys[identity]]
                if new is not None:
                    new["resolved_keys"] = [key.model_dump() for key in after.mapping_keys[identity]]
            if old != new or identity in lost_scope:
                object_changes.append(
                    ObjectChange(kind, identity, old, new, key=PlainObjectKey(type=kind, id=identity)))
    affected_keys = tuple(sorted(
        (PlainObjectKey(type=kind, id=identity) for kind, ids in affected.items() for identity in ids),
        key=lambda item: (item.type, item.id)))
    return DeviceComparison(
        original.device_sha256, snapshot.sha256, tuple(changed), order_changed,
        affected,
        tuple(sorted(affected_exclusions, key=key_order)), work,
        tuple(object_changes), tuple(sorted_issues(issues)), original.scope != work.scope,
        affected_keys,
    )


def compare_devices(original: Draft, snapshot: DeviceSnapshot) -> DeviceComparison:
    """Prepare a working copy and report changes without mutating the persisted draft."""
    return reconcile_draft(original, original, snapshot)
