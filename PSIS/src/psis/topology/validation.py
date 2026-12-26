"""Scope checks, independent static safety constraints and publication checklist."""

from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .devices import DeviceSnapshot
from .mappings import MappingResolution, resolve_mappings
from .model import (
    Checklist, Draft, ExcludedObject, Issue, Release, TopologyError, issue,
    parse_document, pointer, sorted_issues,
)
from .structure import objects_by_id, structural_issues


def _external_issue(entry: Issue) -> bool:
    if entry.severity != "warning" or entry.object_id is not None:
        return False
    if entry.code == "BACKGROUND_MISSING":
        return entry.object_type == "layout" and entry.path == "/layout/background/path"
    return (entry.code == "DUPLICATE_SOURCE_ROW" and entry.object_type == "device"
            and entry.path.startswith("/config/") and len(entry.keys) == 1
            and len(entry.source_paths) == 2 and entry.source_paths[1] == entry.path)


@dataclass(frozen=True)
class ModelValidation:
    model: Draft | Release | None
    checklist: Checklist
    resolution: MappingResolution | None
    can_save: bool
    can_publish: bool
    permitted_node_ids: tuple[str, ...] = ()
    permitted_edge_ids: tuple[str, ...] = ()
    edge_exclusions: dict[str, str] | None = None
    read_only: bool = True

    @property
    def issues(self) -> list[Issue]:
        return self.checklist.issues


def confirmation_issues(obj, kind, oid, path, scope) -> list[Issue]:
    results = []
    if not obj.evidence or not obj.owner or not obj.owner.strip() or obj.effective_from is None:
        results.append(issue("EVIDENCE_MISSING", kind, oid, path,
                             "Confirmation needs evidence, an owner and an effective date",
                             "Save complete review evidence before confirming"))
    if obj.context != scope.context or (
        obj.effective_from is not None and obj.effective_from > scope.as_of
    ):
        results.append(issue("CONTEXT_MISMATCH", kind, oid, path,
                             "Review is outside the selected context or date",
                             "Select the matching baseline or review under the requested conditions"))
    return results


def _scope_issues(model, resolution):
    scope = model.scope
    if scope.purpose == "candidate":
        if scope.node_ids or scope.edge_ids or scope.mapping_ids:
            return [issue("SCOPE_OPEN", "scope", None, "/scope",
                          "Candidate scope requires three empty ID lists", "Clear the candidate range")]
        return []
    issues = []
    selected = {kind: set(getattr(scope, f"{kind}_ids")) for kind in ("node", "edge", "mapping")}
    if not selected["node"]:
        issues.append(issue("SCOPE_OPEN", "scope", None, "/scope/node_ids",
                            "Confirmed scope requires at least one node", "Select a reviewed node"))
    for kind in selected:
        indexed = objects_by_id(model, kind)
        for index, oid in enumerate(getattr(scope, f"{kind}_ids")):
            _, obj = indexed[oid]
            path = pointer("scope", f"{kind}_ids", index)
            if obj.review_status != "confirmed":
                issues.append(issue("REVIEW_REQUIRED", kind, oid, path, "Object requires review",
                                    "Confirm the stored object or remove it from the scope"))
            issues.extend(confirmation_issues(obj, kind, oid, path, scope))
            missing = set()
            if kind == "edge":
                missing = {obj.from_id, obj.to_id} - selected["node"]
            elif kind == "mapping":
                missing = {obj.node_id} - selected["node"]
            else:
                missing = {entry.mapping_id for entry in model.mappings
                           if entry.node_id == oid} - selected["mapping"]
            if missing:
                issues.append(issue(
                    "SCOPE_OPEN", kind, oid, path, "Confirmed scope omits required related objects",
                    "Include all mapped devices and both endpoints, or remove the dependent object",
                    related_ids=sorted(missing),
                ))
            if (kind == "node" and (obj.binding_status == "pending" or oid in resolution.invalid_nodes)
                    or kind == "mapping" and oid in resolution.invalid_mappings):
                issues.append(issue("REVIEW_REQUIRED", kind, oid, path,
                                    "Device binding requires review", "Resolve device ownership first"))
    return issues


