"""Unified 2.0 static validation, scope closure, D4 checks, permits and replay."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any, Literal

from .boundary_v2 import (
    BoundaryEvalResult,
    apply_boundary_replacements,
    evaluate_boundary_v2,
    parallel_channel_evidence_issues,
)
from .catalog_update import missing_code_issues
from .devices import DeviceSnapshot
from .mappings import MappingResolution, resolve_mappings
from .model import (
    DeviceKey,
    Draft,
    Issue,
    Release,
    TopologyError,
    key_order,
    parse_document,
    pointer,
    sorted_issues,
)
from .model_v2 import (
    BaselineBoundary,
    BoundaryReplacement,
    ChecklistV2,
    DraftV2,
    ExcludedObjectV2,
    FreezeV2,
    IssueV2,
    ObjectKey,
    PERMIT_VIEW_ORDER,
    PURPOSES,
    PermitDecision,
    PermitView,
    PermitViewName,
    PlainObjectKey,
    Purpose,
    PurposeKey,
    PurposePermissionKey,
    ReleaseV2,
    ReviewResult,
    StorageExitEntryEdgeKey,
    StorageExitEntryKey,
    StorageExitOwnerKey,
    StorageExitStatus,
    VersionRef,
    VersionedObjectKey,
    compute_release_v2_content_sha256,
    is_scope_empty_v2,
    issue_v2,
    normalize_object_key,
    object_key_order,
    scope_all_keys,
    sorted_issues_v2,
    upgrade_issue_to_v2,
)
from .structure_v2 import IndexV2, build_index_v2, structural_issues_v2


_ROUND_REL_KINDS = frozenset({"forward", "sequencing", "same_round"})
_NON_DELIVERY_STATION_RE = re.compile(
    r"(?<![0-9A-Z])(?:25IS(?:010|110|210)|32IS(?:015|010|130|230)|09IS(?:360|350)|K3IS230|K2IS165|K1IS225)(?![0-9A-Z])",
    re.IGNORECASE,
)
# E3 C09: station IDs are fixed to the four official off-line stations;
# locator must identify the station itself, not a generic reference to a station.
_OFFLINE_STATION_RE = re.compile(
    r"(?<![0-9A-Z])(?:K1IS135|K2IS075|K3IS140|1J440RB)(?![0-9A-Z])",
    re.IGNORECASE,
)
# An explicit event identifier can be used instead of an RFID station code.
# Generic phrases ("delivery_event", "event", "下线事件") alone are not IDs.
_DELIVERY_EVENT_ID_RE = re.compile(
    r"(?:event[_\s-]*id|事件\s*(?:ID|编号|代码))\s*[:=：]\s*([0-9A-Z][0-9A-Z_.-]*\d[0-9A-Z_.-]*|[0-9A-Z]+[-_.][0-9A-Z_.-]+)",
    re.IGNORECASE,
)
_FORMAL_DELIVERY_ROLE_KEYWORDS = (
    "正式下线",
    "下线口",
    "下线站",
    "下线事件",
    "下线测点",
    "交付测点",
    "交付点",
    "delivery_point",
    "delivery_station",
    "delivery_event",
    "off_line",
    "off-line",
    "offline_station",
)
_NON_DELIVERY_DISQUALIFIERS = (
    "仅免绑",
    "免绑定",
    "免绑声明",
    "not_required",
    "出环",
    "loop_exit",
    "下线延续",
    "continuation",
    "总装交接",
    "ga_handover",
    "不是",
    "并非",
    "非正式",
    "不属于",
    "不作为",
    "不算",
    "未确认",
    "待确认",
    "待核",
)
_NEGATED_ROLE_RE = re.compile(r"\b(?:not|never|no|unconfirmed|pending)\b|\bnon[- ]", re.IGNORECASE)


def _external_issue_v2(entry: IssueV2) -> bool:
    if entry.severity != "warning" or entry.object_id is not None:
        return False
    if entry.code == "BACKGROUND_MISSING":
        return entry.object_type == "layout" and entry.path == "/layout/background/path"
    return (
        entry.code == "DUPLICATE_SOURCE_ROW"
        and entry.object_type == "device"
        and entry.path.startswith("/config/")
        and len(entry.keys) == 1
        and len(entry.source_paths) == 2
        and entry.source_paths[1] == entry.path
    )


def _background_issues_v2(model: DraftV2 | ReleaseV2, directory: str | Path | None) -> list[IssueV2]:
    if model.layout.background is None or directory is None:
        return []
    path = "/layout/background/path"
    try:
        root = Path(directory).resolve()
        source = (root / model.layout.background.path.replace("\\", "/")).resolve()
        if not source.is_relative_to(root):
            return [
                issue_v2(
                    "PATH_INVALID",
                    "layout",
                    None,
                    path,
                    "Background resolves outside its root",
                    "Select an image inside the controlled background directory",
                    reason="background_path_escape",
                )
            ]
        if source.is_file():
            return []
    except (OSError, RuntimeError) as exc:
        return [
            issue_v2(
                "PATH_INVALID",
                "layout",
                None,
                path,
                str(exc),
                "Select an image inside the controlled background directory",
                reason="background_path_invalid",
            )
        ]
    return [
        issue_v2(
            "BACKGROUND_MISSING",
            "layout",
            None,
            path,
            "Referenced background is unavailable",
            "Restore the background file or change the retained reference",
            severity="warning",
            reason="background_missing",
        )
    ]


def confirmation_issues_v2(obj: Any, key: ObjectKey, path: str, scope: Any) -> list[IssueV2]:
    results: list[IssueV2] = []
    purpose = getattr(key, "purpose", None)
    version = getattr(key, "version", None)
    if not obj.evidence or not obj.owner or not obj.owner.strip() or obj.effective_from is None:
        results.append(
            issue_v2(
                "EVIDENCE_MISSING",
                key.type,
                key.id,
                path,
                "Confirmation needs evidence, a nonblank owner and an effective date",
                "Save complete review evidence before confirming",
                purpose=purpose,
                version=version,
                related_objects=[key],
                reason="evidence_missing",
            )
        )
    if obj.context != scope.context or (
        obj.effective_from is not None and obj.effective_from > scope.as_of
    ):
        results.append(
            issue_v2(
                "CONTEXT_MISMATCH",
                key.type,
                key.id,
                path,
                "Review is outside the selected context or effective date is after scope.as_of",
                "Select the matching baseline or review under the requested conditions",
                purpose=purpose,
                version=version,
                related_objects=[key],
                reason="context_mismatch",
            )
        )
    return results


def delivery_point_evidence_valid(role: Any, node: Any) -> bool:
    """Validate §2.2 & E3 C09 delivery_point evidence requirements (R10)."""
    if node.binding_status == "pending":
        return False
    if node.binding_status == "mapped":
        return bool(role.mapping_ids)
    # boundary + not_required allows mapping_ids=[] ONLY with BOTH:
    # 1. locatable formal off-line station or event (excluding loop-exit gateways & continuations), AND
    # 2. explicit formal off-line delivery business role substantiation (not exemption/GA-handover/loop-exit only).
    if node.kind != "boundary":
        return False
    for ev in role.evidence:
        combined = f"{ev.source} {ev.locator}"
        low = combined.lower()
        if (_NON_DELIVERY_STATION_RE.search(combined) or _NEGATED_ROLE_RE.search(combined)
                or any(bad in low for bad in _NON_DELIVERY_DISQUALIFIERS)):
            continue
        station = _OFFLINE_STATION_RE.search(ev.locator)
        event = _DELIVERY_EVENT_ID_RE.search(ev.locator)
        has_station_or_event = station is not None or event is not None
        # Remove the event identifier before looking for business-role terms;
        # an ID such as DELIVERY_EVENT-01 does not itself establish that role.
        role_text = _DELIVERY_EVENT_ID_RE.sub("", combined).lower()
        has_formal_role = any(kw in role_text for kw in _FORMAL_DELIVERY_ROLE_KEYWORDS)
        if has_formal_role and has_station_or_event:
            return True
    return False


def object_effective_issues_v2(
    key: ObjectKey,
    obj: Any,
    path: str,
    idx: IndexV2,
    resolution: MappingResolution,
    scope: Any,
    *,
    require_confirmed_flag: bool = True,
) -> list[IssueV2]:
    """Check whether `obj` has effective confirmation data under `scope`."""
    issues: list[IssueV2] = []
    purpose = getattr(key, "purpose", None)
    version = getattr(key, "version", None)

    if require_confirmed_flag and obj.review_status != "confirmed":
        issues.append(
            issue_v2(
                "REVIEW_REQUIRED",
                key.type,
                key.id,
                path,
                "Object requires confirmation",
                "Confirm the stored object or remove it from the scope",
                purpose=purpose,
                version=version,
                related_objects=[key],
                reason="not_confirmed",
            )
        )

    conf_issues = confirmation_issues_v2(obj, key, path, scope)
    if require_confirmed_flag and conf_issues and not any(i.code == "REVIEW_REQUIRED" for i in issues):
        # Spec §3.1: selected object missing evidence/owner/effective_from or mismatched context
        # emits primary REVIEW_REQUIRED alongside EVIDENCE_MISSING / CONTEXT_MISMATCH details.
        detail_codes = {i.code for i in conf_issues}
        reason = (
            "confirmation_evidence_missing"
            if "EVIDENCE_MISSING" in detail_codes
            else "confirmation_context_mismatch"
        )
        issues.append(
            issue_v2(
                "REVIEW_REQUIRED",
                key.type,
                key.id,
                path,
                "Object confirmation is incomplete or outside the selected baseline context/date",
                "Complete review evidence/owner/date under the active baseline and reconfirm",
                purpose=purpose,
                version=version,
                related_objects=[key],
                reason=reason,
            )
        )
    issues.extend(conf_issues)

    if key.type == "node":
        if obj.binding_status == "pending" or key.id in resolution.invalid_nodes:
            issues.append(
                issue_v2(
                    "REVIEW_REQUIRED",
                    "node",
                    key.id,
                    path,
                    "Node device binding is pending or invalid",
                    "Resolve device ownership before confirming or selecting",
                    related_objects=[key],
                    reason="binding_invalid_or_pending",
                )
            )
    elif key.type == "mapping":
        if key.id in resolution.invalid_mappings or (
            obj.node_id in idx.nodes and idx.nodes[obj.node_id][1].binding_status != "mapped"
        ):
            issues.append(
                issue_v2(
                    "REVIEW_REQUIRED",
                    "mapping",
                    key.id,
                    path,
                    "Mapping ownership is invalid",
                    "Resolve device mapping before confirming or selecting",
                    related_objects=[key],
                    reason="mapping_invalid",
                )
            )
    elif key.type == "capability":
        node = idx.nodes[obj.node_id][1]
        if obj.kind == "operation":
            if obj.operation is None or not obj.step_codes:
                issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "capability",
                        key.id,
                        path,
                        "Operation capability requires non-null operation and non-empty step_codes",
                        "Specify operation and step_codes before confirming",
                        related_objects=[key],
                        reason="operation_steps_missing",
                    )
                )
            if node.process_section_id is None:
                issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "capability",
                        key.id,
                        path,
                        "Operation capability requires node.process_section_id",
                        "Assign the node to a process section",
                        related_objects=[key, PlainObjectKey(type="node", id=obj.node_id)],
                        reason="process_section_missing",
                    )
                )
        elif obj.kind == "storage":
            if node.binding_status != "mapped" or obj.node_id in resolution.invalid_nodes:
                issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "capability",
                        key.id,
                        path,
                        "Physical storage capability requires a mapped node with valid device mappings",
                        "Set node.binding_status='mapped' with valid mappings before confirming storage",
                        related_objects=[key, PlainObjectKey(type="node", id=obj.node_id)],
                        reason="storage_requires_mapped_node",
                    )
                )
    elif key.type == "production_section":
        if obj.operation is None or not obj.step_codes:
            issues.append(
                issue_v2(
                    "REVIEW_REQUIRED",
                    "production_section",
                    key.id,
                    path,
                    "Production section requires non-null operation and non-empty step_codes",
                    "Specify operation and step_codes before confirming",
                    related_objects=[key],
                    reason="section_operation_steps_missing",
                )
            )
    elif key.type == "baseline_role":
        if obj.kind == "delivery_point":
            node = idx.nodes[obj.node_id][1]
            if not delivery_point_evidence_valid(obj, node):
                issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "baseline_role",
                        key.id,
                        path,
                        "Delivery point requires mapped device keys or formal off-line station/event evidence",
                        "Provide non-empty mapping_ids on a mapped node or formal off-line station/event evidence on a boundary node",
                        related_objects=[key, PlainObjectKey(type="node", id=obj.node_id)],
                        reason="delivery_point_evidence_insufficient",
                    )
                )
    elif key.type == "rule":
        if obj.source is None:
            issues.append(
                issue_v2(
                    "EVIDENCE_MISSING",
                    "rule",
                    key.id,
                    path,
                    "Rule confirmation requires a non-null source",
                    "Provide rule.source evidence before confirming",
                    version=version,
                    related_objects=[key],
                    reason="rule_source_missing",
                )
            )
        if obj.kind == "set" and obj.definition.declaration == "pending":
            issues.append(
                issue_v2(
                    "REVIEW_REQUIRED",
                    "rule",
                    key.id,
                    path,
                    "Set rule declaration is pending",
                    "Confirm all_allowed_confirmed, allow_list or deny_list",
                    version=version,
                    related_objects=[key],
                    reason="set_rule_pending",
                )
            )
    elif key.type == "catalog":
        if obj.source is None:
            issues.append(
                issue_v2(
                    "EVIDENCE_MISSING",
                    "catalog",
                    key.id,
                    path,
                    "Catalog confirmation requires a non-null source",
                    "Provide catalog.source evidence before confirming",
                    version=version,
                    related_objects=[key],
                    reason="catalog_source_missing",
                )
            )
    elif key.type == "resource":
        if obj.metering is None:
            issues.append(
                issue_v2(
                    "REVIEW_REQUIRED",
                    "resource",
                    key.id,
                    path,
                    "Resource confirmation requires metering configuration",
                    "Specify resource.metering before confirming",
                    version=version,
                    related_objects=[key],
                    reason="resource_metering_missing",
                )
            )
    elif key.type == "rule_applicability":
        if obj.status == "pending":
            issues.append(
                issue_v2(
                    "REVIEW_REQUIRED",
                    "rule_applicability",
                    key.id,
                    path,
                    "Rule applicability status is pending",
                    "Resolve applicability as applicable or not_applicable",
                    related_objects=[key],
                    reason="applicability_pending",
                )
            )

    return issues


def _is_pvc_oven_node(nid: str, idx: IndexV2) -> bool:
    node_entry = idx.nodes.get(nid)
    if node_entry is None:
        return False
    node = node_entry[1]
    if node.process_section_id is None or node.process_section_id not in idx.process_sections:
        return False
    if idx.process_sections[node.process_section_id][1].kind != "pvc":
        return False
    return any(
        cap.node_id == nid and cap.kind == "operation" and cap.operation == "dry"
        for _, cap in idx.capabilities.values()
    )


def _node_dry_cap_ids(nid: str, idx: IndexV2) -> list[str]:
    return sorted(
        cid
        for cid, (_, cap) in idx.capabilities.items()
        if cap.node_id == nid and cap.kind == "operation" and cap.operation == "dry"
    )


def direct_scope_dependencies_v2(
    key: ObjectKey,
    idx: IndexV2,
) -> tuple[set[ObjectKey], list[IssueV2]]:
    """Return required in-model scope dependencies for `key` and issues for absent required objects."""
    deps: set[ObjectKey] = set()
    missing_issues: list[IssueV2] = []
    entry = idx.get(key)
    if entry is None:
        return deps, missing_issues
    _, obj, path = entry

    if key.type == "node":
        if obj.binding_status == "mapped":
            for mid, (_, m) in idx.mappings.items():
                if m.node_id == key.id:
                    deps.add(PlainObjectKey(type="mapping", id=mid))
        # R04: Discover authoritative node-targeted rules & resources from target side
        for raid in idx.ra_by_target.get(key, ()):
            deps.add(PlainObjectKey(type="rule_applicability", id=raid))
        for ref in idx.resources_by_target.get(key, ()):
            deps.add(VersionedObjectKey(type="resource", id=ref.id, version=ref.version))
    elif key.type == "mapping":
        deps.add(PlainObjectKey(type="node", id=obj.node_id))
    elif key.type == "edge":
        deps.add(PlainObjectKey(type="node", id=obj.from_id))
        deps.add(PlainObjectKey(type="node", id=obj.to_id))
        for raid in obj.rule_applicability_ids:
            deps.add(PlainObjectKey(type="rule_applicability", id=raid))
        for ref in obj.resource_refs:
            deps.add(VersionedObjectKey(type="resource", id=ref.id, version=ref.version))
        if obj.route_status == "allowed":
            for cid in (
                *obj.production_capability_ids,
                *obj.storage_capability_ids,
                *obj.transit_capability_ids,
            ):
                deps.add(PlainObjectKey(type="capability", id=cid))
            if _is_pvc_oven_node(obj.to_id, idx):
                if obj.to_id in idx.pvc_oven_modes:
                    deps.add(PlainObjectKey(type="pvc_oven_mode", id=obj.to_id))
                else:
                    missing_issues.append(
                        issue_v2(
                            "REVIEW_REQUIRED",
                            "edge",
                            key.id,
                            path,
                            f"PVC oven node {obj.to_id!r} requires a confirmed pvc_oven_mode",
                            "Register and confirm pvc_oven_mode for the PVC oven node",
                            related_objects=[key, PlainObjectKey(type="node", id=obj.to_id)],
                            reason="pvc_oven_mode_missing",
                        )
                    )
    elif key.type == "purpose_permission":
        deps.add(PlainObjectKey(type="edge", id=obj.edge_id))
        for raid in obj.rule_applicability_ids:
            deps.add(PlainObjectKey(type="rule_applicability", id=raid))
        for ref in obj.resource_refs:
            deps.add(VersionedObjectKey(type="resource", id=ref.id, version=ref.version))
        if obj.route_status == "allowed":
            for cid in obj.capability_ids:
                deps.add(PlainObjectKey(type="capability", id=cid))
            edge = idx.edges[obj.edge_id][1]
            if _is_pvc_oven_node(edge.to_id, idx):
                if edge.to_id in idx.pvc_oven_modes:
                    deps.add(PlainObjectKey(type="pvc_oven_mode", id=edge.to_id))
                else:
                    missing_issues.append(
                        issue_v2(
                            "REVIEW_REQUIRED",
                            "purpose_permission",
                            obj.edge_id,
                            path,
                            f"PVC oven node {edge.to_id!r} requires a confirmed pvc_oven_mode",
                            "Register and confirm pvc_oven_mode for the PVC oven node",
                            purpose=obj.purpose,
                            related_objects=[key, PlainObjectKey(type="node", id=edge.to_id)],
                            reason="pvc_oven_mode_missing",
                        )
                    )
    elif key.type == "capability":
        deps.add(PlainObjectKey(type="node", id=obj.node_id))
        for raid in obj.rule_applicability_ids:
            deps.add(PlainObjectKey(type="rule_applicability", id=raid))
        for ref in obj.resource_refs:
            deps.add(VersionedObjectKey(type="resource", id=ref.id, version=ref.version))
        if obj.kind == "operation" and obj.operation == "dry" and _is_pvc_oven_node(obj.node_id, idx):
            if obj.node_id in idx.pvc_oven_modes:
                deps.add(PlainObjectKey(type="pvc_oven_mode", id=obj.node_id))
            else:
                missing_issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "capability",
                        key.id,
                        path,
                        f"PVC oven dry capability on {obj.node_id!r} requires a confirmed pvc_oven_mode",
                        "Register and confirm pvc_oven_mode for the PVC oven node",
                        related_objects=[key, PlainObjectKey(type="node", id=obj.node_id)],
                        reason="pvc_oven_mode_missing",
                    )
                )
    elif key.type == "pvc_oven_mode":
        deps.add(PlainObjectKey(type="node", id=obj.node_id))
        for cid in _node_dry_cap_ids(obj.node_id, idx):
            deps.add(PlainObjectKey(type="capability", id=cid))
        for raid in obj.rule_applicability_ids:
            deps.add(PlainObjectKey(type="rule_applicability", id=raid))
    elif key.type == "baseline_role":
        deps.add(PlainObjectKey(type="node", id=obj.node_id))
        for mid in obj.mapping_ids:
            deps.add(PlainObjectKey(type="mapping", id=mid))
        if obj.production_section_id is not None:
            deps.add(PlainObjectKey(type="production_section", id=obj.production_section_id))
        if obj.edge_id is not None:
            deps.add(PlainObjectKey(type="edge", id=obj.edge_id))
        # R04: Discover authoritative role-targeted rules & resources from target side
        for raid in idx.ra_by_target.get(key, ()):
            deps.add(PlainObjectKey(type="rule_applicability", id=raid))
        for ref in idx.resources_by_target.get(key, ()):
            deps.add(VersionedObjectKey(type="resource", id=ref.id, version=ref.version))
    elif key.type == "production_relation":
        deps.add(PlainObjectKey(type="production_section", id=obj.production_section_id))
        deps.add(PlainObjectKey(type="edge", id=obj.edge_id))
        for raid in obj.rule_applicability_ids:
            deps.add(PlainObjectKey(type="rule_applicability", id=raid))
    elif key.type == "rule_applicability":
        deps.add(normalize_object_key(obj.target))
        if obj.production_section_id is not None:
            deps.add(PlainObjectKey(type="production_section", id=obj.production_section_id))
        if obj.status == "applicable" and obj.rule_ref is not None:
            deps.add(VersionedObjectKey(type="rule", id=obj.rule_ref.id, version=obj.rule_ref.version))
    elif key.type == "rule":
        if obj.kind == "set" and obj.definition.coverage is not None:
            for ref in obj.definition.coverage.catalog_refs:
                deps.add(VersionedObjectKey(type="catalog", id=ref.id, version=ref.version))
    elif key.type == "resource":
        if obj.metering is not None:
            deps.add(PlainObjectKey(type="node", id=obj.metering.node_id))
            for eid in obj.metering.edge_ids:
                deps.add(PlainObjectKey(type="edge", id=eid))
        for mid in obj.position_mapping_ids:
            deps.add(PlainObjectKey(type="mapping", id=mid))
        for raid in obj.rule_applicability_ids:
            deps.add(PlainObjectKey(type="rule_applicability", id=raid))

    return deps, missing_issues


def _rules_contradict(r1: Any, r2: Any) -> bool:
    if r1.kind != r2.kind:
        return True
    if r1.kind == "condition":
        return (
            r1.definition.statement != r2.definition.statement
            or set(r1.definition.required_inputs) != set(r2.definition.required_inputs)
        )
    d1, d2 = r1.definition, r2.definition
    if d1.dimension != d2.dimension:
        return True
    c1, c2 = set(d1.codes), set(d2.codes)
    # allow_list vs deny_list overlap
    if d1.declaration == "allow_list" and d2.declaration == "deny_list" and (c1 & c2):
        return True
    if d2.declaration == "allow_list" and d1.declaration == "deny_list" and (c1 & c2):
        return True
    # all_allowed_confirmed vs non-empty deny_list or restrictive complete allow_list
    if d1.declaration == "all_allowed_confirmed" and (
        (d2.declaration == "deny_list" and bool(c2))
        or (d2.declaration == "allow_list" and d2.unlisted_denied)
    ):
        return True
    if d2.declaration == "all_allowed_confirmed" and (
        (d1.declaration == "deny_list" and bool(c1))
        or (d1.declaration == "allow_list" and d1.unlisted_denied)
    ):
        return True
    # Two complete unlisted_denied allow_lists with different sets
    if (
        d1.declaration == "allow_list"
        and d2.declaration == "allow_list"
        and d1.unlisted_denied
        and d2.unlisted_denied
        and c1 != c2
    ):
        return True
    if (
        d1.declaration == "allow_list"
        and d1.unlisted_denied
        and d2.declaration == "allow_list"
        and not (c2 <= c1)
    ):
        return True
    if (
        d2.declaration == "allow_list"
        and d2.unlisted_denied
        and d1.declaration == "allow_list"
        and not (c1 <= c2)
    ):
        return True
    return False


def _steps_overlap(s1: list[str], s2: list[str]) -> bool:
    if not s1 or not s2:
        return True
    return bool(set(s1) & set(s2))


def _check_rule_contradictions(
    ra_ids: set[str],
    idx: IndexV2,
) -> list[IssueV2]:
    """Check active rule_applicability entries for contradictions on same (target, step, condition_key)."""
    issues: list[IssueV2] = []
    # Exclude exit-path-only rule_applicability entries from main body contradiction groups;
    # instead check them only within their own exit path.
    exit_only_ra: set[str] = set()
    body_ra: set[str] = set()
    for _, cap in idx.capabilities.values():
        body_ra.update(cap.rule_applicability_ids)
        for ep in cap.exit_paths:
            exit_only_ra.update(ep.rule_applicability_ids)
    for _, mode in idx.pvc_oven_modes.values():
        body_ra.update(mode.rule_applicability_ids)
        for ep in mode.exit_paths:
            exit_only_ra.update(ep.rule_applicability_ids)
    exit_only_ra -= body_ra

    def _check_group(group_ids: list[str]) -> None:
        by_slot: dict[tuple[ObjectKey, str], list[Any]] = defaultdict(list)
        for raid in sorted(group_ids):
            if raid not in idx.rule_applicability:
                continue
            _, ra = idx.rule_applicability[raid]
            if ra.status == "pending":
                continue
            by_slot[(normalize_object_key(ra.target), ra.condition_key)].append(ra)
        for (target_key, cond_key), items in sorted(by_slot.items(), key=lambda x: (object_key_order(x[0][0]), x[0][1])):
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    a, b = items[i], items[j]
                    if not _steps_overlap(a.step_codes, b.step_codes):
                        continue
                    contradicts = False
                    if a.status != b.status:
                        contradicts = True
                    elif a.status == "applicable" and a.rule_ref and b.rule_ref:
                        ra_rule = idx.rules.get((a.rule_ref.id, a.rule_ref.version))
                        rb_rule = idx.rules.get((b.rule_ref.id, b.rule_ref.version))
                        if ra_rule and rb_rule and _rules_contradict(ra_rule[1], rb_rule[1]):
                            contradicts = True
                    if contradicts:
                        issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                target_key.type,
                                target_key.id,
                                idx.by_key[target_key][2],
                                f"Contradictory rule details on {target_key!s} for condition {cond_key!r}",
                                "Reconcile conflicting rule_applicability entries",
                                purpose=getattr(target_key, "purpose", None),
                                version=getattr(target_key, "version", None),
                                related_objects=[
                                    PlainObjectKey(type="rule_applicability", id=a.applicability_id),
                                    PlainObjectKey(type="rule_applicability", id=b.applicability_id),
                                ],
                                reason="rule_detail_contradiction",
                            )
                        )

    _check_group([raid for raid in ra_ids if raid not in exit_only_ra])
    # Check each exit path's own rules independently.
    for _, cap in idx.capabilities.values():
        for ep in cap.exit_paths:
            ep_active = [raid for raid in ep.rule_applicability_ids if raid in ra_ids]
            if len(ep_active) > 1:
                _check_group(ep_active)
    for _, mode in idx.pvc_oven_modes.values():
        for ep in mode.exit_paths:
            ep_active = [raid for raid in ep.rule_applicability_ids if raid in ra_ids]
            if len(ep_active) > 1:
                _check_group(ep_active)

    return issues


def capability_matches_production_section(cap: Any, ps: Any, idx: IndexV2) -> bool:
    """Shared R03 check: operation capability must match section process_section_id, operation and step_codes."""
    if cap.kind != "operation":
        return False
    if cap.node_id not in idx.nodes:
        return False
    node = idx.nodes[cap.node_id][1]
    if node.process_section_id != ps.process_section_id:
        return False
    if ps.operation is None or cap.operation != ps.operation:
        return False
    if not ps.step_codes or not (set(ps.step_codes) <= set(cap.step_codes)):
        return False
    return True


def _effective_ra_condition_keys(
    ra_ids: list[str],
    selected: set[ObjectKey],
    idx: IndexV2,
    effective_keys: set[ObjectKey],
    *,
    process_section_id: str | None = None,
    production_section_id: str | None = None,
    operation: str | None = None,
    required_step_codes: list[str] | tuple[str, ...] | set[str] | None = None,
    require_selected: bool = True,
) -> set[str]:
    """Return condition_keys satisfied by effectively confirmed (and optionally selected) rule_applicability items.

    Enforces R03 matching on process_section_id, production_section_id, operation and step_codes.
    """
    req_steps = set(required_step_codes or ())
    wildcard_covered: set[str] = set()
    step_covered: dict[str, set[str]] = defaultdict(set)

    for raid in ra_ids:
        if raid not in idx.rule_applicability:
            continue
        rak = PlainObjectKey(type="rule_applicability", id=raid)
        if require_selected and rak not in selected:
            continue
        if rak not in effective_keys:
            continue
        _, ra = idx.rule_applicability[raid]
        if ra.process_section_id is not None and process_section_id is not None and ra.process_section_id != process_section_id:
            continue
        if ra.production_section_id is not None and production_section_id is not None and ra.production_section_id != production_section_id:
            continue
        if ra.operation is not None and operation is not None and ra.operation != operation:
            continue
        ok = False
        if ra.status == "not_applicable":
            ok = True
        elif ra.status == "applicable" and ra.rule_ref is not None:
            rk = VersionedObjectKey(type="rule", id=ra.rule_ref.id, version=ra.rule_ref.version)
            if (not require_selected or rk in selected) and rk in effective_keys:
                ok = True
        if not ok:
            continue
        if not req_steps:
            wildcard_covered.add(ra.condition_key)
        else:
            if not ra.step_codes:
                wildcard_covered.add(ra.condition_key)
            else:
                step_covered[ra.condition_key].update(ra.step_codes)

    covered = set(wildcard_covered)
    if req_steps:
        for ck, steps in step_covered.items():
            if req_steps <= steps:
                covered.add(ck)
    return covered


def storage_capability_fit_missing(
    cap: Any,
    idx: IndexV2,
    effective_keys: set[ObjectKey],
    *,
    selected: set[ObjectKey] | None = None,
    extra_ra_ids: list[str] | tuple[str, ...] = (),
    require_selected: bool = True,
) -> list[str]:
    """Return missing mandatory physical storage fit conditions ('body_type', 'carrier_type') (R05)."""
    ra_ids = list(cap.rule_applicability_ids) + list(extra_ra_ids)
    node = idx.nodes[cap.node_id][1] if cap.node_id in idx.nodes else None
    covered = _effective_ra_condition_keys(
        ra_ids,
        selected or set(),
        idx,
        effective_keys,
        process_section_id=node.process_section_id if node is not None else None,
        require_selected=require_selected,
    )
    return sorted({"body_type", "carrier_type"} - covered)


def _node_section_kind(nid: str, idx: IndexV2) -> str | None:
    node = idx.nodes[nid][1]
    if node.process_section_id is None or node.process_section_id not in idx.process_sections:
        return None
    return idx.process_sections[node.process_section_id][1].kind


def _d4_checks(
    model: DraftV2 | ReleaseV2,
    idx: IndexV2,
    selected: set[ObjectKey],
    effective_keys: set[ObjectKey],
    proposed_edge_purposes: dict[str, set[Purpose]],
) -> list[IssueV2]:
    """D4 full-graph role coverage, supply-to-spray start closure, same-line and Bypass 41 checks."""
    issues: list[IssueV2] = []
    baseline = model.baseline
    starts = set(baseline.pre_start_ids)
    sprays = set(baseline.spray_ids)
    stopped = set(baseline.stopped_spray_ids)

    spray_cap_nodes = {
        cap.node_id for cap in model.capabilities if cap.kind == "operation" and cap.operation == "spray"
    }

    def conflict(
        kind: str,
        oid: str | None,
        path: str,
        message: str,
        *,
        purpose: Purpose | None = None,
        related_objects: list[ObjectKey] | None = None,
        witness_edge_ids: list[str] | None = None,
        reason: str = "baseline_conflict",
    ) -> None:
        issues.append(
            issue_v2(
                "BASELINE_CONFLICT",
                kind,
                oid,
                path,
                message,
                "Reconcile baseline roles, capabilities, production relations and edge permissions",
                purpose=purpose,
                related_objects=related_objects,
                witness_edge_ids=witness_edge_ids,
                reason=reason,
            )
        )

    # 1. Full-graph spray capability coverage <-> baseline.spray_ids
    for nid in sorted(spray_cap_nodes - sprays):
        conflict(
            "node",
            nid,
            "/baseline/spray_ids",
            f"Node {nid!r} declares a spray capability but is missing from baseline.spray_ids",
            related_objects=[PlainObjectKey(type="node", id=nid)],
            reason="spray_id_missing",
        )
    for nid in sorted(sprays - spray_cap_nodes):
        conflict(
            "node",
            nid,
            "/baseline/spray_ids",
            f"Node {nid!r} is listed in baseline.spray_ids without a spray capability",
            related_objects=[PlainObjectKey(type="node", id=nid)],
            reason="spray_capability_missing",
        )
    for nid in sorted(stopped - sprays):
        conflict(
            "node",
            nid,
            "/baseline/stopped_spray_ids",
            f"Stopped spray booth {nid!r} must also be in baseline.spray_ids",
            related_objects=[PlainObjectKey(type="node", id=nid)],
            reason="stopped_spray_not_in_spray_ids",
        )
    for nid in sorted(starts & sprays):
        conflict(
            "node",
            nid,
            "/baseline",
            f"Node {nid!r} cannot be both a pre_start and a spray booth",
            related_objects=[PlainObjectKey(type="node", id=nid)],
            reason="start_spray_overlap",
        )

    # 2. Process section line policies & Bypass 41 isolation
    main_topcoat_lines: set[str] = set()
    for node in model.nodes:
        skind = _node_section_kind(node.node_id, idx)
        if skind == "topcoat_main" and node.line is not None:
            main_topcoat_lines.add(node.line)

    same_line_sections: set[str] = set()
    for ps in model.production_sections:
        skind = idx.process_sections[ps.process_section_id][1].kind
        if skind in ("topcoat_main", "topcoat_bypass_41"):
            if ps.line_policy != "same_line":
                conflict(
                    "production_section",
                    ps.production_section_id,
                    idx.by_key[PlainObjectKey(type="production_section", id=ps.production_section_id)][2],
                    f"Production section {ps.production_section_id!r} in {skind!r} must use line_policy='same_line'",
                    related_objects=[PlainObjectKey(type="production_section", id=ps.production_section_id)],
                    reason="topcoat_requires_same_line",
                )
            same_line_sections.add(ps.production_section_id)
        elif ps.line_policy == "same_line":
            same_line_sections.add(ps.production_section_id)

    # Check Bypass 41 nodes have isolated line != main topcoat lines, and required line IDs on starts/sprays.
    for nid in sorted(starts | sprays):
        node = idx.nodes[nid][1]
        skind = _node_section_kind(nid, idx)
        if skind == "topcoat_bypass_41":
            if node.line is None:
                conflict(
                    "node",
                    nid,
                    "/baseline",
                    f"Bypass 41 node {nid!r} requires an independent line ID",
                    related_objects=[PlainObjectKey(type="node", id=nid)],
                    reason="bypass41_line_missing",
                )
            elif node.line in main_topcoat_lines:
                conflict(
                    "node",
                    nid,
                    "/baseline",
                    f"Bypass 41 node {nid!r} must not reuse main topcoat line {node.line!r}",
                    related_objects=[PlainObjectKey(type="node", id=nid)],
                    reason="bypass41_shares_main_line",
                )
        elif skind == "topcoat_main":
            if node.line is None:
                conflict(
                    "node",
                    nid,
                    "/baseline",
                    f"Main topcoat node {nid!r} in baseline starts/sprays requires a line ID",
                    related_objects=[PlainObjectKey(type="node", id=nid)],
                    reason="topcoat_line_missing",
                )

    # Check production_start roles vs baseline.pre_start_ids
    start_roles_by_section: dict[str, list[Any]] = defaultdict(list)
    entry_roles_by_edge: dict[str, list[Any]] = defaultdict(list)
    for role in model.baseline_roles:
        if role.kind == "production_start":
            start_roles_by_section[role.production_section_id].append(role)
            if role.node_id not in starts:
                conflict(
                    "baseline_role",
                    role.role_id,
                    "/baseline/pre_start_ids",
                    f"production_start role {role.role_id!r} node {role.node_id!r} is missing from baseline.pre_start_ids",
                    related_objects=[
                        PlainObjectKey(type="baseline_role", id=role.role_id),
                        PlainObjectKey(type="node", id=role.node_id),
                    ],
                    reason="start_role_not_in_pre_start_ids",
                )
            if role.production_section_id in same_line_sections and idx.nodes[role.node_id][1].line is None:
                conflict(
                    "node",
                    role.node_id,
                    "/baseline",
                    f"Start node {role.node_id!r} in same_line section requires a line ID",
                    related_objects=[PlainObjectKey(type="node", id=role.node_id)],
                    reason="start_line_missing",
                )
        elif role.kind == "spray_production_entry" and role.edge_id is not None:
            entry_roles_by_edge[role.edge_id].append(role)

    # Only run scope-level supply & same-line enforcement against confirmed scope (or selected relations).
    if model.scope.purpose != "confirmed":
        return issues

    # Index round production relations by section & edge
    all_round_rels: list[Any] = [
        rel for rel in model.production_relations if rel.kind in _ROUND_REL_KINDS
    ]
    rels_by_section: dict[str, list[Any]] = defaultdict(list)
    rels_by_edge: dict[str, list[Any]] = defaultdict(list)
    for rel in all_round_rels:
        rels_by_section[rel.production_section_id].append(rel)
        rels_by_edge[rel.edge_id].append(rel)

    def _is_edge_production_blocked(eid: str) -> bool:
        e = idx.edges[eid][1]
        if e.route_status == "blocked":
            return True
        if e.route_status == "purpose_restricted":
            pp_entry = idx.purpose_permissions.get((eid, "production"))
            if pp_entry is not None and pp_entry[1].route_status == "blocked":
                return True
        return False

    # 3. Supply-to-spray start closure for every proposed production edge
    proposed_prod_edges = sorted(
        eid for eid, purps in proposed_edge_purposes.items() if "production" in purps
    )
    for eid in proposed_prod_edges:
        edge = idx.edges[eid][1]
        to_id = edge.to_id
        to_is_spray = to_id in spray_cap_nodes
        edge_rels = rels_by_edge.get(eid, [])

        # Determine if this proposed production edge needs spray/section supply closure.
        needs_supply_check = to_is_spray or bool(edge_rels) or not any(
            cap.node_id == to_id and cap.kind == "operation" for _, cap in idx.capabilities.values()
        )
        if not needs_supply_check:
            continue

        # 3a. Spray production entry role check when entering a spray booth
        if to_is_spray:
            matching_entries = [r for r in entry_roles_by_edge.get(eid, []) if r.node_id == to_id]
            confirmed_entries = [
                r for r in matching_entries if PlainObjectKey(type="baseline_role", id=r.role_id) in effective_keys
            ]
            selected_entries = [
                r for r in confirmed_entries if PlainObjectKey(type="baseline_role", id=r.role_id) in selected
            ]
            if not matching_entries:
                conflict(
                    "edge",
                    eid,
                    idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                    f"Production edge {eid!r} entering spray booth {to_id!r} lacks a spray_production_entry role",
                    purpose="production",
                    related_objects=[PlainObjectKey(type="edge", id=eid), PlainObjectKey(type="node", id=to_id)],
                    witness_edge_ids=[eid],
                    reason="spray_entry_role_missing",
                )
            elif not confirmed_entries:
                issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "edge",
                        eid,
                        idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                        f"spray_production_entry role for {eid!r} is not confirmed",
                        "Confirm the spray_production_entry role",
                        purpose="production",
                        related_objects=[PlainObjectKey(type="baseline_role", id=r.role_id) for r in matching_entries],
                        witness_edge_ids=[eid],
                        reason="spray_entry_role_unconfirmed",
                    )
                )
            elif not selected_entries:
                issues.append(
                    issue_v2(
                        "SCOPE_OPEN",
                        "edge",
                        eid,
                        idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                        f"Confirmed spray_production_entry role for {eid!r} is omitted from scope",
                        "Include the spray_production_entry role in scope.baseline_role_ids",
                        purpose="production",
                        related_objects=[PlainObjectKey(type="baseline_role", id=r.role_id) for r in confirmed_entries],
                        witness_edge_ids=[eid],
                        reason="spray_entry_role_omitted",
                    )
                )

        # 3b. Production relation binding check
        confirmed_edge_rels = [
            r for r in edge_rels
            if PlainObjectKey(type="production_relation", id=r.relation_id) in effective_keys
        ]
        selected_edge_rels = [
            r for r in confirmed_edge_rels
            if PlainObjectKey(type="production_relation", id=r.relation_id) in selected
        ]
        if not edge_rels:
            conflict(
                "edge",
                eid,
                idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                f"Proposed production edge {eid!r} lacks a production_relation",
                purpose="production",
                related_objects=[PlainObjectKey(type="edge", id=eid)],
                witness_edge_ids=[eid],
                reason="production_relation_missing",
            )
            continue
        if not confirmed_edge_rels:
            issues.append(
                issue_v2(
                    "REVIEW_REQUIRED",
                    "edge",
                    eid,
                    idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                    f"production_relation for edge {eid!r} is not confirmed",
                    "Confirm the production_relation",
                    purpose="production",
                    related_objects=[PlainObjectKey(type="production_relation", id=r.relation_id) for r in edge_rels],
                    witness_edge_ids=[eid],
                    reason="production_relation_unconfirmed",
                )
            )
            continue
        if not selected_edge_rels:
            issues.append(
                issue_v2(
                    "SCOPE_OPEN",
                    "edge",
                    eid,
                    idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                    f"Confirmed production_relation for edge {eid!r} is omitted from scope",
                    "Include the production_relation in scope.production_relation_ids",
                    purpose="production",
                    related_objects=[PlainObjectKey(type="production_relation", id=r.relation_id) for r in confirmed_edge_rels],
                    witness_edge_ids=[eid],
                    reason="production_relation_omitted",
                )
            )

        # 3c. Per production_section: verify downstream operation closure (for intermediate edges)
        #     and upstream required production_start closure in full graph vs selected scope.
        sections_to_check = sorted({r.production_section_id for r in confirmed_edge_rels})
        for psid in sections_to_check:
            ps = idx.production_sections[psid][1]
            sec_rels = [
                r for r in rels_by_section.get(psid, [])
                if PlainObjectKey(type="production_relation", id=r.relation_id) in effective_keys
            ]
            # Full-graph adjacency (excluding blocked edges for permitted supply paths; note for
            # intermediate node identification downstream stopped/blocked spray target is allowed!).
            full_out_all: dict[str, list[Any]] = defaultdict(list)
            full_in_nonblocked: dict[str, list[Any]] = defaultdict(list)
            selected_out_prod: dict[str, list[Any]] = defaultdict(list)
            for r in sorted(sec_rels, key=lambda x: (x.edge_id, x.relation_id)):
                e_obj = idx.edges[r.edge_id][1]
                full_out_all[e_obj.from_id].append(r)
                if not _is_edge_production_blocked(r.edge_id):
                    full_in_nonblocked[e_obj.to_id].append(r)
                if (
                    PlainObjectKey(type="production_relation", id=r.relation_id) in selected
                    and r.edge_id in proposed_prod_edges
                ):
                    selected_out_prod[e_obj.from_id].append(r)

            # For intermediate non-operation node: verify full-graph reachability to a section operation target!
            to_has_sec_op = any(
                cap.node_id == to_id and capability_matches_production_section(cap, ps, idx)
                for _, cap in idx.capabilities.values()
            )
            if not to_has_sec_op:
                # BFS forward along full-graph confirmed section relations to find an operation target.
                q = deque([to_id])
                seen_fwd = {to_id}
                reached_op = False
                while q:
                    cur = q.popleft()
                    if any(
                        cap.node_id == cur and capability_matches_production_section(cap, ps, idx)
                        for _, cap in idx.capabilities.values()
                    ):
                        reached_op = True
                        break
                    for r in full_out_all.get(cur, ()):
                        nxt = idx.edges[r.edge_id][1].to_id
                        if nxt not in seen_fwd:
                            seen_fwd.add(nxt)
                            q.append(nxt)
                if not reached_op:
                    conflict(
                        "edge",
                        eid,
                        idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                        f"Intermediate production edge {eid!r} does not reach any target operation in section {psid!r}",
                        purpose="production",
                        related_objects=[PlainObjectKey(type="edge", id=eid), PlainObjectKey(type="production_section", id=psid)],
                        witness_edge_ids=[eid],
                        reason="intermediate_no_downstream_operation",
                    )

            # Identify all required upstream production_start nodes for `edge.from_id` in the full graph!
            sec_start_roles = [
                r for r in start_roles_by_section.get(psid, [])
                if r.node_id in starts
            ]
            sec_start_by_node: dict[str, list[Any]] = defaultdict(list)
            for r in sec_start_roles:
                sec_start_by_node[r.node_id].append(r)

            # Backward BFS from edge.from_id along full-graph confirmed non-blocked section relations.
            rev_q = deque([edge.from_id])
            rev_seen = {edge.from_id}
            required_starts: set[str] = set()
            while rev_q:
                cur = rev_q.popleft()
                if cur in sec_start_by_node:
                    required_starts.add(cur)
                for r in full_in_nonblocked.get(cur, ()):
                    prev_node = idx.edges[r.edge_id][1].from_id
                    if prev_node not in rev_seen:
                        rev_seen.add(prev_node)
                        rev_q.append(prev_node)

            if not required_starts:
                conflict(
                    "edge",
                    eid,
                    idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                    f"Cannot identify a confirmed production_start anchor for production edge {eid!r} in section {psid!r}",
                    purpose="production",
                    related_objects=[PlainObjectKey(type="edge", id=eid), PlainObjectKey(type="production_section", id=psid)],
                    witness_edge_ids=[eid],
                    reason="production_start_missing",
                )
                continue

            # For EVERY required upstream start: verify start node, start role, and continuous selected production path to `eid`!
            for start_nid in sorted(required_starts):
                start_node_key = PlainObjectKey(type="node", id=start_nid)
                roles_for_start = sec_start_by_node[start_nid]
                confirmed_start_roles = [
                    r for r in roles_for_start
                    if PlainObjectKey(type="baseline_role", id=r.role_id) in effective_keys
                ]
                selected_start_roles = [
                    r for r in confirmed_start_roles
                    if PlainObjectKey(type="baseline_role", id=r.role_id) in selected
                ]
                missing_scope_objs: list[ObjectKey] = []
                if start_node_key not in selected:
                    missing_scope_objs.append(start_node_key)
                if not confirmed_start_roles:
                    issues.append(
                        issue_v2(
                            "REVIEW_REQUIRED",
                            "edge",
                            eid,
                            idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                            f"Required production_start role on {start_nid!r} for edge {eid!r} is unconfirmed",
                            "Confirm the production_start role",
                            purpose="production",
                            related_objects=[
                                start_node_key,
                                *(PlainObjectKey(type="baseline_role", id=r.role_id) for r in roles_for_start),
                            ],
                            witness_edge_ids=[eid],
                            reason="production_start_unconfirmed",
                        )
                    )
                    continue
                if not selected_start_roles:
                    missing_scope_objs.extend(
                        PlainObjectKey(type="baseline_role", id=r.role_id) for r in confirmed_start_roles
                    )

                # Check continuous selected production path from `start_nid` to `edge.from_id`
                if start_nid == edge.from_id:
                    path_ok = True
                else:
                    fq = deque([start_nid])
                    fseen = {start_nid}
                    path_ok = False
                    while fq:
                        cur = fq.popleft()
                        if cur == edge.from_id:
                            path_ok = True
                            break
                        for r in selected_out_prod.get(cur, ()):
                            nxt = idx.edges[r.edge_id][1].to_id
                            if nxt not in fseen:
                                fseen.add(nxt)
                                fq.append(nxt)

                if missing_scope_objs or not path_ok:
                    # Distinguish SCOPE_OPEN (path exists in full-graph confirmed non-blocked relations
                    # but omitted from scope) vs BASELINE_CONFLICT (path uses non-proposed/blocked edge).
                    # Find a full-graph path from start_nid to edge.from_id to see what's missing!
                    missing_rels: list[ObjectKey] = list(missing_scope_objs)
                    non_allowed_edges: list[str] = []
                    if not path_ok:
                        # BFS in full_in_nonblocked forward (build forward map of non-blocked confirmed rels)
                        full_fwd_nb: dict[str, list[Any]] = defaultdict(list)
                        for r in sorted(sec_rels, key=lambda x: (x.edge_id, x.relation_id)):
                            if not _is_edge_production_blocked(r.edge_id):
                                full_fwd_nb[idx.edges[r.edge_id][1].from_id].append(r)
                        pq: deque[tuple[str, tuple[Any, ...]]] = deque([(start_nid, ())])
                        pseen = {start_nid}
                        found_path: tuple[Any, ...] | None = None
                        while pq:
                            cur, rpath = pq.popleft()
                            if cur == edge.from_id:
                                found_path = rpath
                                break
                            for r in full_fwd_nb.get(cur, ()):
                                nxt = idx.edges[r.edge_id][1].to_id
                                if nxt not in pseen:
                                    pseen.add(nxt)
                                    pq.append((nxt, (*rpath, r)))
                        if found_path is not None:
                            for r in found_path:
                                rk = PlainObjectKey(type="production_relation", id=r.relation_id)
                                ek = PlainObjectKey(type="edge", id=r.edge_id)
                                if rk not in selected:
                                    missing_rels.append(rk)
                                if ek not in selected:
                                    missing_rels.append(ek)
                                elif r.edge_id not in proposed_prod_edges:
                                    # Supplemental check: if confirmed production=allowed purpose exists and is simply omitted from scope -> SCOPE_OPEN!
                                    up_edge = idx.edges[r.edge_id][1]
                                    up_ppk = PurposePermissionKey(
                                        type="purpose_permission", id=r.edge_id, purpose="production"
                                    )
                                    up_pp = idx.purpose_permissions.get((r.edge_id, "production"))
                                    if (
                                        up_edge.route_status == "purpose_restricted"
                                        and up_pp is not None
                                        and up_pp[1].route_status == "allowed"
                                        and up_ppk in effective_keys
                                        and up_ppk not in selected
                                    ):
                                        missing_rels.append(up_ppk)
                                    else:
                                        non_allowed_edges.append(r.edge_id)
                        else:
                            non_allowed_edges.append(eid)

                    if missing_rels:
                        uniq_missing = sorted(set(missing_rels), key=object_key_order)
                        issues.append(
                            issue_v2(
                                "SCOPE_OPEN",
                                "edge",
                                eid,
                                idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                                f"Confirmed scope omits required upstream start/path from {start_nid!r} to {eid!r}",
                                "Include the required production_start, endpoints, relations and edges in scope",
                                purpose="production",
                                related_objects=[start_node_key, PlainObjectKey(type="edge", id=eid), *uniq_missing],
                                witness_edge_ids=[eid],
                                reason="upstream_supply_scope_open",
                            )
                        )
                    if non_allowed_edges:
                        conflict(
                            "edge",
                            eid,
                            idx.by_key[PlainObjectKey(type="edge", id=eid)][2],
                            f"Upstream supply path from {start_nid!r} to {eid!r} is broken by non-permitted edges {non_allowed_edges!r}",
                            purpose="production",
                            related_objects=[start_node_key, PlainObjectKey(type="edge", id=eid)],
                            witness_edge_ids=[*non_allowed_edges, eid],
                            reason="upstream_supply_path_broken",
                        )

    # 4. Same-line & cross-building checks across all same_line sections (§3.3 item 3)
    for psid in sorted(same_line_sections):
        sec_rels = rels_by_section.get(psid, [])
        if not sec_rels:
            continue
        ps_sec_kind = idx.process_sections[idx.production_sections[psid][1].process_section_id][1].kind

        # Active/eligible relations for same-line checking:
        # - Explicitly selected in scope.production_relation_ids (always checked, even per-edge!)
        # - On a proposed production edge
        # - Confirmed and non-blocked (so missing upstream scope still reveals cross-line paths!)
        # NOTE: Historical blocked unselected relations are excluded!
        selected_or_proposed_rels = [
            r for r in sec_rels
            if PlainObjectKey(type="production_relation", id=r.relation_id) in selected
            or r.edge_id in proposed_prod_edges
        ]
        eligible_rels = [
            r for r in sec_rels
            if (
                PlainObjectKey(type="production_relation", id=r.relation_id) in selected
                or r.edge_id in proposed_prod_edges
                or (
                    PlainObjectKey(type="production_relation", id=r.relation_id) in effective_keys
                    and not _is_edge_production_blocked(r.edge_id)
                )
            )
            and not (
                _is_edge_production_blocked(r.edge_id)
                and PlainObjectKey(type="production_relation", id=r.relation_id) not in selected
            )
        ]

        # 4a. Direct per-edge check on selected/proposed relations
        reported_cross_witnesses: set[tuple[str, ...]] = set()
        for r in sorted(selected_or_proposed_rels, key=lambda x: (x.edge_id, x.relation_id)):
            e = idx.edges[r.edge_id][1]
            u_node, v_node = idx.nodes[e.from_id][1], idx.nodes[e.to_id][1]
            u_sec = _node_section_kind(e.from_id, idx)
            v_sec = _node_section_kind(e.to_id, idx)
            cross_building = {u_sec, v_sec} == {"topcoat_main", "topcoat_bypass_41"}
            if cross_building or (
                u_node.line is not None and v_node.line is not None and u_node.line != v_node.line
            ):
                w = (e.edge_id,)
                if w not in reported_cross_witnesses:
                    reported_cross_witnesses.add(w)
                    conflict(
                        "edge",
                        e.edge_id,
                        idx.by_key[PlainObjectKey(type="edge", id=e.edge_id)][2],
                        f"Production relation {r.relation_id!r} crosses lines ({u_node.line!r} -> {v_node.line!r}) or buildings",
                        purpose="production",
                        related_objects=[
                            PlainObjectKey(type="production_relation", id=r.relation_id),
                            PlainObjectKey(type="node", id=e.from_id),
                            PlainObjectKey(type="node", id=e.to_id),
                        ],
                        witness_edge_ids=[e.edge_id],
                        reason="cross_building_supply" if cross_building else "same_line_edge_mismatch",
                    )

        # Build adjacency for traversal over eligible relations
        adj_all: dict[str, list[Any]] = defaultdict(list)
        adj_same_round: dict[str, list[Any]] = defaultdict(list)
        for r in sorted(eligible_rels, key=lambda x: (x.edge_id, x.relation_id)):
            e = idx.edges[r.edge_id][1]
            adj_all[e.from_id].append(r)
            if r.kind == "same_round":
                adj_same_round[e.from_id].append(r)

        # 4b. Traverse from every production_start in this section carrying locked line & building
        sec_starts = sorted({
            r.node_id for r in start_roles_by_section.get(psid, [])
            if r.node_id in starts and idx.nodes[r.node_id][1].line is not None
        })
        for start_nid in sec_starts:
            locked_line = idx.nodes[start_nid][1].line
            start_bldg = _node_section_kind(start_nid, idx)
            # State: (current_node, phase) where phase in ("pre_spray", "post_spray")
            q: deque[tuple[str, str, tuple[str, ...]]] = deque([(start_nid, "pre_spray", ())])
            visited_states: set[tuple[str, str]] = {(start_nid, "pre_spray")}
            while q:
                curr, phase, path_eids = q.popleft()
                out_rels = adj_all.get(curr, ()) if phase == "pre_spray" else adj_same_round.get(curr, ())
                for r in out_rels:
                    e = idx.edges[r.edge_id][1]
                    nxt = e.to_id
                    new_path = (*path_eids, e.edge_id)
                    nxt_line = idx.nodes[nxt][1].line
                    nxt_bldg = _node_section_kind(nxt, idx)
                    cross_bldg = (
                        start_bldg in ("topcoat_main", "topcoat_bypass_41")
                        and nxt_bldg in ("topcoat_main", "topcoat_bypass_41")
                        and nxt_bldg != start_bldg
                    )
                    if cross_bldg or (nxt_line is not None and nxt_line != locked_line):
                        if new_path not in reported_cross_witnesses:
                            reported_cross_witnesses.add(new_path)
                            conflict(
                                "node",
                                nxt,
                                idx.by_key[PlainObjectKey(type="node", id=nxt)][2],
                                f"Same-line supply from start {start_nid!r} (line {locked_line!r}) reaches {nxt!r} (line {nxt_line!r})",
                                purpose="production",
                                related_objects=[
                                    PlainObjectKey(type="node", id=start_nid),
                                    PlainObjectKey(type="node", id=nxt),
                                ],
                                witness_edge_ids=list(new_path),
                                reason="cross_building_supply" if cross_bldg else "same_line_path_mismatch",
                            )
                        continue
                    nxt_phase = "post_spray" if (phase == "post_spray" or nxt in sprays) else "pre_spray"
                    state = (nxt, nxt_phase)
                    if state not in visited_states:
                        visited_states.add(state)
                        q.append((nxt, nxt_phase, new_path))

        # 4c. Local same_round traversal from every spray booth in this section (even without upstream start!)
        section_spray_nodes = sorted({
            idx.edges[r.edge_id][1].from_id
            for r in eligible_rels
            if r.kind == "same_round"
            and idx.edges[r.edge_id][1].from_id in sprays
            and idx.nodes[idx.edges[r.edge_id][1].from_id][1].line is not None
        })
        for spray_nid in section_spray_nodes:
            locked_line = idx.nodes[spray_nid][1].line
            spray_bldg = _node_section_kind(spray_nid, idx)
            q2: deque[tuple[str, tuple[str, ...]]] = deque([(spray_nid, ())])
            seen2: set[str] = {spray_nid}
            while q2:
                curr, path_eids = q2.popleft()
                for r in adj_same_round.get(curr, ()):
                    e = idx.edges[r.edge_id][1]
                    nxt = e.to_id
                    new_path = (*path_eids, e.edge_id)
                    nxt_line = idx.nodes[nxt][1].line
                    nxt_bldg = _node_section_kind(nxt, idx)
                    cross_bldg = (
                        spray_bldg in ("topcoat_main", "topcoat_bypass_41")
                        and nxt_bldg in ("topcoat_main", "topcoat_bypass_41")
                        and nxt_bldg != spray_bldg
                    )
                    if cross_bldg or (nxt_line is not None and nxt_line != locked_line):
                        if new_path not in reported_cross_witnesses:
                            reported_cross_witnesses.add(new_path)
                            conflict(
                                "node",
                                nxt,
                                idx.by_key[PlainObjectKey(type="node", id=nxt)][2],
                                f"same_round segment from spray booth {spray_nid!r} (line {locked_line!r}) crosses to {nxt!r} (line {nxt_line!r})",
                                purpose="production",
                                related_objects=[
                                    PlainObjectKey(type="node", id=spray_nid),
                                    PlainObjectKey(type="node", id=nxt),
                                ],
                                witness_edge_ids=list(new_path),
                                reason="cross_building_supply" if cross_bldg else "same_round_line_mismatch",
                            )
                        continue
                    if nxt not in seen2:
                        seen2.add(nxt)
                        q2.append((nxt, new_path))

    return issues


def _compute_per_purpose_decisions(
    model: DraftV2 | ReleaseV2,
    idx: IndexV2,
    selected: set[ObjectKey],
    effective_keys: set[ObjectKey],
    pvc_mode_by_node: dict[str, Any],
) -> dict[tuple[str, Purpose], PermitDecision]:
    """Compute per-(edge_id, purpose) decisions with precedence excluded > blocked > review_required > passed."""
    stopped = set(model.baseline.stopped_spray_ids)
    cond_edges = set(model.baseline.conditional_edge_ids)
    cond_purposes = {(pk.edge_id, pk.purpose) for pk in model.baseline.conditional_purposes}
    decisions: dict[tuple[str, Purpose], PermitDecision] = {}

    for edge in sorted(model.edges, key=lambda e: e.edge_id):
        eid = edge.edge_id
        ek = PlainObjectKey(type="edge", id=eid)
        from_k = PlainObjectKey(type="node", id=edge.from_id)
        to_k = PlainObjectKey(type="node", id=edge.to_id)
        pvc_mode = pvc_mode_by_node.get(edge.to_id)

        for purpose in PURPOSES:
            ppk = PurposePermissionKey(type="purpose_permission", id=eid, purpose=purpose)
            pp_entry = idx.purpose_permissions.get((eid, purpose))
            pp = pp_entry[1] if pp_entry is not None else None

            hits: set[str] = set()
            reasons: list[IssueV2] = []

            def add_hit(level: str, code: str, msg: str, reason: str, sev: Literal["error", "review", "warning"] = "review") -> None:
                hits.add(level)
                reasons.append(
                    issue_v2(
                        code,
                        "purpose_permission",
                        eid,
                        idx.by_key[ek][2],
                        msg,
                        "Inspect scope, edge status and independent restrictions",
                        severity=sev,
                        purpose=purpose,
                        related_objects=[ppk],
                        witness_edge_ids=[eid],
                        reason=reason,
                    )
                )

            # Table 1 Row 1: parent edge or endpoints outside scope / unconfirmed
            if model.scope.purpose == "candidate":
                add_hit("excluded", "SCOPE_OPEN", "Candidate scope grants no permissions", "candidate")
            elif ek not in selected or from_k not in selected or to_k not in selected:
                add_hit("excluded", "SCOPE_OPEN", "Parent edge or endpoint is outside confirmed scope", "outside_scope")
            elif ek not in effective_keys or from_k not in effective_keys or to_k not in effective_keys:
                add_hit("excluded", "REVIEW_REQUIRED", "Parent edge or endpoint lacks valid confirmation", "parent_or_endpoint_unconfirmed")

            # Table 1 Row 2: whole-edge blocked
            if edge.route_status == "blocked":
                add_hit("blocked", "ROUTE_BLOCKED", "Whole edge is blocked", "edge_blocked")

            # Table 1 Row 3: independent stopped spray booth (blocks production)
            if purpose == "production" and edge.to_id in stopped:
                add_hit("blocked", "BASELINE_CONFLICT", f"Target spray booth {edge.to_id!r} is stopped", "stopped_spray")

            # PVC C/D independent hard limits
            if pvc_mode is not None:
                if pvc_mode.configuration == "D":
                    add_hit("blocked", "BASELINE_CONFLICT", f"Target PVC oven {edge.to_id!r} is in configuration D (all entry blocked)", "pvc_d_blocked")
                elif pvc_mode.configuration == "C" and purpose == "production":
                    add_hit("blocked", "BASELINE_CONFLICT", f"Target PVC oven {edge.to_id!r} is in configuration C (production blocked)", "pvc_c_production_blocked")

            # Table 1 Row 4: whole-edge unknown/conditional or conditional_edge_ids
            if edge.route_status in ("unknown", "conditional"):
                add_hit(
                    "review_required",
                    "ROUTE_CONDITIONAL" if edge.route_status == "conditional" else "REVIEW_REQUIRED",
                    f"Whole edge status is {edge.route_status!r}",
                    f"edge_{edge.route_status}",
                )
            if eid in cond_edges:
                add_hit("review_required", "ROUTE_CONDITIONAL", "Edge is independently marked conditional", "conditional_edge")

            # Table 1 Row 5: per-purpose independent pending
            if (eid, purpose) in cond_purposes:
                add_hit("review_required", "ROUTE_CONDITIONAL", "Edge purpose is independently marked conditional", "conditional_purpose")

            # Table 2: universal allowed vs purpose_restricted
            if edge.route_status == "allowed":
                if not hits:
                    hits.add("passed")
            elif edge.route_status == "purpose_restricted":
                if pp is None:
                    add_hit("review_required", "REVIEW_REQUIRED", "Purpose permission is not configured", "purpose_unconfigured")
                elif ppk not in selected:
                    add_hit("review_required", "REVIEW_REQUIRED", "Purpose permission is not selected in scope", "purpose_unselected")
                elif ppk not in effective_keys:
                    add_hit("review_required", "REVIEW_REQUIRED", "Selected purpose permission is not effectively confirmed", "purpose_unconfirmed")
                elif pp.route_status == "blocked":
                    add_hit("blocked", "ROUTE_BLOCKED", "Purpose permission is explicitly blocked", "purpose_blocked")
                elif pp.route_status in ("unknown", "conditional"):
                    add_hit(
                        "review_required",
                        "ROUTE_CONDITIONAL" if pp.route_status == "conditional" else "REVIEW_REQUIRED",
                        f"Purpose permission status is {pp.route_status!r}",
                        f"purpose_{pp.route_status}",
                    )
                elif pp.route_status == "allowed":
                    if not hits:
                        hits.add("passed")

            # Precedence: excluded > blocked > review_required > passed
            if "excluded" in hits:
                final: Literal["excluded", "blocked", "review_required", "passed"] = "excluded"
            elif "blocked" in hits:
                final = "blocked"
            elif "review_required" in hits:
                final = "review_required"
            else:
                final = "passed"

            decisions[(eid, purpose)] = PermitDecision(
                key=ppk,
                result=final,
                reasons=sorted_issues_v2(reasons),
            )
    return decisions


def _evaluate_storage_exits(
    model: DraftV2 | ReleaseV2,
    idx: IndexV2,
    selected: set[ObjectKey],
    effective_keys: set[ObjectKey],
    decisions: dict[tuple[str, Purpose], PermitDecision],
    proposed_edge_purposes: dict[str, set[Purpose]],
) -> tuple[list[StorageExitStatus], set[str]]:
    """Evaluate exit_paths on in-scope storage capabilities and PVC oven modes."""
    exits_out: list[StorageExitStatus] = []
    confirmed_nodes: set[str] = set()

    if model.scope.purpose != "confirmed":
        return exits_out, confirmed_nodes

    def _eval_owner_exits(
        owner_key: StorageExitOwnerKey,
        owner_node_id: str,
        owner_path: str,
        exit_paths: list[Any],
        *,
        is_pvc_d: bool,
    ) -> tuple[Literal["review_required", "confirmed"], list[str], list[IssueV2]]:
        if not exit_paths:
            return (
                "review_required",
                [],
                [
                    issue_v2(
                        "REVIEW_REQUIRED",
                        owner_key.type,
                        owner_key.id,
                        owner_path,
                        "No confirmed exit path registered; inventory is allowed but new transfer-in is rejected",
                        "Register and confirm a continuous permitted exit path",
                        severity="review",
                        related_objects=[normalize_object_key(owner_key)],
                        reason="storage_exit_missing",
                    )
                ],
            )
        valid_paths: list[list[str]] = []
        all_reasons: list[IssueV2] = []
        for ep_idx, ep in enumerate(exit_paths):
            ep_reasons: list[IssueV2] = []
            ep_path = f"{owner_path}/exit_paths/{ep_idx}"

            # 1. Continuity & direction from owner_node_id
            prev_to: str | None = None
            for seg_i, eid in enumerate(ep.edge_ids):
                e = idx.edges[eid][1]
                if seg_i == 0:
                    if e.from_id != owner_node_id:
                        ep_reasons.append(
                            issue_v2(
                                "REVIEW_REQUIRED",
                                owner_key.type,
                                owner_key.id,
                                f"{ep_path}/edge_ids/{seg_i}",
                                f"Exit path edge {eid!r} does not start at {owner_node_id!r} (reversed or disconnected)",
                                "Provide a directed outgoing exit edge starting at the storage/oven node",
                                severity="review",
                                purpose=ep.purpose,
                                related_objects=[normalize_object_key(owner_key), PlainObjectKey(type="edge", id=eid)],
                                witness_edge_ids=list(ep.edge_ids),
                                reason="exit_path_reversed_or_disconnected",
                            )
                        )
                else:
                    if e.from_id != prev_to:
                        ep_reasons.append(
                            issue_v2(
                                "REVIEW_REQUIRED",
                                owner_key.type,
                                owner_key.id,
                                f"{ep_path}/edge_ids/{seg_i}",
                                f"Exit path edge {eid!r} is discontinuous after {prev_to!r}",
                                "Provide a continuous sequence of directed edges",
                                severity="review",
                                purpose=ep.purpose,
                                related_objects=[normalize_object_key(owner_key), PlainObjectKey(type="edge", id=eid)],
                                witness_edge_ids=list(ep.edge_ids),
                                reason="exit_path_disconnected",
                            )
                        )
                prev_to = e.to_id

                # 2. Check segment permission for ep.purpose in confirmed scope
                dec = decisions.get((eid, ep.purpose))
                if dec is None or dec.result != "passed":
                    ep_reasons.append(
                        issue_v2(
                            "REVIEW_REQUIRED",
                            owner_key.type,
                            owner_key.id,
                            f"{ep_path}/edge_ids/{seg_i}",
                            f"Exit path edge {eid!r} is not permitted for {ep.purpose!r} (result={dec.result if dec else 'unknown'})",
                            "Ensure all exit path edges are permitted for the exit purpose in scope",
                            severity="review",
                            purpose=ep.purpose,
                            related_objects=[normalize_object_key(owner_key), PlainObjectKey(type="edge", id=eid)],
                            witness_edge_ids=list(ep.edge_ids),
                            reason="exit_path_edge_not_permitted",
                        )
                    )

            if prev_to == owner_node_id:
                ep_reasons.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        owner_key.type,
                        owner_key.id,
                        ep_path,
                        "Exit path must reach a destination outside the storage/oven node",
                        "End the exit path at an external destination node",
                        severity="review",
                        purpose=ep.purpose,
                        related_objects=[normalize_object_key(owner_key)],
                        witness_edge_ids=list(ep.edge_ids),
                        reason="exit_path_returns_to_origin",
                    )
                )

            # 3. Exit-path-specific rule_applicability_ids must be verifiable in scope
            for raid in ep.rule_applicability_ids:
                rak = PlainObjectKey(type="rule_applicability", id=raid)
                if rak not in selected or rak not in effective_keys:
                    ep_reasons.append(
                        issue_v2(
                            "REVIEW_REQUIRED",
                            owner_key.type,
                            owner_key.id,
                            ep_path,
                            f"Exit path rule_applicability {raid!r} is unselected or unconfirmed",
                            "Confirm and select the exit-path rule_applicability in scope",
                            severity="review",
                            purpose=ep.purpose,
                            related_objects=[normalize_object_key(owner_key), rak],
                            witness_edge_ids=list(ep.edge_ids),
                            reason="exit_path_rule_unverified",
                        )
                    )
                else:
                    ra = idx.rule_applicability[raid][1]
                    if ra.status == "applicable" and ra.rule_ref is not None:
                        rk = VersionedObjectKey(type="rule", id=ra.rule_ref.id, version=ra.rule_ref.version)
                        if rk not in selected or rk not in effective_keys:
                            ep_reasons.append(
                                issue_v2(
                                    "REVIEW_REQUIRED",
                                    owner_key.type,
                                    owner_key.id,
                                    ep_path,
                                    f"Exit path rule ({ra.rule_ref.id!r}, v{ra.rule_ref.version}) is unselected or unconfirmed",
                                    "Confirm and select the referenced rule version in scope",
                                    severity="review",
                                    purpose=ep.purpose,
                                    version=ra.rule_ref.version,
                                    related_objects=[normalize_object_key(owner_key), rk],
                                    witness_edge_ids=list(ep.edge_ids),
                                    reason="exit_path_rule_unverified",
                                )
                            )

            # 4. PVC D requires independent existing_stock_evidence
            if is_pvc_d and ep.existing_stock_evidence is None:
                ep_reasons.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        owner_key.type,
                        owner_key.id,
                        f"{ep_path}/existing_stock_evidence",
                        "PVC configuration D stock exit requires independent existing_stock_evidence",
                        "Provide existing_stock_evidence substantiating in-place stock and exit path",
                        severity="review",
                        purpose=ep.purpose,
                        related_objects=[normalize_object_key(owner_key)],
                        witness_edge_ids=list(ep.edge_ids),
                        reason="existing_stock_evidence_missing",
                    )
                )

            if not ep_reasons:
                valid_paths.append(list(ep.edge_ids))
            else:
                all_reasons.extend(ep_reasons)

        if valid_paths:
            valid_paths.sort(key=lambda seq: (len(seq), tuple(seq)))
            return "confirmed", valid_paths[0], sorted_issues_v2(all_reasons)
        return "review_required", [], sorted_issues_v2(all_reasons)

    # Collect in-scope storage entry edges grouped by target node
    storage_entries_by_node: dict[str, list[StorageExitEntryKey]] = defaultdict(list)
    for eid, purps in sorted(proposed_edge_purposes.items()):
        if "storage" not in purps:
            continue
        edge = idx.edges[eid][1]
        if edge.route_status == "purpose_restricted":
            storage_entries_by_node[edge.to_id].append(
                PurposePermissionKey(type="purpose_permission", id=eid, purpose="storage")
            )
        else:
            storage_entries_by_node[edge.to_id].append(
                StorageExitEntryEdgeKey(type="edge", id=eid)
            )

    # Identify PVC D nodes across the model (R05: D existing_stock_evidence applies uniformly by node!)
    pvc_d_nodes = {
        nid
        for nid, (_, mode) in idx.pvc_oven_modes.items()
        if mode.configuration == "D"
    }
    # Identify in-scope PVC C/D nodes so an empty-exit storage capability on a PVC C/D node
    # does not emit a duplicate storage_exit_missing alongside the governing pvc_oven_mode.
    pvc_cd_nodes = {
        nid
        for nid, (_, mode) in idx.pvc_oven_modes.items()
        if mode.configuration in ("C", "D") and PlainObjectKey(type="pvc_oven_mode", id=nid) in selected
    }

    # Evaluate in-scope storage capabilities
    for cid, (ci, cap) in sorted(idx.capabilities.items()):
        if cap.kind != "storage":
            continue
        ck = PlainObjectKey(type="capability", id=cid)
        if ck not in selected:
            continue
        if cap.node_id in pvc_cd_nodes and not cap.exit_paths:
            continue
        owner_key = StorageExitOwnerKey(type="capability", id=cid)
        status, witness, reasons = _eval_owner_exits(
            owner_key,
            cap.node_id,
            pointer("capabilities", ci),
            cap.exit_paths,
            is_pvc_d=(cap.node_id in pvc_d_nodes),
        )
        if status == "confirmed":
            confirmed_nodes.add(cap.node_id)
        entries = storage_entries_by_node.get(cap.node_id) or [None]
        for ek in entries:
            exits_out.append(
                StorageExitStatus(
                    owner_key=owner_key,
                    entry_key=ek,
                    storage_exit_status=status,
                    witness_edge_ids=witness,
                    reasons=reasons,
                )
            )

    # Evaluate in-scope PVC oven modes (C and D)
    for nid, (mi, mode) in sorted(idx.pvc_oven_modes.items()):
        if mode.configuration not in ("C", "D"):
            continue
        mk = PlainObjectKey(type="pvc_oven_mode", id=nid)
        if mk not in selected:
            continue
        owner_key = StorageExitOwnerKey(type="pvc_oven_mode", id=nid)
        status, witness, reasons = _eval_owner_exits(
            owner_key,
            nid,
            pointer("pvc_oven_modes", mi),
            mode.exit_paths,
            is_pvc_d=(mode.configuration == "D"),
        )
        if status == "confirmed":
            confirmed_nodes.add(nid)
        entries = storage_entries_by_node.get(nid) or [None]
        for ek in entries:
            exits_out.append(
                StorageExitStatus(
                    owner_key=owner_key,
                    entry_key=ek,
                    storage_exit_status=status,
                    witness_edge_ids=witness,
                    reasons=reasons,
                )
            )

    exits_out.sort(
        key=lambda s: (
            object_key_order(s.owner_key),
            object_key_order(s.entry_key) if s.entry_key is not None else ("", "", "", 0),
        )
    )
    return exits_out, confirmed_nodes


def _is_edge_compatible_for_universal_permitted(
    edge: Any,
    idx: IndexV2,
    selected: set[ObjectKey],
    per_purpose_decisions: dict[tuple[str, Purpose], PermitDecision],
) -> tuple[bool, str | None]:
    """Check §3.2 compatible universal projection conditions (B1-11)."""
    eid = edge.edge_id
    if edge.route_status != "allowed":
        return False, "not_universal_allowed"
    for p in PURPOSES:
        if per_purpose_decisions[(eid, p)].result != "passed":
            return False, f"purpose_{p}_not_passed"
    if edge.resource_refs:
        return False, "has_resource_metering"
    # R04: Endpoint node-level shared resources also disqualify universal 1.0 compatible projection!
    if idx.resources_by_target.get(PlainObjectKey(type="node", id=edge.from_id)):
        return False, "from_node_has_resource_metering"
    if idx.resources_by_target.get(PlainObjectKey(type="node", id=edge.to_id)):
        return False, "to_node_has_resource_metering"
    if _is_pvc_oven_node(edge.to_id, idx):
        return False, "targets_pvc_oven_mode"

    # Collect all active rule_applicability IDs on edge, endpoints, capabilities, roles & relations
    ra_ids: set[str] = set(edge.rule_applicability_ids)
    ra_ids.update(idx.ra_by_target.get(PlainObjectKey(type="node", id=edge.from_id), ()))
    ra_ids.update(idx.ra_by_target.get(PlainObjectKey(type="node", id=edge.to_id), ()))
    for cid in (*edge.production_capability_ids, *edge.storage_capability_ids, *edge.transit_capability_ids):
        if cid in idx.capabilities:
            cap = idx.capabilities[cid][1]
            if cap.resource_refs:
                return False, "capability_has_resource_metering"
            if cap.exit_paths:
                return False, "capability_has_exit_paths"
            ra_ids.update(cap.rule_applicability_ids)
    for _, rel in idx.production_relations.values():
        if rel.edge_id == eid and PlainObjectKey(type="production_relation", id=rel.relation_id) in selected:
            ra_ids.update(rel.rule_applicability_ids)
    for _, role in idx.baseline_roles.values():
        rk = PlainObjectKey(type="baseline_role", id=role.role_id)
        if rk in selected and (role.edge_id == eid or role.node_id in (edge.from_id, edge.to_id)):
            if idx.resources_by_target.get(rk):
                return False, "role_has_resource_metering"
            ra_ids.update(idx.ra_by_target.get(rk, ()))

    for raid in sorted(ra_ids):
        if raid not in idx.rule_applicability:
            return False, "rule_missing"
        ra = idx.rule_applicability[raid][1]
        if ra.status == "not_applicable":
            continue
        if ra.status != "applicable" or ra.rule_ref is None:
            return False, "rule_pending"
        rule_entry = idx.rules.get((ra.rule_ref.id, ra.rule_ref.version))
        if rule_entry is None:
            return False, "rule_missing"
        rule = rule_entry[1]
        if rule.kind != "set" or rule.definition.declaration != "all_allowed_confirmed":
            return False, "restrictive_rule_not_expressible_in_v1"

    return True, None


def _build_permit_views(
    model: DraftV2 | ReleaseV2,
    idx: IndexV2,
    selected: set[ObjectKey],
    per_purpose_decisions: dict[tuple[str, Purpose], PermitDecision],
    storage_exits: list[StorageExitStatus],
    *,
    scope_ok: bool,
) -> list[PermitView]:
    """Build the 4 canonical PermitViews in exact order permitted/production/storage/transit."""
    views: list[PermitView] = []
    confirmed_nodes = sorted(model.scope.node_ids) if scope_ok else []

    # 1. Compatible universal `permitted` view
    permitted_edges: list[str] = []
    permitted_decisions: list[PermitDecision] = []
    for edge in sorted(model.edges, key=lambda e: e.edge_id):
        ek = PlainObjectKey(type="edge", id=edge.edge_id)
        compat_ok, incompat_reason = _is_edge_compatible_for_universal_permitted(
            edge, idx, selected, per_purpose_decisions
        )
        if scope_ok and compat_ok:
            permitted_edges.append(edge.edge_id)
            permitted_decisions.append(PermitDecision(key=ek, result="passed", reasons=[]))
        else:
            reasons: list[IssueV2] = []
            if not scope_ok:
                reason_code = "candidate" if model.scope.purpose == "candidate" else "static_admission_failed"
                reasons.append(
                    issue_v2(
                        "SCOPE_OPEN" if model.scope.purpose == "candidate" else "BASELINE_CONFLICT",
                        "edge",
                        edge.edge_id,
                        idx.by_key[ek][2],
                        "Compatible universal permission is empty",
                        "Ensure confirmed scope passes all static checks",
                        severity="review",
                        related_objects=[ek],
                        witness_edge_ids=[edge.edge_id],
                        reason=reason_code,
                    )
                )
            elif incompat_reason is not None:
                reasons.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "edge",
                        edge.edge_id,
                        idx.by_key[ek][2],
                        f"Excluded from compatible universal permitted view ({incompat_reason})",
                        "Consume per-purpose views for restricted or conditional edges",
                        severity="review",
                        related_objects=[ek],
                        witness_edge_ids=[edge.edge_id],
                        reason=incompat_reason,
                    )
                )
            permitted_decisions.append(
                PermitDecision(key=ek, result="excluded", reasons=sorted_issues_v2(reasons))
            )

    views.append(
        PermitView(
            view="permitted",
            node_ids=confirmed_nodes,
            edge_ids=sorted(permitted_edges) if scope_ok else [],
            decisions=permitted_decisions,
            storage_exits=[],
        )
    )

    # 2–4. Per-purpose views: production, storage, transit
    for purpose in PURPOSES:
        p_edges: list[str] = []
        p_decisions: list[PermitDecision] = []
        for edge in sorted(model.edges, key=lambda e: e.edge_id):
            dec = per_purpose_decisions[(edge.edge_id, purpose)]
            p_decisions.append(dec)
            if scope_ok and dec.result == "passed":
                p_edges.append(edge.edge_id)
        views.append(
            PermitView(
                view=purpose,
                node_ids=confirmed_nodes,
                edge_ids=sorted(p_edges) if scope_ok else [],
                decisions=p_decisions,
                storage_exits=list(storage_exits) if (scope_ok and purpose == "storage") else [],
            )
        )

    return views


def _excluded_objects_v2(model: DraftV2 | ReleaseV2, idx: IndexV2, selected: set[ObjectKey]) -> list[ExcludedObjectV2]:
    excluded: list[ExcludedObjectV2] = []
    for key in sorted(idx.by_key.keys() - selected, key=object_key_order):
        _, obj, _ = idx.by_key[key]
        if model.scope.purpose == "candidate":
            reason = "candidate"
        elif obj.review_status != "confirmed":
            reason = "review_required"
        else:
            reason = "outside_scope"
        excluded.append(ExcludedObjectV2(key=key, reason=reason))
    return excluded


def _outside_scope_issues_v2(model: DraftV2 | ReleaseV2, idx: IndexV2, selected: set[ObjectKey]) -> list[IssueV2]:
    issues: list[IssueV2] = []
    for key in sorted(idx.by_key.keys() - selected, key=object_key_order):
        _, obj, path = idx.by_key[key]
        if obj.review_status == "draft":
            issues.append(
                issue_v2(
                    "REVIEW_REQUIRED",
                    key.type,
                    key.id,
                    f"{path}/review_status",
                    "Object awaits confirmation",
                    "Review the stored object",
                    severity="review",
                    purpose=getattr(key, "purpose", None),
                    version=getattr(key, "version", None),
                    related_objects=[key],
                    reason="outside_scope_draft",
                )
            )
        for ci in confirmation_issues_v2(obj, key, path, model.scope):
            issues.append(ci.model_copy(update={"severity": "review"}))
    return issues


@dataclass(frozen=True)
class ModelValidationV2:
    model: DraftV2 | ReleaseV2 | None
    checklist: ChecklistV2
    resolution: MappingResolution | None
    can_save: bool
    can_publish: bool
    permits: tuple[PermitView, ...] = ()
    dependency_keys: tuple[ObjectKey, ...] = ()
    boundary_replacements: tuple[tuple[int, BoundaryReplacement], ...] = ()
    review_result: ReviewResult | None = None
    read_only: bool = False
    effective_review_keys: tuple[ObjectKey, ...] | None = None
    missing_code_blocks: tuple[IssueV2, ...] = ()

    @property
    def issues(self) -> list[IssueV2]:
        return self.checklist.issues

    @property
    def permitted_node_ids(self) -> tuple[str, ...]:
        if not self.permits:
            return ()
        return tuple(self.permits[0].node_ids)

    @property
    def permitted_edge_ids(self) -> tuple[str, ...]:
        if not self.permits:
            return ()
        return tuple(self.permits[0].edge_ids)

    @property
    def edge_exclusions(self) -> dict[str, str] | None:
        if not self.permits:
            return None
        out: dict[str, str] = {}
        for dec in self.permits[0].decisions:
            if dec.result != "passed":
                reason = dec.reasons[0].reason if dec.reasons and dec.reasons[0].reason else dec.result
                out[dec.key.id] = reason
        return out

    def permit_view(self, view: PermitViewName) -> PermitView | None:
        for pv in self.permits:
            if pv.view == view:
                return pv
        return None


def _empty_permits() -> tuple[PermitView, ...]:
    return tuple(
        PermitView(view=v, node_ids=[], edge_ids=[], decisions=[], storage_exits=[])
        for v in PERMIT_VIEW_ORDER
    )


def validate_model_v2(
    document: DraftV2 | ReleaseV2 | bytes | dict[str, Any],
    snapshot: DeviceSnapshot | None = None,
    *,
    operation: Literal["preview", "save", "publish", "replay"] = "preview",
    original: DraftV2 | None = None,
    background_root: str | Path | None = None,
    confirm_keys: list[ObjectKey] | None = None,
    withdraw_keys: list[ObjectKey] | None = None,
) -> ModelValidationV2:
    """Validate a 2.0 working draft or independently recompute & verify a 2.0 release."""
    if operation not in ("preview", "save", "publish", "replay"):
        raise ValueError(f"Unknown validation operation {operation!r}")

    raw_bytes_dict: dict[str, Any] | None = None
    if isinstance(document, dict):
        raw_bytes_dict = document
    elif isinstance(document, bytes):
        from .model import strict_json
        try:
            parsed_raw = strict_json(document)
            if isinstance(parsed_raw, dict):
                raw_bytes_dict = parsed_raw
        except (ValueError, RecursionError):
            pass

    try:
        model = parse_document(document)
    except TopologyError as exc:
        issues_v2 = sorted_issues_v2([upgrade_issue_to_v2(i) for i in exc.issues])
        return ModelValidationV2(
            None, ChecklistV2(issues=issues_v2, excluded=[], unassigned_keys=[]),
            None, False, False, _empty_permits(),
        )

    if not isinstance(model, (DraftV2, ReleaseV2)):
        mismatch = issue_v2(
            "FORMAT_INVALID", "model", None, "/schema_version",
            "Expected a 2.0 document", "Dispatch 1.0 documents through the 1.0 validator",
            reason="version_mismatch",
        )
        return ModelValidationV2(
            None, ChecklistV2(issues=[mismatch], excluded=[], unassigned_keys=[]),
            None, False, False, _empty_permits(),
        )

    if (operation == "replay" and not isinstance(model, ReleaseV2)) or (
        operation in ("save", "publish") and not isinstance(model, DraftV2)
    ):
        mismatch = issue_v2(
            "FORMAT_INVALID",
            "model",
            None,
            "/document_type",
            f"Operation {operation!r} does not accept a {model.document_type!r} document",
            "Provide the document type required by the operation",
            reason="document_type_mismatch",
        )
        return ModelValidationV2(
            model, ChecklistV2(issues=[mismatch], excluded=[], unassigned_keys=[]),
            None, False, False, _empty_permits(),
        )

    structured = structural_issues_v2(model)
    background = [] if isinstance(model, ReleaseV2) else _background_issues_v2(model, background_root)
    structure_errors = [entry for entry in background if entry.severity == "error"]
    if structured or structure_errors:
        return ModelValidationV2(
            model,
            ChecklistV2(issues=sorted_issues_v2(structured + background), excluded=[], unassigned_keys=[]),
            None,
            False,
            False,
            _empty_permits(),
        )

    source = DeviceSnapshot(model.device_sha256, tuple(model.device_index))
    input_change: list[IssueV2] = []
    review_result: ReviewResult | None = None

    if isinstance(model, DraftV2):
        trusted = None
        if original is not None:
            try:
                trusted_doc = parse_document(original)
            except TopologyError as exc:
                return ModelValidationV2(
                    model,
                    ChecklistV2(
                        issues=sorted_issues_v2([upgrade_issue_to_v2(i) for i in exc.issues]),
                        excluded=[],
                        unassigned_keys=[],
                    ),
                    None,
                    False,
                    False,
                    _empty_permits(),
                )
            if not isinstance(trusted_doc, DraftV2) or (trusted_doc.model_id, trusted_doc.revision) != (
                model.model_id,
                model.revision,
            ):
                problem = issue_v2(
                    "REVISION_CONFLICT",
                    "model",
                    None,
                    "/revision",
                    "Submitted draft identity or revision differs from the original",
                    "Reload the trusted saved draft before retrying",
                    reason="revision_conflict",
                )
                return ModelValidationV2(
                    model, ChecklistV2(issues=[problem], excluded=[], unassigned_keys=[]),
                    None, False, False, _empty_permits(),
                )
            trusted_issues = structural_issues_v2(trusted_doc)
            if trusted_issues:
                return ModelValidationV2(
                    model, ChecklistV2(issues=trusted_issues, excluded=[], unassigned_keys=[]),
                    None, False, False, _empty_permits(),
                )
            trusted = trusted_doc

        if operation == "publish" and trusted is not None and model != trusted:
            input_change.append(
                issue_v2(
                    "REVISION_CONFLICT",
                    "model",
                    None,
                    "/revision",
                    "Publication requires the persisted revision as saved",
                    "Save any edits before publishing a new revision",
                    reason="unsaved_changes",
                )
            )
        if operation == "publish" and snapshot is None:
            input_change.append(
                issue_v2(
                    "CONFIG_CHANGED",
                    "device",
                    None,
                    "/device_sha256",
                    "Publication requires a current device snapshot",
                    "Read the source configuration again before publishing",
                    reason="snapshot_missing",
                )
            )
        if trusted is not None and operation in ("preview", "save"):
            from .review_v2 import reconcile_draft_v2

            source = snapshot or DeviceSnapshot(trusted.device_sha256, tuple(trusted.device_index))
            comp = reconcile_draft_v2(
                trusted,
                model,
                source,
                confirm_keys=confirm_keys,
                withdraw_keys=withdraw_keys,
            )
            model = comp.working_copy
            input_change.extend(comp.issues)
            review_result = comp.review_result
        elif snapshot is not None:
            if snapshot.sha256 != source.sha256:
                input_change.append(
                    issue_v2(
                        "CONFIG_CHANGED",
                        "device",
                        None,
                        "/device_sha256",
                        "Current configuration has a different digest",
                        "Compare and save a reviewed working copy first",
                        reason="config_changed",
                    )
                )
            elif snapshot.rows != source.rows:
                input_change.append(
                    issue_v2(
                        "BASELINE_MISSING",
                        "device",
                        None,
                        "/device_index",
                        "Stored index disagrees with the same source bytes",
                        "Restore a usable baseline or rebuild all confirmations",
                        reason="same_config_different_index",
                    )
                )
            else:
                source = snapshot

    # Core evaluation on `model` + `source`
    idx = build_index_v2(model)
    resolution = resolve_mappings(model, source)
    res_issues = [upgrade_issue_to_v2(i) for i in resolution.issues]
    selected = scope_all_keys(model.scope) if model.scope.purpose == "confirmed" else set()
    current_admission = isinstance(model, DraftV2) or model.freeze.admission is not None

    # Determine effectively confirmed keys across all objects
    effective_keys: set[ObjectKey] = set()
    object_issues_map: dict[ObjectKey, list[IssueV2]] = {}
    for key, (_, obj, path) in idx.by_key.items():
        obj_iss = object_effective_issues_v2(key, obj, path, idx, resolution, model.scope)
        object_issues_map[key] = obj_iss
        if not obj_iss:
            effective_keys.add(key)

    # Check source_missing OR hard-deleted catalog codes referenced by set rules (review warning, preserves old value — §4.2 & B1-11)
    source_code_warnings: list[IssueV2] = []
    latest_cat_by_id: dict[str, Any] = {}
    for (cid, ver), (_, cat) in sorted(idx.catalogs.items()):
        latest_cat_by_id[cid] = cat
    latest_present_by_kind: dict[str, set[str]] = defaultdict(set)
    latest_missing_by_kind: dict[str, set[str]] = defaultdict(set)
    has_catalog_for_kind: set[str] = set()
    for cat in latest_cat_by_id.values():
        has_catalog_for_kind.add(cat.kind)
        for item in cat.items:
            if item.source_missing:
                latest_missing_by_kind[cat.kind].add(item.code)
            else:
                latest_present_by_kind[cat.kind].add(item.code)

    for (_, _), (ri, rule) in idx.rules.items():
        if rule.kind != "set" or rule.definition.declaration not in ("allow_list", "deny_list"):
            continue
        defn = rule.definition
        hit_missing = False
        hit_deleted = False
        if defn.coverage is not None:
            cov = defn.coverage
            cov_missing: dict[str, set[str]] = defaultdict(set)
            cov_latest_present: dict[str, set[str]] = defaultdict(set)
            for cref in cov.catalog_refs:
                cat = idx.catalogs[(cref.id, cref.version)][1]
                for item in cat.items:
                    if item.source_missing:
                        cov_missing[cat.kind].add(item.code)
                lat = latest_cat_by_id.get(cref.id)
                if lat is not None:
                    for item in lat.items:
                        if not item.source_missing:
                            cov_latest_present[lat.kind].add(item.code)
            if defn.dimension == "body_type_color":
                hit_missing = any(
                    c.body_type in cov_missing["body_type"] or c.color in cov_missing["color"]
                    for c in (*defn.codes, *cov.codes)
                )
                hit_deleted = any(
                    c.body_type not in cov_latest_present["body_type"]
                    or c.color not in cov_latest_present["color"]
                    for c in (*defn.codes, *cov.codes)
                )
            else:
                hit_missing = any(c in cov_missing[defn.dimension] for c in (*defn.codes, *cov.codes))
                hit_deleted = any(c not in cov_latest_present[defn.dimension] for c in (*defn.codes, *cov.codes))
        else:
            if defn.dimension == "body_type_color":
                if "body_type" in has_catalog_for_kind and "color" in has_catalog_for_kind:
                    hit_missing = any(
                        c.body_type in latest_missing_by_kind["body_type"]
                        or c.color in latest_missing_by_kind["color"]
                        for c in defn.codes
                    )
                    hit_deleted = any(
                        (c.body_type not in latest_present_by_kind["body_type"] and c.body_type not in latest_missing_by_kind["body_type"])
                        or (c.color not in latest_present_by_kind["color"] and c.color not in latest_missing_by_kind["color"])
                        for c in defn.codes
                    )
            elif defn.dimension in has_catalog_for_kind:
                hit_missing = any(c in latest_missing_by_kind[defn.dimension] for c in defn.codes)
                hit_deleted = any(
                    c not in latest_present_by_kind[defn.dimension]
                    and c not in latest_missing_by_kind[defn.dimension]
                    for c in defn.codes
                )

        if hit_missing or hit_deleted:
            rk = VersionedObjectKey(type="rule", id=rule.rule_id, version=rule.version)
            source_code_warnings.append(
                issue_v2(
                    "SOURCE_CODE_MISSING",
                    "rule",
                    rule.rule_id,
                    pointer("rules", ri, "definition", "coverage" if defn.coverage is not None else "codes"),
                    "Referenced catalog code(s) are missing or deleted from source; old value retained for review",
                    "Review whether this rule version should be updated",
                    severity="review",
                    version=rule.version,
                    related_objects=[rk],
                    reason="catalog_source_code_deleted" if hit_deleted and not hit_missing else "catalog_source_code_missing",
                )
            )

    missing_by_rule = missing_code_issues(model, idx) if current_admission else {}
    if current_admission:
        source_code_warnings = [issue for issues in missing_by_rule.values() for issue in issues]
        effective_keys.difference_update(missing_by_rule)

    # Branch B: Scope admission & dependency closure
    scope_issues: list[IssueV2] = []
    if (
        model.baseline_boundary.verification == "review_required"
        and model.scope.context == model.baseline_boundary.context
    ):
        scope_issues.append(issue_v2(
            "REVIEW_REQUIRED", "model", model.model_id, "/baseline_boundary/verification",
            "Latest baseline cannot be proved; publication requires verified baseline evidence",
            "Verify current baseline restrictions or switch scope.context to re-review",
            reason="latest_baseline_unprovable",
        ))
    dependency_keys: set[ObjectKey] = set()
    if model.scope.purpose == "candidate":
        if not is_scope_empty_v2(model.scope):
            scope_issues.append(
                issue_v2(
                    "SCOPE_OPEN",
                    "scope",
                    None,
                    "/scope",
                    "Candidate scope requires all selection lists to be empty",
                    "Clear all scope selection lists for a candidate document",
                    reason="candidate_scope_nonempty",
                )
            )
    else:
        if not model.scope.node_ids:
            scope_issues.append(
                issue_v2(
                    "SCOPE_OPEN",
                    "scope",
                    None,
                    "/scope/node_ids",
                    "Confirmed scope requires at least one node",
                    "Select at least one confirmed node",
                    reason="confirmed_scope_no_nodes",
                )
            )
        # Check every selected object for effective confirmation and direct deps
        closure_queue: deque[ObjectKey] = deque(sorted(selected, key=object_key_order))
        visited_closure: set[ObjectKey] = set(selected)
        while closure_queue:
            cur_key = closure_queue.popleft()
            dependency_keys.add(cur_key)
            deps, missing_dep_issues = direct_scope_dependencies_v2(cur_key, idx)
            if cur_key in selected:
                scope_issues.extend(object_issues_map.get(cur_key, ()))
                scope_issues.extend(missing_dep_issues)
                omitted = sorted(deps - selected, key=object_key_order)
                if omitted:
                    # Distinguish unconfirmed omitted deps vs confirmed omitted deps:
                    # Existing object omitted from scope -> SCOPE_OPEN (Spec §3.1: 已有对象漏选必要依赖报 SCOPE_OPEN)
                    scope_issues.append(
                        issue_v2(
                            "SCOPE_OPEN",
                            cur_key.type,
                            cur_key.id,
                            idx.by_key[cur_key][2],
                            "Confirmed scope omits required related object(s)",
                            "Include all required dependencies in scope or remove the dependent object",
                            purpose=getattr(cur_key, "purpose", None),
                            version=getattr(cur_key, "version", None),
                            related_objects=omitted,
                            reason="scope_dependency_omitted",
                        )
                    )
            for d in sorted(deps, key=object_key_order):
                if d not in visited_closure:
                    visited_closure.add(d)
                    closure_queue.append(d)

        # Check contradictory rule details across selected rule_applicability entries
        selected_ra_ids = {k.id for k in selected if k.type == "rule_applicability"}
        scope_issues.extend(_check_rule_contradictions(selected_ra_ids, idx))

        # R02: Parallel directed edges in confirmed scope must carry distinct channel_identity evidence
        scope_issues.extend(
            parallel_channel_evidence_issues(model, idx, active_edge_ids=set(model.scope.edge_ids))
        )

        # R05: Standalone confirmed physical storage capabilities in scope must declare body_type & carrier_type fit rules
        for cid in sorted(model.scope.capability_ids):
            cap = idx.capabilities[cid][1]
            if cap.kind != "storage":
                continue
            ck = PlainObjectKey(type="capability", id=cid)
            missing_fit = storage_capability_fit_missing(cap, idx, effective_keys, selected=selected, require_selected=True)
            if missing_fit:
                scope_issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "capability",
                        cid,
                        idx.by_key[ck][2],
                        f"Physical storage capability {cid!r} lacks required fit rule_applicability: {missing_fit}",
                        "Confirm and select body_type and carrier_type applicability on the storage capability",
                        related_objects=[ck],
                        reason="required_condition_missing",
                    )
                )

    missing_code_blocks = sorted_issues_v2([
        issue.model_copy(update={"severity": "error"}) if model.scope.purpose == "confirmed" else issue
        for key, issues in missing_by_rule.items()
        if model.scope.purpose == "candidate" or key in dependency_keys
        for issue in issues
    ])
    if model.scope.purpose == "confirmed":
        scope_issues.extend(missing_code_blocks)
        if current_admission:
            source_code_warnings = [issue for key, issues in missing_by_rule.items()
                                    if key not in dependency_keys for issue in issues]
            resources_by_id = defaultdict(list)
            for key in sorted(dependency_keys, key=object_key_order):
                if key.type == "resource":
                    resources_by_id[key.id].append(key)
            for identity, keys in resources_by_id.items():
                if len(keys) > 1:
                    scope_issues.append(issue_v2(
                        "SCOPE_OPEN", "resource", identity, "/scope/resource_refs",
                        "Confirmed scope contains multiple versions of the shared resource",
                        "Use one version of each shared resource in scope",
                        related_objects=keys, reason="multiple_resource_versions",
                    ))

    # Branch C: Extract proposed authorizations & check capabilities / independent hard limits (§3.2)
    proposed_edge_purposes: dict[str, set[Purpose]] = defaultdict(set)
    baseline_issues: list[IssueV2] = []
    pvc_mode_by_node = {mode.node_id: mode for mode in model.pvc_oven_modes}
    stopped_set = set(model.baseline.stopped_spray_ids)
    cond_edges = set(model.baseline.conditional_edge_ids)
    cond_purposes = {(pk.edge_id, pk.purpose) for pk in model.baseline.conditional_purposes}
    spray_cap_nodes = {
        cap.node_id for cap in model.capabilities if cap.kind == "operation" and cap.operation == "spray"
    }

    if model.scope.purpose == "confirmed":
        # Check purpose_keys selected under non-purpose_restricted parent edges
        for pk in model.scope.purpose_keys:
            edge = idx.edges[pk.edge_id][1]
            if edge.route_status != "purpose_restricted":
                baseline_issues.append(
                    issue_v2(
                        "BASELINE_CONFLICT",
                        "purpose_permission",
                        pk.edge_id,
                        idx.by_key[PlainObjectKey(type="edge", id=pk.edge_id)][2],
                        f"Scope cannot activate purpose {pk.purpose!r} under edge with route_status={edge.route_status!r}",
                        "Remove the purpose_key from scope or set parent edge to purpose_restricted",
                        purpose=pk.purpose,
                        related_objects=[PurposePermissionKey(type="purpose_permission", id=pk.edge_id, purpose=pk.purpose)],
                        witness_edge_ids=[pk.edge_id],
                        reason="purpose_selected_under_non_restricted_edge",
                    )
                )

        for eid in sorted(model.scope.edge_ids):
            edge = idx.edges[eid][1]
            if edge.route_status == "allowed":
                # Even if parent edge is unreviewed, universal allowed proposes all 3 purposes!
                proposed_edge_purposes[eid].update(PURPOSES)
            elif edge.route_status == "purpose_restricted":
                for pk in model.scope.purpose_keys:
                    if pk.edge_id != eid:
                        continue
                    ppk = PurposePermissionKey(type="purpose_permission", id=eid, purpose=pk.purpose)
                    pp = idx.purpose_permissions[(eid, pk.purpose)][1]
                    # Spec V0.2 §3.2: ONLY confirmed selected allowed sub-items propose authorization!
                    if ppk in effective_keys and pp.route_status == "allowed":
                        proposed_edge_purposes[eid].add(pk.purpose)

        # Check independent hard limits & capabilities on proposed authorizations
        for eid, purps in sorted(proposed_edge_purposes.items()):
            edge = idx.edges[eid][1]
            ek = PlainObjectKey(type="edge", id=eid)
            epath = idx.by_key[ek][2]
            pvc_mode = pvc_mode_by_node.get(edge.to_id)

            # Independent conditional_edge_ids overlap
            if eid in cond_edges:
                baseline_issues.append(
                    issue_v2(
                        "BASELINE_CONFLICT",
                        "edge",
                        eid,
                        "/baseline/conditional_edge_ids",
                        f"Proposed authorization on edge {eid!r} overlaps independent conditional_edge_ids",
                        "Resolve the independent conditional restriction before permitting traffic",
                        related_objects=[ek],
                        witness_edge_ids=[eid],
                        reason="conditional_edge_conflict",
                    )
                )

            for p in sorted(purps):
                target_key: ObjectKey = (
                    PurposePermissionKey(type="purpose_permission", id=eid, purpose=p)
                    if edge.route_status == "purpose_restricted"
                    else ek
                )
                target_purpose = p if edge.route_status == "purpose_restricted" else None

                # Independent conditional_purposes overlap
                if (eid, p) in cond_purposes:
                    baseline_issues.append(
                        issue_v2(
                            "BASELINE_CONFLICT",
                            target_key.type,
                            eid,
                            "/baseline/conditional_purposes",
                            f"Proposed authorization on ({eid!r}, {p!r}) overlaps independent conditional_purposes",
                            "Use purpose_restricted for permitted purposes or resolve the conditional restriction",
                            purpose=p,
                            related_objects=[target_key],
                            witness_edge_ids=[eid],
                            reason="conditional_purpose_conflict",
                        )
                    )

                # Stopped spray booth hard limit
                if p == "production" and edge.to_id in stopped_set:
                    baseline_issues.append(
                        issue_v2(
                            "BASELINE_CONFLICT",
                            target_key.type,
                            eid,
                            "/baseline/stopped_spray_ids",
                            f"Proposed production authorization on {eid!r} enters stopped spray booth {edge.to_id!r}",
                            "Remove production/universal authorization or switch baseline context to reopen booth",
                            purpose=target_purpose,
                            related_objects=[target_key, PlainObjectKey(type="node", id=edge.to_id)],
                            witness_edge_ids=[eid],
                            reason="stopped_spray_production_conflict",
                        )
                    )

                # PVC C / D hard limits
                if pvc_mode is not None:
                    if pvc_mode.configuration == "D":
                        baseline_issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                target_key.type,
                                eid,
                                idx.by_key[PlainObjectKey(type="pvc_oven_mode", id=edge.to_id)][2],
                                f"PVC oven {edge.to_id!r} in configuration D prohibits all new entry ({p!r})",
                                "Do not grant entry permissions into a configuration D oven",
                                purpose=p,
                                related_objects=[target_key, PlainObjectKey(type="pvc_oven_mode", id=edge.to_id)],
                                witness_edge_ids=[eid],
                                reason="pvc_d_entry_conflict",
                            )
                        )
                    elif pvc_mode.configuration == "C" and p == "production":
                        baseline_issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                target_key.type,
                                eid,
                                idx.by_key[PlainObjectKey(type="pvc_oven_mode", id=edge.to_id)][2],
                                f"PVC oven {edge.to_id!r} in configuration C prohibits production/universal entry",
                                "Use purpose_restricted to authorize only storage/transit on a configuration C oven",
                                purpose=target_purpose,
                                related_objects=[target_key, PlainObjectKey(type="pvc_oven_mode", id=edge.to_id)],
                                witness_edge_ids=[eid],
                                reason="pvc_c_production_conflict",
                            )
                        )

                # Capability & required condition checks for (eid, p)
                if edge.route_status == "allowed":
                    declared_cids = list(getattr(edge, f"{p}_capability_ids"))
                    extra_ra_ids = list(edge.rule_applicability_ids)
                else:
                    pp = idx.purpose_permissions[(eid, p)][1]
                    declared_cids = list(pp.capability_ids)
                    extra_ra_ids = list(edge.rule_applicability_ids) + list(pp.rule_applicability_ids)

                def _check_matching_caps(expected_kind: str, *, allow_transport_for_prod: bool = False) -> list[Any]:
                    matched_caps = []
                    for cid in declared_cids:
                        cap = idx.capabilities[cid][1]
                        if cap.node_id != edge.to_id:
                            continue
                        if cap.kind == expected_kind or (allow_transport_for_prod and cap.kind == "transport"):
                            matched_caps.append(cap)
                    return matched_caps

                if p == "storage":
                    matched = _check_matching_caps("storage")
                    if not matched:
                        # Check if a confirmed storage capability exists on to_id but wasn't declared/selected
                        node_storage_caps = [
                            c for _, c in idx.capabilities.values()
                            if c.node_id == edge.to_id and c.kind == "storage"
                        ]
                        confirmed_unselected = [
                            c for c in node_storage_caps
                            if PlainObjectKey(type="capability", id=c.capability_id) in effective_keys
                            and PlainObjectKey(type="capability", id=c.capability_id) not in selected
                        ]
                        if confirmed_unselected:
                            scope_issues.append(
                                issue_v2(
                                    "SCOPE_OPEN",
                                    target_key.type,
                                    eid,
                                    epath,
                                    f"Storage authorization on {eid!r} omits confirmed storage capability on {edge.to_id!r}",
                                    "Attach and select the storage capability in scope",
                                    purpose=p,
                                    related_objects=[
                                        PlainObjectKey(type="capability", id=c.capability_id)
                                        for c in confirmed_unselected
                                    ],
                                    witness_edge_ids=[eid],
                                    reason="storage_capability_omitted",
                                )
                            )
                        else:
                            scope_issues.append(
                                issue_v2(
                                    "REVIEW_REQUIRED",
                                    target_key.type,
                                    eid,
                                    epath,
                                    f"Storage authorization on {eid!r} requires a confirmed physical storage capability on {edge.to_id!r}",
                                    "Register and confirm a physical storage capability on the target node or use purpose_restricted",
                                    purpose=p,
                                    related_objects=[target_key, PlainObjectKey(type="node", id=edge.to_id)],
                                    witness_edge_ids=[eid],
                                    reason="storage_capability_missing",
                                )
                            )
                    else:
                        # Physical storage requires body_type and carrier_type fit rules!
                        cap_ra = list(extra_ra_ids)
                        for c in matched:
                            cap_ra.extend(c.rule_applicability_ids)
                        covered = _effective_ra_condition_keys(cap_ra, selected, idx, effective_keys)
                        missing_conds = sorted({"body_type", "carrier_type"} - covered)
                        if missing_conds:
                            scope_issues.append(
                                issue_v2(
                                    "REVIEW_REQUIRED",
                                    target_key.type,
                                    eid,
                                    epath,
                                    f"Storage authorization on {eid!r} lacks required physical fit rule_applicability: {missing_conds}",
                                    "Confirm body_type and carrier_type applicability (all_allowed_confirmed,明细 or not_applicable)",
                                    purpose=p,
                                    related_objects=[target_key, *(PlainObjectKey(type="capability", id=c.capability_id) for c in matched)],
                                    witness_edge_ids=[eid],
                                    reason="required_condition_missing",
                                )
                            )

                elif p == "transit":
                    matched = _check_matching_caps("transport")
                    if not matched:
                        node_tr_caps = [
                            c for _, c in idx.capabilities.values()
                            if c.node_id == edge.to_id and c.kind == "transport"
                        ]
                        confirmed_unselected = [
                            c for c in node_tr_caps
                            if PlainObjectKey(type="capability", id=c.capability_id) in effective_keys
                            and PlainObjectKey(type="capability", id=c.capability_id) not in selected
                        ]
                        if confirmed_unselected:
                            scope_issues.append(
                                issue_v2(
                                    "SCOPE_OPEN",
                                    target_key.type,
                                    eid,
                                    epath,
                                    f"Transit authorization on {eid!r} omits confirmed transport capability on {edge.to_id!r}",
                                    "Attach and select the transport capability in scope",
                                    purpose=p,
                                    related_objects=[
                                        PlainObjectKey(type="capability", id=c.capability_id)
                                        for c in confirmed_unselected
                                    ],
                                    witness_edge_ids=[eid],
                                    reason="transport_capability_omitted",
                                )
                            )
                        else:
                            scope_issues.append(
                                issue_v2(
                                    "REVIEW_REQUIRED",
                                    target_key.type,
                                    eid,
                                    epath,
                                    f"Transit authorization on {eid!r} requires a confirmed transport capability on {edge.to_id!r}",
                                    "Register and confirm a transport capability on the target node",
                                    purpose=p,
                                    related_objects=[target_key, PlainObjectKey(type="node", id=edge.to_id)],
                                    witness_edge_ids=[eid],
                                    reason="transport_capability_missing",
                                )
                            )
                    else:
                        cap_ra = list(extra_ra_ids)
                        for c in matched:
                            cap_ra.extend(c.rule_applicability_ids)
                        covered = _effective_ra_condition_keys(cap_ra, selected, idx, effective_keys)
                        missing_conds = sorted({"body_type", "carrier_type"} - covered)
                        if missing_conds:
                            scope_issues.append(
                                issue_v2(
                                    "REVIEW_REQUIRED",
                                    target_key.type,
                                    eid,
                                    epath,
                                    f"Transit authorization on {eid!r} lacks required channel/transfer rule_applicability: {missing_conds}",
                                    "Confirm body_type and carrier_type applicability",
                                    purpose=p,
                                    related_objects=[target_key, *(PlainObjectKey(type="capability", id=c.capability_id) for c in matched)],
                                    witness_edge_ids=[eid],
                                    reason="required_condition_missing",
                                )
                            )

                elif p == "production":
                    to_has_op = any(
                        c.node_id == edge.to_id and c.kind == "operation" for _, c in idx.capabilities.values()
                    )
                    matched = _check_matching_caps("operation", allow_transport_for_prod=not to_has_op)
                    if not matched:
                        expected_desc = "operation" if to_has_op else "transport"
                        node_caps = [
                            c for _, c in idx.capabilities.values()
                            if c.node_id == edge.to_id and c.kind == expected_desc
                        ]
                        confirmed_unselected = [
                            c for c in node_caps
                            if PlainObjectKey(type="capability", id=c.capability_id) in effective_keys
                            and PlainObjectKey(type="capability", id=c.capability_id) not in selected
                        ]
                        if confirmed_unselected:
                            scope_issues.append(
                                issue_v2(
                                    "SCOPE_OPEN",
                                    target_key.type,
                                    eid,
                                    epath,
                                    f"Production authorization on {eid!r} omits confirmed {expected_desc} capability on {edge.to_id!r}",
                                    "Attach and select the capability in scope",
                                    purpose=p,
                                    related_objects=[
                                        PlainObjectKey(type="capability", id=c.capability_id)
                                        for c in confirmed_unselected
                                    ],
                                    witness_edge_ids=[eid],
                                    reason="production_capability_omitted",
                                )
                            )
                        else:
                            scope_issues.append(
                                issue_v2(
                                    "REVIEW_REQUIRED",
                                    target_key.type,
                                    eid,
                                    epath,
                                    f"Production authorization on {eid!r} requires a confirmed {expected_desc} capability on {edge.to_id!r}",
                                    "Register and confirm the required capability on the target node",
                                    purpose=p,
                                    related_objects=[target_key, PlainObjectKey(type="node", id=edge.to_id)],
                                    witness_edge_ids=[eid],
                                    reason="production_capability_missing",
                                )
                            )
                    else:
                        # R03: Match operation capabilities & rule_applicability against active production_sections!
                        edge_sections = [
                            idx.production_sections[rel.production_section_id][1]
                            for rel in model.production_relations
                            if rel.edge_id == eid and rel.kind in _ROUND_REL_KINDS
                        ]
                        to_node = idx.nodes[edge.to_id][1]
                        to_skind = _node_section_kind(edge.to_id, idx)
                        cap_ra = list(extra_ra_ids)
                        for c in matched:
                            cap_ra.extend(c.rule_applicability_ids)

                        if to_has_op and edge_sections:
                            for ps in edge_sections:
                                sec_matched = [c for c in matched if capability_matches_production_section(c, ps, idx)]
                                if not sec_matched:
                                    baseline_issues.append(
                                        issue_v2(
                                            "BASELINE_CONFLICT",
                                            target_key.type,
                                            eid,
                                            epath,
                                            f"Declared capability on {edge.to_id!r} does not cover production_section {ps.production_section_id!r} (operation={ps.operation!r}, step_codes={ps.step_codes!r})",
                                            "Attach a matching operation capability covering the section's process section, operation and step_codes",
                                            purpose=p,
                                            related_objects=[
                                                target_key,
                                                PlainObjectKey(type="production_section", id=ps.production_section_id),
                                                *(PlainObjectKey(type="capability", id=c.capability_id) for c in matched),
                                            ],
                                            witness_edge_ids=[eid],
                                            reason="capability_section_step_mismatch",
                                        )
                                    )
                                elif to_skind in ("topcoat_main", "topcoat_bypass_41") and ps.operation == "spray":
                                    covered = _effective_ra_condition_keys(
                                        cap_ra,
                                        selected,
                                        idx,
                                        effective_keys,
                                        process_section_id=ps.process_section_id,
                                        production_section_id=ps.production_section_id,
                                        operation=ps.operation,
                                        required_step_codes=ps.step_codes,
                                    )
                                    missing_conds = sorted({"body_type", "color", "body_type_color"} - covered)
                                    if missing_conds:
                                        scope_issues.append(
                                            issue_v2(
                                                "REVIEW_REQUIRED",
                                                target_key.type,
                                                eid,
                                                epath,
                                                f"Topcoat spray production on {eid!r} lacks required rule_applicability for section {ps.production_section_id!r}: {missing_conds}",
                                                "Confirm body_type, color and body_type_color applicability matching the section and step_codes",
                                                purpose=p,
                                                related_objects=[
                                                    target_key,
                                                    PlainObjectKey(type="production_section", id=ps.production_section_id),
                                                    *(PlainObjectKey(type="capability", id=c.capability_id) for c in sec_matched),
                                                ],
                                                witness_edge_ids=[eid],
                                                reason="required_condition_missing",
                                            )
                                        )
                        elif to_skind in ("topcoat_main", "topcoat_bypass_41") and any(
                            c.kind == "operation" and c.operation == "spray" for c in matched
                        ):
                            req_steps = sorted({sc for c in matched if c.operation == "spray" for sc in c.step_codes})
                            covered = _effective_ra_condition_keys(
                                cap_ra,
                                selected,
                                idx,
                                effective_keys,
                                process_section_id=to_node.process_section_id,
                                operation="spray",
                                required_step_codes=req_steps,
                            )
                            missing_conds = sorted({"body_type", "color", "body_type_color"} - covered)
                            if missing_conds:
                                scope_issues.append(
                                    issue_v2(
                                        "REVIEW_REQUIRED",
                                        target_key.type,
                                        eid,
                                        epath,
                                        f"Topcoat spray production on {eid!r} lacks required rule_applicability: {missing_conds}",
                                        "Confirm body_type, color and body_type_color applicability",
                                        purpose=p,
                                        related_objects=[target_key, *(PlainObjectKey(type="capability", id=c.capability_id) for c in matched)],
                                        witness_edge_ids=[eid],
                                        reason="required_condition_missing",
                                    )
                                )
                        elif not to_has_op:
                            covered = _effective_ra_condition_keys(
                                cap_ra,
                                selected,
                                idx,
                                effective_keys,
                                process_section_id=to_node.process_section_id,
                            )
                            missing_conds = sorted({"body_type", "carrier_type"} - covered)
                            if missing_conds:
                                scope_issues.append(
                                    issue_v2(
                                        "REVIEW_REQUIRED",
                                        target_key.type,
                                        eid,
                                        epath,
                                        f"Intermediate production segment {eid!r} lacks required rule_applicability: {missing_conds}",
                                        "Confirm body_type and carrier_type applicability",
                                        purpose=p,
                                        related_objects=[target_key, *(PlainObjectKey(type="capability", id=c.capability_id) for c in matched)],
                                        witness_edge_ids=[eid],
                                        reason="required_condition_missing",
                                    )
                                )

    # Branch D: D4 full-graph role coverage, supply-to-spray closure, same-line & Bypass 41
    d4_issues = _d4_checks(model, idx, selected, effective_keys, proposed_edge_purposes)

    # Compute per-purpose decisions & storage exits
    per_purpose_decisions = _compute_per_purpose_decisions(
        model, idx, selected, effective_keys, pvc_mode_by_node
    )
    storage_exits, storage_exit_confirmed_nodes = _evaluate_storage_exits(
        model, idx, selected, effective_keys, per_purpose_decisions, proposed_edge_purposes
    )

    # Branch E: D3 baseline_boundary checks
    boundary_eval = evaluate_boundary_v2(
        model,
        idx,
        resolution,
        proposed_edge_purposes=proposed_edge_purposes,
        storage_exit_confirmed_nodes=storage_exit_confirmed_nodes,
        check_confirmed_only=True,
        current_admission=current_admission,
    )

    # Conditional edge/purpose informational review diagnostics
    conditional_issues: list[IssueV2] = []
    for ei, edge in enumerate(model.edges):
        if edge.route_status == "conditional":
            conditional_issues.append(
                issue_v2(
                    "ROUTE_CONDITIONAL",
                    "edge",
                    edge.edge_id,
                    pointer("edges", ei, "route_status"),
                    "Edge permission is conditional",
                    "Verify the condition before permitting traffic",
                    severity="review",
                    related_objects=[PlainObjectKey(type="edge", id=edge.edge_id)],
                    reason="route_conditional",
                )
            )
    for pi, pp in enumerate(model.purpose_permissions):
        if pp.route_status == "conditional":
            conditional_issues.append(
                issue_v2(
                    "ROUTE_CONDITIONAL",
                    "purpose_permission",
                    pp.edge_id,
                    pointer("purpose_permissions", pi, "route_status"),
                    "Purpose permission is conditional",
                    "Verify the condition before permitting traffic",
                    severity="review",
                    purpose=pp.purpose,
                    related_objects=[PurposePermissionKey(type="purpose_permission", id=pp.edge_id, purpose=pp.purpose)],
                    reason="purpose_conditional",
                )
            )

    problems = [
        *res_issues,
        *scope_issues,
        *baseline_issues,
        *d4_issues,
        *boundary_eval.issues,
        *conditional_issues,
        *source_code_warnings,
        *_outside_scope_issues_v2(model, idx, selected),
    ]
    source_issues = [upgrade_issue_to_v2(i) for i in source.issues]
    all_issues = sorted_issues_v2([*problems, *input_change, *source_issues, *background])
    excluded = _excluded_objects_v2(model, idx, selected)
    checklist = ChecklistV2(
        issues=all_issues,
        excluded=excluded,
        unassigned_keys=list(resolution.unassigned_keys),
    )

    blocked_input = any(
        entry.code in {"CONFIG_CHANGED", "BASELINE_MISSING", "REVISION_CONFLICT"}
        for entry in input_change
    )
    ownership_ok = all(entry.severity != "error" for entry in res_issues)
    static_errors = [
        entry
        for entry in (*scope_issues, *baseline_issues, *d4_issues, *boundary_eval.issues)
        if entry.severity == "error"
    ]
    scope_ok = model.scope.purpose == "confirmed" and ownership_ok and not blocked_input and not static_errors
    can_publish = ownership_ok and not blocked_input and (
        (model.scope.purpose == "candidate" and not any(e.severity == "error" for e in scope_issues))
        or scope_ok
    )

    permits = tuple(
        _build_permit_views(
            model,
            idx,
            selected,
            per_purpose_decisions,
            storage_exits,
            scope_ok=scope_ok,
        )
    )
    sorted_deps = tuple(sorted(dependency_keys, key=object_key_order)) if model.scope.purpose == "confirmed" else ()

    replay_mismatch = False
    # Independent replay verification for ReleaseV2 (§5 & B1-11)
    if isinstance(model, ReleaseV2):
        mismatches: list[str] = []
        admission = model.freeze.admission
        replay_vouchers = []
        if admission is not None and admission.missing_code_blocks != missing_code_blocks:
            mismatches.append("/freeze/admission/missing_code_blocks")
        # 1. Verify freeze.content_sha256 over canonical JSON
        expected_sha = compute_release_v2_content_sha256(
            raw_bytes_dict if raw_bytes_dict is not None else model
        )
        if model.freeze.content_sha256 != expected_sha:
            mismatches.append("/freeze/content_sha256")
        # 2. Verify checklist issues (excluding valid external warnings) & exact sorted order
        frozen_issues = [entry for entry in model.checklist.issues if not _external_issue_v2(entry)]
        if (
            frozen_issues != sorted_issues_v2(problems)
            or model.checklist.issues != sorted_issues_v2(model.checklist.issues)
        ):
            mismatches.append("/checklist/issues")
        if model.checklist.excluded != checklist.excluded:
            mismatches.append("/checklist/excluded")
        if model.checklist.unassigned_keys != checklist.unassigned_keys:
            mismatches.append("/checklist/unassigned_keys")
        # 3. Verify mapping resolved_keys
        for mi, mapping in enumerate(model.mappings):
            if tuple(mapping.resolved_keys) != resolution.mapping_keys[mapping.mapping_id]:
                mismatches.append(pointer("mappings", mi, "resolved_keys"))
        # 4. Verify freeze dependency_keys & 4 permits (node_ids, edge_ids, decisions, storage_exits)
        if tuple(model.freeze.dependency_keys) != sorted_deps:
            mismatches.append("/freeze/dependency_keys")
        if tuple(model.freeze.permits) != permits:
            mismatches.append("/freeze/permits")
        # 5. Verify boundary replacement vouchers generated for this release revision
        if model.scope.purpose == "confirmed" and scope_ok:
            # Strip vouchers from THIS revision to recompute what this revision should have added.
            stripped_entries = []
            for entry in model.baseline_boundary.entries:
                older_reps = [r for r in entry.replacements if r.revision != model.revision]
                stripped_entries.append(entry.model_copy(update={"replacements": older_reps}))
            stripped_boundary = model.baseline_boundary.model_copy(update={"entries": stripped_entries})
            stripped_model = model.model_copy(update={"baseline_boundary": stripped_boundary})
            re_eval = evaluate_boundary_v2(
                stripped_model,
                idx,
                resolution,
                proposed_edge_purposes=proposed_edge_purposes,
                storage_exit_confirmed_nodes=storage_exit_confirmed_nodes,
                check_confirmed_only=True,
                current_admission=current_admission,
            )
            replay_vouchers = [voucher for _, voucher in re_eval.replacements]
            expected_boundary = apply_boundary_replacements(stripped_boundary, re_eval.replacements)
            if any(i.severity == "error" for i in re_eval.issues):
                mismatches.append("/baseline_boundary")
            for ei, (frozen_e, exp_e) in enumerate(zip(model.baseline_boundary.entries, expected_boundary.entries)):
                if frozen_e.replacements != exp_e.replacements:
                    mismatches.append(pointer("baseline_boundary", "entries", ei, "replacements"))
        if admission is not None and admission.boundary_vouchers != replay_vouchers:
            mismatches.append("/freeze/admission/boundary_vouchers")

        if mismatches:
            replay_mismatch = True
            replay_issues = list(checklist.issues)
            for mpath in mismatches:
                replay_issues.append(
                    issue_v2(
                        "RELEASE_INCONSISTENT",
                        "release",
                        None,
                        mpath,
                        "Frozen 2.0 release value differs from recomputed result",
                        "Use an intact published 2.0 release",
                        reason="freeze_recompute_mismatch",
                    )
                )
            checklist = checklist.model_copy(update={"issues": sorted_issues_v2(replay_issues)})
            can_publish = False
            scope_ok = False
            permits = _empty_permits()
        else:
            checklist = model.checklist

    return ModelValidationV2(
        model=model,
        checklist=checklist,
        resolution=resolution,
        can_save=isinstance(model, DraftV2) and not blocked_input,
        can_publish=can_publish,
        permits=permits,
        dependency_keys=sorted_deps,
        boundary_replacements=tuple(boundary_eval.replacements),
        missing_code_blocks=tuple(missing_code_blocks),
        review_result=review_result,
        read_only=False,
        effective_review_keys=(
            tuple(sorted(effective_keys, key=object_key_order))
            if not blocked_input and not replay_mismatch
            else None
        ),
    )


def build_release_v2_from_validation(
    draft: DraftV2,
    checked: ModelValidationV2,
    published_at: str,
) -> ReleaseV2:
    """Assemble an immutable ReleaseV2 with replacement vouchers and freeze content_sha256."""
    assert checked.resolution is not None
    updated_boundary = draft.baseline_boundary
    if draft.scope.purpose == "confirmed" and checked.boundary_replacements:
        updated_boundary = apply_boundary_replacements(
            draft.baseline_boundary, list(checked.boundary_replacements)
        )
    raw = draft.model_dump(mode="python")
    raw["document_type"] = "release"
    raw["published_at"] = published_at
    raw["baseline_boundary"] = updated_boundary.model_dump(mode="python")
    raw["checklist"] = checked.checklist.model_dump(mode="python")
    for mapping in raw["mappings"]:
        keys = checked.resolution.mapping_keys[mapping["mapping_id"]]
        mapping["resolved_keys"] = [k.model_dump(mode="python") for k in keys]
    raw["freeze"] = {
        "validation_version": "2.0",
        "dependency_keys": [k.model_dump(mode="python") for k in checked.dependency_keys],
        "permits": [pv.model_dump(mode="python") for pv in checked.permits],
        "admission": {
            "missing_code_blocks": [issue.model_dump(mode="python") for issue in checked.missing_code_blocks],
            "boundary_vouchers": [voucher.model_dump(mode="python") for _, voucher in checked.boundary_replacements],
        },
        "content_sha256": "0" * 64,
    }
    raw["freeze"]["content_sha256"] = compute_release_v2_content_sha256(raw)
    release = parse_document(raw)
    assert isinstance(release, ReleaseV2)
    return release


def convert_v2_release_to_v1(
    release_v2: ReleaseV2 | bytes,
    *,
    allow_stricter: bool = True,
) -> tuple[Release, dict[str, Any]]:
    """Explicitly convert a verified 2.0 Release to a 1.0 Release with strict equivalence/stricter proof.

    Rejects conversion whenever permission equivalence or stricter safety cannot be proved
    under independent 1.0 replay (Spec V0.2 §5 & B1-11).
    """
    from hashlib import sha256
    from .validation import validate_model as validate_model_v1

    if isinstance(release_v2, bytes):
        source_sha = sha256(release_v2).hexdigest()
        doc = parse_document(release_v2)
    else:
        from .model_v2 import encode_document_v2
        raw_bytes = encode_document_v2(release_v2)
        source_sha = sha256(raw_bytes).hexdigest()
        doc = release_v2

    if not isinstance(doc, ReleaseV2):
        raise TopologyError([
            issue_v2(
                "FORMAT_INVALID",
                "release",
                None,
                "/schema_version",
                "Conversion requires a 2.0 release document",
                "Provide a valid 2.0 release",
                reason="not_v2_release",
            )
        ])

    checked_v2 = validate_model_v2(doc, operation="replay")
    if not checked_v2.can_publish:
        raise TopologyError(checked_v2.issues)

    v2_permitted = checked_v2.permit_view("permitted")
    assert v2_permitted is not None
    v2_permitted_edges = set(v2_permitted.edge_ids)
    v2_permitted_nodes = set(v2_permitted.node_ids)

    # Check if there are per-purpose permissions that are NOT expressible in 1.0 when allow_stricter is False,
    # OR if any edge in v2_permitted has non-empty rules/resources/PVC modes that 1.0 cannot enforce.
    v2_any_purpose_edges: set[str] = set()
    for p in PURPOSES:
        pv = checked_v2.permit_view(p)
        if pv is not None:
            v2_any_purpose_edges.update(pv.edge_ids)

    if not allow_stricter and v2_any_purpose_edges != v2_permitted_edges:
        raise TopologyError([
            issue_v2(
                "BASELINE_CONFLICT",
                "release",
                doc.model_id,
                "/freeze/permits",
                "2.0 release contains purpose-restricted or conditional permissions not equivalent in 1.0",
                "Consume the 2.0 release natively or allow stricter compatible projection",
                reason="v1_conversion_not_equivalent",
            )
        ])

    # Reject if 2.0 release has confirmed purpose-restricted/conditional authorizations and 0 compatible edges
    # when caller expects non-empty conversion? Wait: Spec §5 says:
    # "若另行明确转换，必须绑定源版本、修订与摘要，用 1.0 原规则独立复算，并逐条证明许可等价或更严，无法证明则拒绝交付"
    # Build 1.0 candidate payload keeping ONLY v2_permitted_edges as 'allowed'; others become blocked/conditional/unknown.
    cond_edge_ids = set(doc.baseline.conditional_edge_ids) | {pk.edge_id for pk in doc.baseline.conditional_purposes}
    v1_edges = []
    for edge in doc.edges:
        if edge.edge_id in v2_permitted_edges:
            rs = "allowed"
        elif edge.route_status == "blocked":
            rs = "blocked"
        elif edge.route_status == "conditional" or edge.edge_id in cond_edge_ids:
            rs = "conditional"
        elif edge.route_status == "purpose_restricted":
            rs = "conditional"
        else:
            rs = "unknown"
        v1_edges.append({
            "edge_id": edge.edge_id,
            "from_id": edge.from_id,
            "to_id": edge.to_id,
            "kind": edge.kind,
            "route_status": rs,
            "note": edge.note,
            "review_status": edge.review_status,
            "evidence": [ev.model_dump() for ev in edge.evidence],
            "owner": edge.owner,
            "effective_from": edge.effective_from,
            "context": edge.context,
        })

    v1_nodes = [
        {
            "node_id": n.node_id,
            "name": n.name,
            "kind": n.kind,
            "group_id": n.group_id,
            "line": n.line,
            "binding_status": n.binding_status,
            "note": n.note,
            "review_status": n.review_status,
            "evidence": [ev.model_dump() for ev in n.evidence],
            "owner": n.owner,
            "effective_from": n.effective_from,
            "context": n.context,
        }
        for n in doc.nodes
    ]

    v1_draft_dict = {
        "schema_version": "1.0",
        "document_type": "draft",
        "model_id": doc.model_id,
        "name": doc.name,
        "revision": doc.revision,
        "updated_at": doc.updated_at,
        "device_sha256": doc.device_sha256,
        "device_index": [r.model_dump() for r in doc.device_index],
        "nodes": v1_nodes,
        "edges": v1_edges,
        "groups": [g.model_dump() for g in doc.groups],
        "mappings": [
            {
                "mapping_id": m.mapping_id,
                "node_id": m.node_id,
                "process_area": m.process_area,
                "mode": m.mode,
                "selected_keys": [k.model_dump() for k in m.selected_keys],
                "review_status": m.review_status,
                "evidence": [ev.model_dump() for ev in m.evidence],
                "owner": m.owner,
                "effective_from": m.effective_from,
                "context": m.context,
            }
            for m in doc.mappings
        ],
        "excluded_keys": [ek.model_dump() for ek in doc.excluded_keys],
        "scope": {
            "purpose": doc.scope.purpose,
            "context": doc.scope.context,
            "as_of": doc.scope.as_of,
            "node_ids": list(doc.scope.node_ids),
            "edge_ids": list(doc.scope.edge_ids),
            "mapping_ids": list(doc.scope.mapping_ids),
        },
        "baseline": {
            "pre_start_ids": list(doc.baseline.pre_start_ids),
            "spray_ids": list(doc.baseline.spray_ids),
            "stopped_spray_ids": list(doc.baseline.stopped_spray_ids),
            "conditional_edge_ids": sorted(cond_edge_ids),
        },
        "layout": doc.layout.model_dump(),
    }

    # Recompute 1.0 independently via 1.0 validator!
    v1_checked = validate_model_v1(v1_draft_dict, operation="preview")
    if not v1_checked.can_publish or v1_checked.resolution is None:
        raise TopologyError([
            issue_v2(
                "BASELINE_CONFLICT",
                "release",
                doc.model_id,
                "",
                "Cannot prove valid 1.0 equivalent-or-stricter conversion under 1.0 rules",
                "Consume the 2.0 release natively; 1.0 projection cannot satisfy 1.0 baseline rules",
                reason="v1_conversion_unprovable",
            )
        ])

    # Verify stricter-or-equivalent permission invariant!
    v1_perm_nodes = set(v1_checked.permitted_node_ids)
    v1_perm_edges = set(v1_checked.permitted_edge_ids)
    if not (v1_perm_nodes <= v2_permitted_nodes and v1_perm_edges <= v2_permitted_edges):
        raise TopologyError([
            issue_v2(
                "BASELINE_CONFLICT",
                "release",
                doc.model_id,
                "/freeze/permits",
                "1.0 conversion would expand permissions beyond 2.0 compatible permitted view",
                "Reject conversion to prevent permission widening",
                reason="v1_conversion_widens_permission",
            )
        ])

    v1_rel_dict = dict(v1_draft_dict)
    v1_rel_dict["document_type"] = "release"
    v1_rel_dict["published_at"] = doc.published_at
    v1_rel_dict["checklist"] = v1_checked.checklist.model_dump()
    for m in v1_rel_dict["mappings"]:
        m["resolved_keys"] = [k.model_dump() for k in v1_checked.resolution.mapping_keys[m["mapping_id"]]]
    v1_release = parse_document(v1_rel_dict)
    assert isinstance(v1_release, Release)

    # Final independent 1.0 replay proof!
    replayed = validate_model_v1(v1_release, operation="replay")
    if not replayed.can_publish:
        raise TopologyError([
            issue_v2(
                "BASELINE_CONFLICT",
                "release",
                doc.model_id,
                "",
                "Converted 1.0 release failed independent 1.0 replay verification",
                "Reject unprovable 1.0 conversion",
                reason="v1_conversion_replay_failed",
            )
        ])

    provenance = {
        "source_schema_version": "2.0",
        "source_model_id": doc.model_id,
        "source_revision": doc.revision,
        "source_sha256": source_sha,
        "equivalent": v1_perm_edges == v2_any_purpose_edges,
        "stricter_or_equal": True,
    }
    return v1_release, provenance
