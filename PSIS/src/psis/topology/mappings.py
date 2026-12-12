"""Resolve independent mappings and reconcile physical device ownership."""

from collections import defaultdict
from dataclasses import dataclass

from .devices import DeviceSnapshot
from .model import DeviceKey, Draft, Issue, Release, issue, key_order, pointer, sorted_issues


@dataclass(frozen=True)
class MappingResolution:
    mapping_keys: dict[str, tuple[DeviceKey, ...]]
    node_keys: dict[str, tuple[DeviceKey, ...]]
    key_owners: dict[DeviceKey, tuple[str, ...]]
    node_point_counts: dict[str, int | None]
    label_bound_counts: dict[str, int]
    unassigned_keys: tuple[DeviceKey, ...]
    excluded_keys: tuple[DeviceKey, ...]
    invalid_mappings: frozenset[str]
    invalid_nodes: frozenset[str]
    issues: tuple[Issue, ...]


def resolve_mappings(model: Draft | Release, snapshot: DeviceSnapshot) -> MappingResolution:
    mapping_keys = {}
    key_owners = defaultdict(list)
    node_keys = defaultdict(set)
    node_mappings = defaultdict(list)
    invalid_mappings = set()
    invalid_nodes = set()
    issues = []
    mapping_rows = {}

    for index, mapping in enumerate(model.mappings):
        mid = mapping.mapping_id
        path = pointer("mappings", index)
        node_mappings[mapping.node_id].append(mid)
        mapping_rows[mid] = (mapping, path)
        available = snapshot.keys_for(mapping.process_area)
        if available is None:
            invalid_mappings.add(mid)
            issues.append(issue("LABEL_MISSING", "mapping", mid, f"{path}/process_area",
                                f"Source has no exact label {mapping.process_area!r}",
                                "Restore the source label or explicitly change the mapping"))
        if mapping.mode == "selected":
            available_keys = set(available or ())
            keys = []
            for key_index, key in enumerate(mapping.selected_keys):
                if key in available_keys:
                    keys.append(key)
                else:
                    invalid_mappings.add(mid)
                    labels = snapshot.labels_for(key)
                    issues.append(issue(
                        "KEY_OUTSIDE_LABEL", "mapping", mid, f"{path}/selected_keys/{key_index}",
                        f"Selected key unavailable under {mapping.process_area!r}; sources: {labels}",
                        "Review the retained selection and exact source labels", keys=[key],
                        source_paths=[snapshot.index_paths[label, key] for label in labels],
                    ))
        else:
            keys = list(available or ())
        mapping_keys[mid] = tuple(sorted(set(keys), key=key_order))
        node_keys[mapping.node_id].update(keys)
        for key in mapping_keys[mid]:
            key_owners[key].append(mid)

    for key, labels in sorted(snapshot.by_key.items(), key=lambda pair: key_order(pair[0])):
        owners = sorted(key_owners.get(key, ()))
        sources = [snapshot.index_paths[label, key] for label in labels]
        if len(labels) > 1:
            aliases = ", ".join(repr(label) for label in labels)
            issues.append(issue(
                "SOURCE_ALIAS", "device", None, sources[0],
                f"Key appears under multiple source labels: {aliases}",
                "Choose one physical owner and record the choice in mapping evidence",
                severity="review", related_ids=owners, keys=[key], source_paths=sources,
            ))
        if len(owners) > 1:
            invalid_mappings.update(owners)
            for mid in owners:
                issues.append(issue(
                    "KEY_OVERLAP", "mapping", mid, mapping_rows[mid][1],
                    "Physical key is assigned more than once", "Assign this key to only one mapping",
                    related_ids=owners, keys=[key], source_paths=sources,
                ))

    excluded = set()
    for index, exclusion in enumerate(model.excluded_keys):
        key = exclusion.key
        path = pointer("excluded_keys", index)
        owners = sorted(key_owners.get(key, ()))
        if key in snapshot.by_key:
            excluded.add(key)
        if owners or key not in snapshot.by_key:
            invalid_mappings.update(owners)
            issues.append(issue(
                "EXCLUSION_CONFLICT", "device", None, path,
                "Excluded key is also mapped" if owners else "Excluded key is missing from the source",
                "Review device ownership and the exclusion reason", related_ids=owners, keys=[key],
                source_paths=[snapshot.index_paths[label, key] for label in snapshot.labels_for(key)],
            ))

    point_counts = {}
    node_sets = {}
    for index, node in enumerate(model.nodes):
        nid = node.node_id
        path = pointer("nodes", index)
        mids = node_mappings[nid]
        keys = tuple(sorted(node_keys[nid], key=key_order))
        node_sets[nid] = keys
        binding_message = None
        if node.binding_status == "mapped":
            if not mids or not keys:
                binding_message = "Mapped node requires a mapping with at least one resolved key"
        elif mids:
            binding_message = "Only a mapped node may carry device mappings"
        elif node.binding_status == "not_required" and not node.note.strip():
            binding_message = "A node requiring no binding must explain the reason"
        if binding_message:
            invalid_nodes.add(nid)
            issues.append(issue("BINDING_INVALID", "node", nid, f"{path}/binding_status",
                                binding_message, "Correct this node's binding status, reason or mappings",
                                related_ids=sorted(mids)))
        if node.binding_status == "pending":
            issues.append(issue("PENDING_BINDING", "node", nid, f"{path}/binding_status",
                                "Device ownership is pending", "Resolve the equipment boundary",
                                severity="review"))
            if node.review_status == "confirmed":
                invalid_nodes.add(nid)
                issues.append(issue("REVIEW_REQUIRED", "node", nid, f"{path}/review_status",
                                    "A pending node must remain draft", "Restore draft review status"))
        if any(mid in invalid_mappings for mid in mids):
            invalid_nodes.add(nid)
        point_counts[nid] = (
            len(keys) if node.binding_status == "mapped" and nid not in invalid_nodes else None
        )

    unassigned = tuple(sorted(snapshot.by_key.keys() - key_owners.keys() - excluded, key=key_order))
    for key in unassigned:
        labels = snapshot.labels_for(key)
        paths = [snapshot.index_paths[label, key] for label in labels]
        issues.append(issue("UNASSIGNED_KEY", "device", None, paths[0],
                            "Key has no owner or exclusion", "Map the device or state an exclusion",
                            severity="review", keys=[key], source_paths=paths))
    return MappingResolution(
        mapping_keys=mapping_keys,
        node_keys=node_sets,
        key_owners={key: tuple(sorted(owners)) for key, owners in key_owners.items()},
        node_point_counts=point_counts,
        label_bound_counts={label: sum(key in key_owners for key in keys)
                            for label, keys in snapshot.by_label.items()},
        unassigned_keys=unassigned,
        excluded_keys=tuple(sorted(excluded, key=key_order)),
        invalid_mappings=frozenset(invalid_mappings),
        invalid_nodes=frozenset(invalid_nodes),
        issues=tuple(sorted_issues(issues)),
    )