def _outside_scope_issues(model):
    issues = []
    for kind, collection in (("node", "nodes"), ("edge", "edges"), ("mapping", "mappings")):
        selected = (set(getattr(model.scope, f"{kind}_ids"))
                    if model.scope.purpose == "confirmed" else set())
        for oid, (index, obj) in objects_by_id(model, kind).items():
            if oid in selected:
                continue
            path = pointer(collection, index)
            if obj.review_status == "draft":
                issues.append(issue("REVIEW_REQUIRED", kind, oid, f"{path}/review_status",
                                    "Object awaits confirmation", "Review the stored object",
                                    severity="review"))
            issues.extend(item.model_copy(update={"severity": "review"}) for item in
                          confirmation_issues(obj, kind, oid, path, model.scope))
    return issues


def _baseline_issues(model, permitted_edges):
    issues = []
    baseline = model.baseline
    starts = set(baseline.pre_start_ids)
    sprays = set(baseline.spray_ids)
    stopped = set(baseline.stopped_spray_ids)
    pending = set(baseline.conditional_edge_ids)
    nodes = {node.node_id: node for node in model.nodes}
    edges = {edge.edge_id: edge for edge in model.edges}

    def conflict(kind, oid, path, message, related_ids=()):
        issues.append(issue("BASELINE_CONFLICT", kind, oid, path, message,
                            "Reconcile the static baseline, evidence and edge permission",
                            related_ids=list(related_ids)))

    for oid in sorted(starts & sprays):
        conflict("node", oid, "/baseline", "A start and a spray booth must be different nodes")
    for oid in sorted(stopped - sprays):
        conflict("node", oid, "/baseline/stopped_spray_ids",
                 "A stopped booth must be listed as a spray booth")
    for oid in sorted(starts | sprays):
        if nodes[oid].line is None:
            conflict("node", oid, "/baseline", "Pre-spray starts and spray booths require line IDs")
    if model.scope.purpose == "confirmed":
        for oid in sorted(starts | sprays | stopped):
            if not nodes[oid].evidence:
                conflict("node", oid, "/baseline", "Static baseline role requires evidence")
        for oid in sorted(pending):
            if not edges[oid].evidence:
                conflict("edge", oid, "/baseline/conditional_edge_ids",
                         "Static conditional restriction requires evidence")

    adjacency = defaultdict(list)
    for edge in sorted(permitted_edges, key=lambda edge: edge.edge_id):
        adjacency[edge.from_id].append(edge)
        if edge.to_id in stopped:
            conflict("edge", edge.edge_id, "/baseline/stopped_spray_ids",
                     "Allowed edge enters a stopped spray booth", [edge.to_id])
        if edge.edge_id in pending:
            conflict("edge", edge.edge_id, "/baseline/conditional_edge_ids",
                     "Allowed edge is independently marked as awaiting permission")

    for start in sorted(starts.intersection(model.scope.node_ids)):
        queue = deque([(start, ())])
        visited = {start}
        while queue:
            current, path = queue.popleft()
            if current in sprays:
                if nodes[current].line != nodes[start].line:
                    conflict("node", current, "/baseline/spray_ids",
                             f"Pre-spray start {start!r} reaches first booth {current!r} on another line",
                             [start, current, *path])
                continue
            for edge in adjacency[current]:
                if edge.to_id not in visited:
                    visited.add(edge.to_id)
                    queue.append((edge.to_id, (*path, edge.edge_id)))
    return issues


def _background_issues(model, directory):
    if model.layout.background is None or directory is None:
        return []
    path = "/layout/background/path"
    try:
        root = Path(directory).resolve()
        source = (root / model.layout.background.path.replace("\\", "/")).resolve()
        if not source.is_relative_to(root):
            return [issue("PATH_INVALID", "layout", None, path, "Background resolves outside its root",
                          "Select an image inside the controlled background directory")]
        if source.is_file():
            return []
    except (OSError, RuntimeError) as exc:
        return [issue("PATH_INVALID", "layout", None, path, str(exc),
                      "Select an image inside the controlled background directory")]
    return [issue("BACKGROUND_MISSING", "layout", None, path, "Referenced background is unavailable",
                  "Restore the background file or change the retained reference", severity="warning")]


def _excluded_objects(model: Draft | Release) -> list[ExcludedObject]:
    excluded = []
    for kind in ("node", "edge", "mapping"):
        ids = set(getattr(model.scope, f"{kind}_ids"))
        indexed = objects_by_id(model, kind)
        for oid in sorted(indexed.keys() - ids):
            obj = indexed[oid][1]
            if model.scope.purpose == "candidate":
                reason = "candidate"
            elif obj.review_status != "confirmed":
                reason = "review_required"
            else:
                reason = "outside_scope"
            excluded.append(ExcludedObject(object_type=kind, object_id=oid, reason=reason))
    return sorted(excluded, key=lambda entry: (entry.object_type, entry.object_id))


def _checklist(items, excluded=(), unassigned=()):
    return Checklist(issues=sorted_issues(list(items)), excluded=list(excluded),
                     unassigned_keys=list(unassigned))


def validate_model(document: Draft | Release | bytes | dict | object, snapshot: DeviceSnapshot | None = None,
                   *, operation: Literal["preview", "save", "publish", "replay"] = "preview",
                   original: Draft | object | None = None,
                   background_root: str | Path | None = None,
                   confirm_keys=None,
                   withdraw_keys=None):
    """Validate the working document or independently recompute a release's frozen results."""
    from .model_v2 import DraftV2, ReleaseV2
    from .validation_v2 import validate_model_v2

    if operation not in ("preview", "save", "publish", "replay"):
        raise ValueError(f"Unknown validation operation {operation!r}")
    try:
        model = parse_document(document)
    except TopologyError as exc:
        return ModelValidation(None, _checklist(exc.issues), None, False, False)
    if isinstance(model, (DraftV2, ReleaseV2)):
        return validate_model_v2(
            document,
            snapshot,
            operation=operation,
            original=original,
            background_root=background_root,
            confirm_keys=confirm_keys,
            withdraw_keys=withdraw_keys,
        )
    if (operation == "replay" and not isinstance(model, Release) or
            operation in ("save", "publish") and not isinstance(model, Draft)):
        mismatch = issue("FORMAT_INVALID", "model", None, "/document_type",
                         f"Operation {operation!r} does not accept a {model.document_type!r} document",
                         "Provide the document type required by the operation")
        return ModelValidation(model, _checklist([mismatch]), None, False, False)
    structured = structural_issues(model)
    background = [] if isinstance(model, Release) else _background_issues(model, background_root)
    structure_errors = [entry for entry in background if entry.severity == "error"]
    if structured or structure_errors:
        return ModelValidation(model, _checklist(structured + background), None, False, False)

    source = DeviceSnapshot(model.device_sha256, tuple(model.device_index))
    input_change = []
    if isinstance(model, Draft):
        trusted = None
        if original is not None:
            try:
                trusted = parse_document(original)
            except TopologyError as exc:
                return ModelValidation(model, _checklist(exc.issues), None, False, False)
            if not isinstance(trusted, Draft) or (
                trusted.model_id, trusted.revision
            ) != (model.model_id, model.revision):
                problem = issue("REVISION_CONFLICT", "model", None, "/revision",
                                "Submitted draft identity or revision differs from the original",
                                "Reload the trusted saved draft before retrying")
                return ModelValidation(model, _checklist([problem]), None, False, False)
            trusted_issues = structural_issues(trusted)
            if trusted_issues:
                return ModelValidation(model, _checklist(trusted_issues), None, False, False)
        if operation == "publish" and trusted is not None and model != trusted:
            input_change.append(issue("REVISION_CONFLICT", "model", None, "/revision",
                                      "Publication requires the persisted revision as saved",
                                      "Save any edits before publishing a new revision"))
        if operation == "publish" and snapshot is None:
            input_change.append(issue("CONFIG_CHANGED", "device", None, "/device_sha256",
                                      "Publication requires a current device snapshot",
                                      "Read the source configuration again before publishing"))
        if trusted is not None and operation in ("preview", "save"):
            from .review import reconcile_draft

            source = snapshot or DeviceSnapshot(trusted.device_sha256, tuple(trusted.device_index))
            review = reconcile_draft(trusted, model, source)
            model = review.working_copy
            input_change.extend(review.issues)
        elif snapshot is not None:
            if snapshot.sha256 != source.sha256:
                input_change.append(issue("CONFIG_CHANGED", "device", None, "/device_sha256",
                                          "Current configuration has a different digest",
                                          "Compare and save a reviewed working copy first"))
            elif snapshot.rows != source.rows:
                input_change.append(issue("BASELINE_MISSING", "device", None, "/device_index",
                                          "Stored index disagrees with the same source bytes",
                                          "Restore a usable baseline or rebuild all confirmations"))
            else:
                source = snapshot
    resolution = resolve_mappings(model, source)
    scope = _scope_issues(model, resolution)
    allowed = [edge for edge in model.edges
               if edge.edge_id in model.scope.edge_ids and edge.route_status == "allowed"]
    baseline = _baseline_issues(model, allowed if not scope else [])
    conditional = [
        issue("ROUTE_CONDITIONAL", "edge", edge.edge_id, pointer("edges", idx, "route_status"),
              "Edge permission is conditional", "Verify the condition before permitting traffic",
              severity="review")
        for idx, edge in enumerate(model.edges) if edge.route_status == "conditional"
    ]
    problems = [*resolution.issues, *scope, *baseline, *conditional, *_outside_scope_issues(model)]
    checklist = _checklist([*problems, *input_change, *source.issues, *background],
                           _excluded_objects(model), resolution.unassigned_keys)
    blocked_input = any(entry.code in {"CONFIG_CHANGED", "BASELINE_MISSING", "REVISION_CONFLICT"}
                        for entry in input_change)
    scope_ok = model.scope.purpose == "confirmed" and not scope and not baseline and not blocked_input
    ownership_ok = all(entry.severity != "error" for entry in resolution.issues)
    can_publish = ownership_ok and not blocked_input and not scope and (
        not baseline or model.scope.purpose == "candidate"
    )
    if isinstance(model, Release):
        mismatches = []
        frozen_issues = [entry for entry in model.checklist.issues if not _external_issue(entry)]
        if (frozen_issues != sorted_issues(problems)
                or model.checklist.issues != sorted_issues(model.checklist.issues)):
            mismatches.append("/checklist/issues")
        if model.checklist.excluded != checklist.excluded:
            mismatches.append("/checklist/excluded")
        if model.checklist.unassigned_keys != checklist.unassigned_keys:
            mismatches.append("/checklist/unassigned_keys")
        for index, mapping in enumerate(model.mappings):
            if tuple(mapping.resolved_keys) != resolution.mapping_keys[mapping.mapping_id]:
                mismatches.append(pointer("mappings", index, "resolved_keys"))
        for path in mismatches:
            checklist.issues.append(issue("RELEASE_INCONSISTENT", "release", None, path,
                                          "Frozen value differs from the recomputed result",
                                          "Use an intact published release"))
        if not mismatches:
            checklist = model.checklist
        can_publish = can_publish and not mismatches
        scope_ok = scope_ok and can_publish

    edge_exclusions = {}
    for edge in model.edges:
        if model.scope.purpose == "candidate":
            edge_exclusions[edge.edge_id] = "candidate"
        elif not scope_ok:
            edge_exclusions[edge.edge_id] = "invalid_scope"
        elif edge.edge_id not in model.scope.edge_ids:
            edge_exclusions[edge.edge_id] = "outside_scope"
        elif edge.route_status != "allowed":
            edge_exclusions[edge.edge_id] = edge.route_status
    return ModelValidation(
        model, checklist, resolution, isinstance(model, Draft) and not blocked_input, can_publish,
        tuple(sorted(model.scope.node_ids)) if scope_ok else (),
        tuple(sorted(edge.edge_id for edge in allowed)) if scope_ok else (),
        edge_exclusions,
    )
