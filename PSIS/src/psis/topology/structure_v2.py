"""Referential, structural and bidirectional consistency checks for 2.0 models."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from .model import pointer
from .model_v2 import (
    BaselineRole,
    Capability,
    Catalog,
    DraftV2,
    EdgeV2,
    IssueV2,
    NodeV2,
    ObjectKey,
    PERMIT_VIEW_ORDER,
    PlainObjectKey,
    ProcessSection,
    ProductionRelation,
    ProductionSection,
    PurposePermission,
    PurposePermissionKey,
    PvcOvenMode,
    ReleaseV2,
    Resource,
    Rule,
    RuleApplicability,
    STEP_CODES_BY_OPERATION,
    VersionRef,
    VersionedObjectKey,
    issue_v2,
    normalize_object_key,
    sorted_issues_v2,
)


@dataclass
class IndexV2:
    process_sections: dict[str, tuple[int, ProcessSection]]
    nodes: dict[str, tuple[int, NodeV2]]
    edges: dict[str, tuple[int, EdgeV2]]
    mappings: dict[str, tuple[int, Any]]
    groups: dict[str, tuple[int, Any]]
    capabilities: dict[str, tuple[int, Capability]]
    purpose_permissions: dict[tuple[str, str], tuple[int, PurposePermission]]
    production_sections: dict[str, tuple[int, ProductionSection]]
    baseline_roles: dict[str, tuple[int, BaselineRole]]
    production_relations: dict[str, tuple[int, ProductionRelation]]
    pvc_oven_modes: dict[str, tuple[int, PvcOvenMode]]
    rule_applicability: dict[str, tuple[int, RuleApplicability]]
    rules: dict[tuple[str, int], tuple[int, Rule]]
    catalogs: dict[tuple[str, int], tuple[int, Catalog]]
    resources: dict[tuple[str, int], tuple[int, Resource]]
    by_key: dict[ObjectKey, tuple[int, Any, str]]
    ra_by_target: dict[ObjectKey, list[str]]
    resources_by_target: dict[ObjectKey, list[VersionRef]]
    def get(self, key: ObjectKey) -> tuple[int, Any, str] | None:
        return self.by_key.get(normalize_object_key(key))

    def contains(self, key: ObjectKey) -> bool:
        return normalize_object_key(key) in self.by_key


def resource_crossing_key(resource: Resource, crossing_id: str) -> tuple[str, str]:
    """Identify one actual crossing in a shared resource's metering domain."""
    return resource.resource_id, crossing_id


def build_index_v2(model: DraftV2 | ReleaseV2) -> IndexV2:
    process_sections = {obj.section_id: (i, obj) for i, obj in enumerate(model.process_sections)}
    nodes = {obj.node_id: (i, obj) for i, obj in enumerate(model.nodes)}
    edges = {obj.edge_id: (i, obj) for i, obj in enumerate(model.edges)}
    mappings = {obj.mapping_id: (i, obj) for i, obj in enumerate(model.mappings)}
    groups = {obj.group_id: (i, obj) for i, obj in enumerate(model.groups)}
    capabilities = {obj.capability_id: (i, obj) for i, obj in enumerate(model.capabilities)}
    purpose_permissions = {
        (obj.edge_id, obj.purpose): (i, obj) for i, obj in enumerate(model.purpose_permissions)
    }
    production_sections = {
        obj.production_section_id: (i, obj) for i, obj in enumerate(model.production_sections)
    }
    baseline_roles = {obj.role_id: (i, obj) for i, obj in enumerate(model.baseline_roles)}
    production_relations = {
        obj.relation_id: (i, obj) for i, obj in enumerate(model.production_relations)
    }
    pvc_oven_modes = {obj.node_id: (i, obj) for i, obj in enumerate(model.pvc_oven_modes)}
    rule_applicability = {
        obj.applicability_id: (i, obj) for i, obj in enumerate(model.rule_applicability)
    }
    rules = {(obj.rule_id, obj.version): (i, obj) for i, obj in enumerate(model.rules)}
    catalogs = {(obj.catalog_id, obj.version): (i, obj) for i, obj in enumerate(model.catalogs)}
    resources = {(obj.resource_id, obj.version): (i, obj) for i, obj in enumerate(model.resources)}

    by_key: dict[ObjectKey, tuple[int, Any, str]] = {}
    for oid, (i, obj) in nodes.items():
        by_key[PlainObjectKey(type="node", id=oid)] = (i, obj, pointer("nodes", i))
    for oid, (i, obj) in edges.items():
        by_key[PlainObjectKey(type="edge", id=oid)] = (i, obj, pointer("edges", i))
    for oid, (i, obj) in mappings.items():
        by_key[PlainObjectKey(type="mapping", id=oid)] = (i, obj, pointer("mappings", i))
    for oid, (i, obj) in capabilities.items():
        by_key[PlainObjectKey(type="capability", id=oid)] = (i, obj, pointer("capabilities", i))
    for (eid, purpose), (i, obj) in purpose_permissions.items():
        by_key[PurposePermissionKey(type="purpose_permission", id=eid, purpose=purpose)] = (
            i,
            obj,
            pointer("purpose_permissions", i),
        )
    for oid, (i, obj) in production_sections.items():
        by_key[PlainObjectKey(type="production_section", id=oid)] = (
            i,
            obj,
            pointer("production_sections", i),
        )
    for oid, (i, obj) in baseline_roles.items():
        by_key[PlainObjectKey(type="baseline_role", id=oid)] = (i, obj, pointer("baseline_roles", i))
    for oid, (i, obj) in production_relations.items():
        by_key[PlainObjectKey(type="production_relation", id=oid)] = (
            i,
            obj,
            pointer("production_relations", i),
        )
    for oid, (i, obj) in pvc_oven_modes.items():
        by_key[PlainObjectKey(type="pvc_oven_mode", id=oid)] = (i, obj, pointer("pvc_oven_modes", i))
    for oid, (i, obj) in rule_applicability.items():
        by_key[PlainObjectKey(type="rule_applicability", id=oid)] = (
            i,
            obj,
            pointer("rule_applicability", i),
        )
    for (rid, ver), (i, obj) in rules.items():
        by_key[VersionedObjectKey(type="rule", id=rid, version=ver)] = (i, obj, pointer("rules", i))
    for (cid, ver), (i, obj) in catalogs.items():
        by_key[VersionedObjectKey(type="catalog", id=cid, version=ver)] = (
            i,
            obj,
            pointer("catalogs", i),
        )
    for (rid, ver), (i, obj) in resources.items():
        by_key[VersionedObjectKey(type="resource", id=rid, version=ver)] = (
            i,
            obj,
            pointer("resources", i),
        )

    ra_by_target_map: dict[ObjectKey, list[str]] = defaultdict(list)
    for ra in model.rule_applicability:
        ra_by_target_map[normalize_object_key(ra.target)].append(ra.applicability_id)
    ra_by_target = {k: sorted(set(v)) for k, v in ra_by_target_map.items()}

    res_by_target_map: dict[ObjectKey, list[VersionRef]] = defaultdict(list)
    for res in model.resources:
        ref = VersionRef(id=res.resource_id, version=res.version)
        for t in res.targets:
            res_by_target_map[normalize_object_key(t)].append(ref)
    resources_by_target = {
        k: sorted(set(v), key=lambda r: (r.id, r.version)) for k, v in res_by_target_map.items()
    }

    return IndexV2(
        process_sections=process_sections,
        nodes=nodes,
        edges=edges,
        mappings=mappings,
        groups=groups,
        capabilities=capabilities,
        purpose_permissions=purpose_permissions,
        production_sections=production_sections,
        baseline_roles=baseline_roles,
        production_relations=production_relations,
        pvc_oven_modes=pvc_oven_modes,
        rule_applicability=rule_applicability,
        rules=rules,
        catalogs=catalogs,
        resources=resources,
        by_key=by_key,
        ra_by_target=ra_by_target,
        resources_by_target=resources_by_target,
    )


def structural_issues_v2(model: DraftV2 | ReleaseV2) -> list[IssueV2]:
    issues: list[IssueV2] = []
    idx = build_index_v2(model)

    def problem(
        code: str,
        kind: str,
        oid: str | None,
        path: str,
        message: str,
        *,
        purpose=None,
        version=None,
        related_objects=None,
        reason: str | None = None,
    ) -> None:
        issues.append(
            issue_v2(
                code,
                kind,
                oid,
                path,
                message,
                "Correct the identified value or reference explicitly",
                purpose=purpose,
                version=version,
                related_objects=related_objects,
                reason=reason,
            )
        )

    def check_unique(
        values,
        kind: str,
        oid: str | None,
        path: str,
        code: str = "ID_DUPLICATE",
        *,
        purpose=None,
        version=None,
    ) -> None:
        seen = set()
        for i, val in enumerate(values):
            if val in seen:
                problem(
                    code,
                    kind,
                    oid,
                    f"{path}/{i}",
                    f"Repeated value {val!s}",
                    purpose=purpose,
                    version=version,
                    reason="duplicate_value",
                )
            seen.add(val)

    # 1. Collection primary key uniqueness
    def check_collection_unique(items, collection: str, kind: str, id_field: str) -> None:
        seen = set()
        for i, obj in enumerate(items):
            oid = getattr(obj, id_field)
            if oid in seen:
                problem(
                    "ID_DUPLICATE",
                    kind,
                    oid,
                    pointer(collection, i, id_field),
                    f"Duplicate {kind} ID {oid!r}",
                    reason="duplicate_id",
                )
            seen.add(oid)

    check_collection_unique(model.process_sections, "process_sections", "process_section", "section_id")
    check_collection_unique(model.nodes, "nodes", "node", "node_id")
    check_collection_unique(model.edges, "edges", "edge", "edge_id")
    check_collection_unique(model.mappings, "mappings", "mapping", "mapping_id")
    check_collection_unique(model.groups, "groups", "group", "group_id")
    check_collection_unique(model.capabilities, "capabilities", "capability", "capability_id")
    check_collection_unique(
        model.production_sections, "production_sections", "production_section", "production_section_id"
    )
    check_collection_unique(model.baseline_roles, "baseline_roles", "baseline_role", "role_id")
    check_collection_unique(
        model.production_relations, "production_relations", "production_relation", "relation_id"
    )
    check_collection_unique(model.pvc_oven_modes, "pvc_oven_modes", "pvc_oven_mode", "node_id")
    check_collection_unique(
        model.rule_applicability, "rule_applicability", "rule_applicability", "applicability_id"
    )

    seen_pp = set()
    for i, pp in enumerate(model.purpose_permissions):
        k = (pp.edge_id, pp.purpose)
        if k in seen_pp:
            problem(
                "ID_DUPLICATE",
                "purpose_permission",
                pp.edge_id,
                pointer("purpose_permissions", i),
                f"Duplicate purpose_permission ({pp.edge_id!r}, {pp.purpose!r})",
                purpose=pp.purpose,
                reason="duplicate_id",
            )
        seen_pp.add(k)

    for coll, kind, id_field in (
        ("rules", "rule", "rule_id"),
        ("catalogs", "catalog", "catalog_id"),
        ("resources", "resource", "resource_id"),
    ):
        seen_ver = set()
        for i, obj in enumerate(getattr(model, coll)):
            oid = getattr(obj, id_field)
            ver = obj.version
            if (oid, ver) in seen_ver:
                problem(
                    "ID_DUPLICATE",
                    kind,
                    oid,
                    pointer(coll, i),
                    f"Duplicate {kind} ({oid!r}, v{ver})",
                    version=ver,
                    reason="duplicate_version",
                )
            seen_ver.add((oid, ver))

    # 2. Nodes
    for i, node in enumerate(model.nodes):
        if node.group_id is not None and node.group_id not in idx.groups:
            problem(
                "REF_MISSING",
                "node",
                node.node_id,
                pointer("nodes", i, "group_id"),
                f"Missing group {node.group_id!r}",
                reason="ref_missing",
            )
        if node.process_section_id is not None and node.process_section_id not in idx.process_sections:
            problem(
                "REF_MISSING",
                "node",
                node.node_id,
                pointer("nodes", i, "process_section_id"),
                f"Missing process_section {node.process_section_id!r}",
                reason="ref_missing",
            )

    # 3. Capabilities (per-node uniqueness + kind/operation/step_codes/exit_paths)
    seen_node_cap: set[tuple[str, str, str | None]] = set()
    node_has_dry: set[str] = set()
    for i, cap in enumerate(model.capabilities):
        path = pointer("capabilities", i)
        if cap.node_id not in idx.nodes:
            problem("REF_MISSING", "capability", cap.capability_id, f"{path}/node_id",
                    f"Missing node {cap.node_id!r}", reason="ref_missing")
        if cap.kind == "operation":
            if cap.operation is None:
                problem("FORMAT_INVALID", "capability", cap.capability_id, f"{path}/operation",
                        "Operation capability requires a non-null operation", reason="operation_required")
            else:
                if cap.operation == "dry":
                    node_has_dry.add(cap.node_id)
                valid_steps = STEP_CODES_BY_OPERATION[cap.operation]
                check_unique(cap.step_codes, "capability", cap.capability_id, f"{path}/step_codes")
                for si, code in enumerate(cap.step_codes):
                    if code not in valid_steps:
                        problem("FORMAT_INVALID", "capability", cap.capability_id,
                                f"{path}/step_codes/{si}",
                                f"Step code {code!r} does not match operation {cap.operation!r}",
                                reason="step_code_mismatch")
        else:
            if cap.operation is not None:
                problem("FORMAT_INVALID", "capability", cap.capability_id, f"{path}/operation",
                        "Non-operation capability must have operation=null", reason="operation_forbidden")
            if cap.step_codes:
                problem("FORMAT_INVALID", "capability", cap.capability_id, f"{path}/step_codes",
                        "Non-operation capability must have empty step_codes", reason="step_codes_forbidden")
        if cap.kind != "storage" and cap.exit_paths:
            problem("FORMAT_INVALID", "capability", cap.capability_id, f"{path}/exit_paths",
                    "Only storage capabilities may declare exit_paths", reason="exit_paths_forbidden")
        slot = (cap.node_id, cap.kind, cap.operation)
        if slot in seen_node_cap:
            problem("ID_DUPLICATE", "capability", cap.capability_id, path,
                    f"Node {cap.node_id!r} already has capability ({cap.kind}, {cap.operation})",
                    reason="duplicate_capability_slot")
        seen_node_cap.add(slot)
        check_unique(cap.rule_applicability_ids, "capability", cap.capability_id,
                     f"{path}/rule_applicability_ids")
        for ri, raid in enumerate(cap.rule_applicability_ids):
            if raid not in idx.rule_applicability:
                problem("REF_MISSING", "capability", cap.capability_id,
                        f"{path}/rule_applicability_ids/{ri}",
                        f"Missing rule_applicability {raid!r}", reason="ref_missing")
        check_unique(cap.resource_refs, "capability", cap.capability_id, f"{path}/resource_refs")
        for ri, ref in enumerate(cap.resource_refs):
            if (ref.id, ref.version) not in idx.resources:
                problem("REF_MISSING", "capability", cap.capability_id, f"{path}/resource_refs/{ri}",
                        f"Missing resource ({ref.id!r}, v{ref.version})",
                        version=ref.version, reason="ref_missing")
        for ei, ep in enumerate(cap.exit_paths):
            ep_path = f"{path}/exit_paths/{ei}"
            check_unique(ep.edge_ids, "capability", cap.capability_id, f"{ep_path}/edge_ids")
            for k, eid in enumerate(ep.edge_ids):
                if eid not in idx.edges:
                    problem("REF_MISSING", "capability", cap.capability_id, f"{ep_path}/edge_ids/{k}",
                            f"Missing edge {eid!r}", reason="ref_missing")
            check_unique(ep.rule_applicability_ids, "capability", cap.capability_id,
                         f"{ep_path}/rule_applicability_ids")
            for k, raid in enumerate(ep.rule_applicability_ids):
                if raid not in idx.rule_applicability:
                    problem("REF_MISSING", "capability", cap.capability_id,
                            f"{ep_path}/rule_applicability_ids/{k}",
                            f"Missing rule_applicability {raid!r}", reason="ref_missing")

    # 4. Edges
    for i, edge in enumerate(model.edges):
        path = pointer("edges", i)
        for field in ("from_id", "to_id"):
            target = getattr(edge, field)
            if target not in idx.nodes:
                problem("REF_MISSING", "edge", edge.edge_id, f"{path}/{field}",
                        f"Missing node {target!r}", reason="ref_missing")
        check_unique(edge.rule_applicability_ids, "edge", edge.edge_id, f"{path}/rule_applicability_ids")
        for ri, raid in enumerate(edge.rule_applicability_ids):
            if raid not in idx.rule_applicability:
                problem("REF_MISSING", "edge", edge.edge_id, f"{path}/rule_applicability_ids/{ri}",
                        f"Missing rule_applicability {raid!r}", reason="ref_missing")
        check_unique(edge.resource_refs, "edge", edge.edge_id, f"{path}/resource_refs")
        for ri, ref in enumerate(edge.resource_refs):
            if (ref.id, ref.version) not in idx.resources:
                problem("REF_MISSING", "edge", edge.edge_id, f"{path}/resource_refs/{ri}",
                        f"Missing resource ({ref.id!r}, v{ref.version})",
                        version=ref.version, reason="ref_missing")
        for cap_field in ("production_capability_ids", "storage_capability_ids", "transit_capability_ids"):
            cids = getattr(edge, cap_field)
            if edge.route_status != "allowed" and cids:
                problem("FORMAT_INVALID", "edge", edge.edge_id, f"{path}/{cap_field}",
                        f"{cap_field} must be empty unless route_status is 'allowed'",
                        reason="capability_ids_not_universal")
            check_unique(cids, "edge", edge.edge_id, f"{path}/{cap_field}")
            for ci, cid in enumerate(cids):
                if cid not in idx.capabilities:
                    problem("REF_MISSING", "edge", edge.edge_id, f"{path}/{cap_field}/{ci}",
                            f"Missing capability {cid!r}", reason="ref_missing")

    # 5. Mappings
    for i, mapping in enumerate(model.mappings):
        path = pointer("mappings", i)
        if mapping.node_id not in idx.nodes:
            problem("REF_MISSING", "mapping", mapping.mapping_id, f"{path}/node_id",
                    f"Missing node {mapping.node_id!r}", reason="ref_missing")
        if (mapping.mode == "all") == bool(mapping.selected_keys):
            problem("KEY_SHAPE", "mapping", mapping.mapping_id, f"{path}/selected_keys",
                    "Whole-label mapping needs an empty selection; subset mapping needs selected keys",
                    reason="key_shape")
        check_unique(mapping.selected_keys, "mapping", mapping.mapping_id,
                     f"{path}/selected_keys", "KEY_SHAPE")
        if isinstance(model, ReleaseV2):
            check_unique(mapping.resolved_keys, "mapping", mapping.mapping_id,
                         f"{path}/resolved_keys", "KEY_SHAPE")

    # 6. Groups & cycles
    checked_groups: set[str] = set()
    for i, group in enumerate(model.groups):
        if group.parent_group_id is not None and group.parent_group_id not in idx.groups:
            problem("REF_MISSING", "group", group.group_id, pointer("groups", i, "parent_group_id"),
                    f"Missing group {group.parent_group_id!r}", reason="ref_missing")
        current = group.group_id
        trail: set[str] = set()
        while current in idx.groups and current not in checked_groups:
            if current in trail:
                row, _ = idx.groups[current]
                problem("GROUP_CYCLE", "group", current, pointer("groups", row, "parent_group_id"),
                        "Parent group chain contains a cycle", reason="group_cycle")
                break
            trail.add(current)
            current = idx.groups[current][1].parent_group_id
        checked_groups.update(trail)

    # 7. Purpose permissions
    for i, pp in enumerate(model.purpose_permissions):
        path = pointer("purpose_permissions", i)
        if pp.edge_id not in idx.edges:
            problem("REF_MISSING", "purpose_permission", pp.edge_id, f"{path}/edge_id",
                    f"Missing edge {pp.edge_id!r}", purpose=pp.purpose, reason="ref_missing")
        check_unique(pp.capability_ids, "purpose_permission", pp.edge_id, f"{path}/capability_ids",
                     purpose=pp.purpose)
        for ci, cid in enumerate(pp.capability_ids):
            if cid not in idx.capabilities:
                problem("REF_MISSING", "purpose_permission", pp.edge_id, f"{path}/capability_ids/{ci}",
                        f"Missing capability {cid!r}", purpose=pp.purpose, reason="ref_missing")
        check_unique(pp.rule_applicability_ids, "purpose_permission", pp.edge_id,
                     f"{path}/rule_applicability_ids", purpose=pp.purpose)
        for ri, raid in enumerate(pp.rule_applicability_ids):
            if raid not in idx.rule_applicability:
                problem("REF_MISSING", "purpose_permission", pp.edge_id,
                        f"{path}/rule_applicability_ids/{ri}",
                        f"Missing rule_applicability {raid!r}", purpose=pp.purpose, reason="ref_missing")
        check_unique(pp.resource_refs, "purpose_permission", pp.edge_id, f"{path}/resource_refs",
                     purpose=pp.purpose)
        for ri, ref in enumerate(pp.resource_refs):
            if (ref.id, ref.version) not in idx.resources:
                problem("REF_MISSING", "purpose_permission", pp.edge_id, f"{path}/resource_refs/{ri}",
                        f"Missing resource ({ref.id!r}, v{ref.version})",
                        purpose=pp.purpose, version=ref.version, reason="ref_missing")

    # 8. Production sections
    for i, ps in enumerate(model.production_sections):
        path = pointer("production_sections", i)
        if ps.process_section_id not in idx.process_sections:
            problem("REF_MISSING", "production_section", ps.production_section_id,
                    f"{path}/process_section_id",
                    f"Missing process_section {ps.process_section_id!r}", reason="ref_missing")
        check_unique(ps.step_codes, "production_section", ps.production_section_id, f"{path}/step_codes")
        if ps.operation is not None:
            valid_steps = STEP_CODES_BY_OPERATION[ps.operation]
            for si, code in enumerate(ps.step_codes):
                if code not in valid_steps:
                    problem("FORMAT_INVALID", "production_section", ps.production_section_id,
                            f"{path}/step_codes/{si}",
                            f"Step code {code!r} does not match operation {ps.operation!r}",
                            reason="step_code_mismatch")
        elif ps.step_codes:
            problem("FORMAT_INVALID", "production_section", ps.production_section_id, f"{path}/step_codes",
                    "step_codes requires non-null operation", reason="operation_required")

    # 9. Baseline roles
    for i, role in enumerate(model.baseline_roles):
        path = pointer("baseline_roles", i)
        if role.node_id not in idx.nodes:
            problem("REF_MISSING", "baseline_role", role.role_id, f"{path}/node_id",
                    f"Missing node {role.node_id!r}", reason="ref_missing")
        if role.production_section_id is not None and role.production_section_id not in idx.production_sections:
            problem("REF_MISSING", "baseline_role", role.role_id, f"{path}/production_section_id",
                    f"Missing production_section {role.production_section_id!r}", reason="ref_missing")
        if role.edge_id is not None and role.edge_id not in idx.edges:
            problem("REF_MISSING", "baseline_role", role.role_id, f"{path}/edge_id",
                    f"Missing edge {role.edge_id!r}", reason="ref_missing")
        if role.kind == "production_start":
            if role.production_section_id is None:
                problem("FORMAT_INVALID", "baseline_role", role.role_id, f"{path}/production_section_id",
                        "production_start role requires production_section_id", reason="section_required")
            if role.edge_id is not None:
                problem("FORMAT_INVALID", "baseline_role", role.role_id, f"{path}/edge_id",
                        "production_start role must have edge_id=null", reason="edge_forbidden")
        elif role.kind == "spray_production_entry":
            if role.production_section_id is None:
                problem("FORMAT_INVALID", "baseline_role", role.role_id, f"{path}/production_section_id",
                        "spray_production_entry role requires production_section_id", reason="section_required")
            if role.edge_id is None:
                problem("FORMAT_INVALID", "baseline_role", role.role_id, f"{path}/edge_id",
                        "spray_production_entry role requires edge_id", reason="edge_required")
            elif role.edge_id in idx.edges and idx.edges[role.edge_id][1].to_id != role.node_id:
                problem("FORMAT_INVALID", "baseline_role", role.role_id, f"{path}/edge_id",
                        f"spray_production_entry edge {role.edge_id!r} must terminate at node {role.node_id!r}",
                        reason="entry_edge_target_mismatch")
        elif role.kind == "delivery_point":
            if role.production_section_id is not None:
                problem("FORMAT_INVALID", "baseline_role", role.role_id, f"{path}/production_section_id",
                        "delivery_point role must have production_section_id=null", reason="section_forbidden")
            if role.edge_id is not None:
                problem("FORMAT_INVALID", "baseline_role", role.role_id, f"{path}/edge_id",
                        "delivery_point role must have edge_id=null", reason="edge_forbidden")
        check_unique(role.mapping_ids, "baseline_role", role.role_id, f"{path}/mapping_ids")
        for mi, mid in enumerate(role.mapping_ids):
            if mid not in idx.mappings:
                problem("REF_MISSING", "baseline_role", role.role_id, f"{path}/mapping_ids/{mi}",
                        f"Missing mapping {mid!r}", reason="ref_missing")
            elif idx.mappings[mid][1].node_id != role.node_id:
                problem("FORMAT_INVALID", "baseline_role", role.role_id, f"{path}/mapping_ids/{mi}",
                        f"Mapping {mid!r} does not belong to node {role.node_id!r}",
                        reason="mapping_node_mismatch")

    # 10. Production relations
    seen_rel_tuple: set[tuple[str, str, str]] = set()
    for i, rel in enumerate(model.production_relations):
        path = pointer("production_relations", i)
        if rel.production_section_id not in idx.production_sections:
            problem("REF_MISSING", "production_relation", rel.relation_id,
                    f"{path}/production_section_id",
                    f"Missing production_section {rel.production_section_id!r}", reason="ref_missing")
        if rel.edge_id not in idx.edges:
            problem("REF_MISSING", "production_relation", rel.relation_id, f"{path}/edge_id",
                    f"Missing edge {rel.edge_id!r}", reason="ref_missing")
        rt = (rel.production_section_id, rel.edge_id, rel.kind)
        if rt in seen_rel_tuple:
            problem("ID_DUPLICATE", "production_relation", rel.relation_id, path,
                    f"Duplicate production_relation for {rt!r}", reason="duplicate_relation")
        seen_rel_tuple.add(rt)
        check_unique(rel.rule_applicability_ids, "production_relation", rel.relation_id,
                     f"{path}/rule_applicability_ids")
        for ri, raid in enumerate(rel.rule_applicability_ids):
            if raid not in idx.rule_applicability:
                problem("REF_MISSING", "production_relation", rel.relation_id,
                        f"{path}/rule_applicability_ids/{ri}",
                        f"Missing rule_applicability {raid!r}", reason="ref_missing")

    # 11. PVC oven modes (must target PVC section node with dry capability -> FORMAT_INVALID)
    for i, mode in enumerate(model.pvc_oven_modes):
        path = pointer("pvc_oven_modes", i)
        if mode.node_id not in idx.nodes:
            problem("REF_MISSING", "pvc_oven_mode", mode.node_id, f"{path}/node_id",
                    f"Missing node {mode.node_id!r}", reason="ref_missing")
        else:
            node = idx.nodes[mode.node_id][1]
            sec_ok = (
                node.process_section_id is not None
                and node.process_section_id in idx.process_sections
                and idx.process_sections[node.process_section_id][1].kind == "pvc"
            )
            if not sec_ok or mode.node_id not in node_has_dry:
                problem("FORMAT_INVALID", "pvc_oven_mode", mode.node_id, path,
                        "pvc_oven_mode target must belong to a PVC process section and declare a 'dry' capability",
                        reason="pvc_oven_target_invalid")
        check_unique(mode.rule_applicability_ids, "pvc_oven_mode", mode.node_id,
                     f"{path}/rule_applicability_ids")
        for ri, raid in enumerate(mode.rule_applicability_ids):
            if raid not in idx.rule_applicability:
                problem("REF_MISSING", "pvc_oven_mode", mode.node_id,
                        f"{path}/rule_applicability_ids/{ri}",
                        f"Missing rule_applicability {raid!r}", reason="ref_missing")
        for ei, ep in enumerate(mode.exit_paths):
            ep_path = f"{path}/exit_paths/{ei}"
            check_unique(ep.edge_ids, "pvc_oven_mode", mode.node_id, f"{ep_path}/edge_ids")
            for k, eid in enumerate(ep.edge_ids):
                if eid not in idx.edges:
                    problem("REF_MISSING", "pvc_oven_mode", mode.node_id, f"{ep_path}/edge_ids/{k}",
                            f"Missing edge {eid!r}", reason="ref_missing")
            check_unique(ep.rule_applicability_ids, "pvc_oven_mode", mode.node_id,
                         f"{ep_path}/rule_applicability_ids")
            for k, raid in enumerate(ep.rule_applicability_ids):
                if raid not in idx.rule_applicability:
                    problem("REF_MISSING", "pvc_oven_mode", mode.node_id,
                            f"{ep_path}/rule_applicability_ids/{k}",
                            f"Missing rule_applicability {raid!r}", reason="ref_missing")

    # 12. Catalogs
    catalog_codes: dict[tuple[str, int], set[str]] = {}
    for i, cat in enumerate(model.catalogs):
        path = pointer("catalogs", i)
        seen_codes: set[str] = set()
        for ci, item in enumerate(cat.items):
            if item.code in seen_codes:
                problem("ID_DUPLICATE", "catalog", cat.catalog_id, f"{path}/items/{ci}/code",
                        f"Duplicate catalog code {item.code!r}", version=cat.version,
                        reason="duplicate_code")
            seen_codes.add(item.code)
        catalog_codes[(cat.catalog_id, cat.version)] = seen_codes

    # 13. Rules
    for i, rule in enumerate(model.rules):
        path = pointer("rules", i)
        if rule.kind == "set":
            defn = rule.definition
            check_unique(defn.codes, "rule", rule.rule_id, f"{path}/definition/codes", version=rule.version)
            if defn.unlisted_denied and not (defn.declaration == "allow_list" and defn.complete):
                problem("FORMAT_INVALID", "rule", rule.rule_id, f"{path}/definition/unlisted_denied",
                        "Only a complete allow_list may set unlisted_denied=true",
                        version=rule.version, reason="unlisted_denied_invalid")
            if defn.coverage is not None:
                if defn.declaration != "deny_list":
                    problem("FORMAT_INVALID", "rule", rule.rule_id, f"{path}/definition/coverage",
                            "Only deny_list may declare a non-null coverage domain",
                            version=rule.version, reason="coverage_not_deny_list")
                cov = defn.coverage
                check_unique(cov.catalog_refs, "rule", rule.rule_id,
                             f"{path}/definition/coverage/catalog_refs", version=rule.version)
                check_unique(cov.codes, "rule", rule.rule_id,
                             f"{path}/definition/coverage/codes", version=rule.version)
                all_cats_found = True
                by_kind_codes: dict[str, set[str]] = defaultdict(set)
                for ci, cref in enumerate(cov.catalog_refs):
                    cat_entry = idx.catalogs.get((cref.id, cref.version))
                    if cat_entry is None:
                        all_cats_found = False
                        problem("REF_MISSING", "rule", rule.rule_id,
                                f"{path}/definition/coverage/catalog_refs/{ci}",
                                f"Missing catalog ({cref.id!r}, v{cref.version})",
                                version=rule.version, reason="ref_missing")
                    else:
                        cat_obj = cat_entry[1]
                        by_kind_codes[cat_obj.kind].update(catalog_codes[(cat_obj.catalog_id, cat_obj.version)])
                if all_cats_found:
                    if defn.dimension == "body_type_color":
                        if not by_kind_codes.get("body_type") or not by_kind_codes.get("color"):
                            problem("FORMAT_INVALID", "rule", rule.rule_id,
                                    f"{path}/definition/coverage/catalog_refs",
                                    "body_type_color coverage requires both body_type and color catalogs",
                                    version=rule.version, reason="coverage_catalog_kind_missing")
                        elif set(by_kind_codes) - {"body_type", "color"}:
                            problem("FORMAT_INVALID", "rule", rule.rule_id,
                                    f"{path}/definition/coverage/catalog_refs",
                                    "body_type_color coverage only accepts body_type and color catalogs",
                                    version=rule.version, reason="coverage_catalog_kind_mismatch")
                        else:
                            for ci, pair in enumerate(cov.codes):
                                if pair.body_type not in by_kind_codes["body_type"] or pair.color not in by_kind_codes["color"]:
                                    problem("FORMAT_INVALID", "rule", rule.rule_id,
                                            f"{path}/definition/coverage/codes/{ci}",
                                            "Coverage code pair is absent from referenced catalog versions",
                                            version=rule.version, reason="coverage_code_missing_from_catalog")
                    else:
                        if set(by_kind_codes) != {defn.dimension}:
                            problem("FORMAT_INVALID", "rule", rule.rule_id,
                                    f"{path}/definition/coverage/catalog_refs",
                                    f"Coverage catalogs must match dimension {defn.dimension!r}",
                                    version=rule.version, reason="coverage_catalog_kind_mismatch")
                        else:
                            allowed_codes = by_kind_codes[defn.dimension]
                            for ci, code in enumerate(cov.codes):
                                if code not in allowed_codes:
                                    problem("FORMAT_INVALID", "rule", rule.rule_id,
                                            f"{path}/definition/coverage/codes/{ci}",
                                            f"Coverage code {code!r} is absent from referenced catalog versions",
                                            version=rule.version, reason="coverage_code_missing_from_catalog")
        else:
            check_unique(rule.definition.required_inputs, "rule", rule.rule_id,
                         f"{path}/definition/required_inputs", version=rule.version)

    # 14. Rule applicability
    check_target_semantics = isinstance(model, DraftV2) or model.freeze.admission is not None
    for i, ra in enumerate(model.rule_applicability):
        path = pointer("rule_applicability", i)
        target_key = normalize_object_key(ra.target)
        if not idx.contains(target_key):
            problem("REF_MISSING", "rule_applicability", ra.applicability_id, f"{path}/target",
                    f"Missing target {target_key!s}", related_objects=[target_key], reason="ref_missing")
        if ra.process_section_id is not None and ra.process_section_id not in idx.process_sections:
            problem("REF_MISSING", "rule_applicability", ra.applicability_id, f"{path}/process_section_id",
                    f"Missing process_section {ra.process_section_id!r}", reason="ref_missing")
        if ra.production_section_id is not None and ra.production_section_id not in idx.production_sections:
            problem("REF_MISSING", "rule_applicability", ra.applicability_id,
                    f"{path}/production_section_id",
                    f"Missing production_section {ra.production_section_id!r}", reason="ref_missing")
        check_unique(ra.step_codes, "rule_applicability", ra.applicability_id, f"{path}/step_codes")
        if ra.operation is not None:
            valid_steps = STEP_CODES_BY_OPERATION[ra.operation]
            for si, code in enumerate(ra.step_codes):
                if code not in valid_steps:
                    problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                            f"{path}/step_codes/{si}",
                            f"Step code {code!r} does not match operation {ra.operation!r}",
                            reason="step_code_mismatch")
        if ra.status == "applicable" and ra.rule_ref is None:
            problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id, f"{path}/rule_ref",
                    "Applicable rule_applicability requires a non-null rule_ref", reason="rule_ref_required")
        if ra.rule_ref is not None:
            rule_entry = idx.rules.get((ra.rule_ref.id, ra.rule_ref.version))
            if rule_entry is None:
                problem("REF_MISSING", "rule_applicability", ra.applicability_id, f"{path}/rule_ref",
                        f"Missing rule ({ra.rule_ref.id!r}, v{ra.rule_ref.version})",
                        version=ra.rule_ref.version, reason="ref_missing")
            else:
                rule_obj = rule_entry[1]
                expected_key = (
                    rule_obj.definition.dimension
                    if rule_obj.kind == "set"
                    else rule_obj.definition.condition_key
                )
                if ra.condition_key != expected_key:
                    problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                            f"{path}/condition_key",
                            f"condition_key {ra.condition_key!r} does not match rule key {expected_key!r}",
                            related_objects=[VersionedObjectKey(type="rule", id=rule_obj.rule_id, version=rule_obj.version)],
                            reason="condition_key_mismatch")

        # Match optional context fields against target & production section
        if ra.production_section_id is not None and ra.production_section_id in idx.production_sections:
            ps_obj = idx.production_sections[ra.production_section_id][1]
            if ra.process_section_id is not None and ps_obj.process_section_id != ra.process_section_id:
                problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                        f"{path}/process_section_id",
                        "process_section_id conflicts with production_section", reason="section_mismatch")
            if ra.operation is not None and ps_obj.operation is not None and ps_obj.operation != ra.operation:
                problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id, f"{path}/operation",
                        "operation conflicts with production_section", reason="operation_mismatch")
            if ra.step_codes and ps_obj.step_codes and not (set(ra.step_codes) <= set(ps_obj.step_codes)):
                problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id, f"{path}/step_codes",
                        "step_codes conflict with production_section.step_codes", reason="step_code_mismatch")
        if idx.contains(target_key):
            _, target_obj, _ = idx.by_key[target_key]
            if check_target_semantics:
                if (
                    ra.production_section_id is not None
                    and ra.production_section_id not in target_production_sections(idx, target_key)
                ):
                    problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                            f"{path}/production_section_id",
                            "The target has no production relation in the stated section",
                            related_objects=[target_key], reason="target_section_mismatch")
                if ra.process_section_id is not None and target_key.type == "purpose_permission":
                    edge = idx.edges.get(target_key.id)
                    node = idx.nodes.get(edge[1].to_id) if edge else None
                    if node is not None and node[1].process_section_id != ra.process_section_id:
                        problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                                f"{path}/process_section_id",
                                "process_section_id conflicts with the edge purpose's destination",
                                related_objects=[target_key], reason="target_section_mismatch")
                if ra.operation is not None or ra.step_codes:
                    operations = target_operations(idx, target_key)
                    if not any((ra.operation is None or ra.operation == operation) and set(ra.step_codes) <= steps
                               for operation, steps in operations):
                        problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                                f"{path}/{'operation' if ra.operation else 'step_codes'}",
                                "The target does not implement the stated operation or steps",
                                related_objects=[target_key], reason="target_operation_mismatch")
            if target_key.type == "capability":
                if ra.operation is not None and target_obj.operation != ra.operation:
                    problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                            f"{path}/operation", "operation conflicts with target capability",
                            related_objects=[target_key], reason="target_operation_mismatch")
                if ra.step_codes and target_obj.step_codes and not (set(ra.step_codes) <= set(target_obj.step_codes)):
                    problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                            f"{path}/step_codes", "step_codes conflict with target capability.step_codes",
                            related_objects=[target_key], reason="target_step_code_mismatch")
                if target_obj.node_id in idx.nodes:
                    t_node = idx.nodes[target_obj.node_id][1]
                    if (ra.process_section_id is not None and t_node.process_section_id is not None
                            and t_node.process_section_id != ra.process_section_id):
                        problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                                f"{path}/process_section_id",
                                "process_section_id conflicts with target capability's node",
                                related_objects=[target_key], reason="target_section_mismatch")
            elif target_key.type == "pvc_oven_mode":
                if ra.operation is not None and ra.operation != "dry":
                    problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                            f"{path}/operation", "pvc_oven_mode operation must be 'dry' or null",
                            related_objects=[target_key], reason="target_operation_mismatch")
                if target_obj.node_id in idx.nodes:
                    t_node = idx.nodes[target_obj.node_id][1]
                    if (ra.process_section_id is not None and t_node.process_section_id is not None
                            and t_node.process_section_id != ra.process_section_id):
                        problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                                f"{path}/process_section_id",
                                "process_section_id conflicts with pvc_oven_mode node",
                                related_objects=[target_key], reason="target_section_mismatch")
            elif target_key.type == "production_relation":
                if (ra.production_section_id is not None
                        and target_obj.production_section_id != ra.production_section_id):
                    problem("FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                            f"{path}/production_section_id",
                            "production_section_id conflicts with target production_relation",
                            related_objects=[target_key], reason="target_section_mismatch")

    # 15. Resources
    for i, res in enumerate(model.resources):
        path = pointer("resources", i)
        norm_targets = [normalize_object_key(t) for t in res.targets]
        check_unique(norm_targets, "resource", res.resource_id, f"{path}/targets", version=res.version)
        for ti, tkey in enumerate(norm_targets):
            if not idx.contains(tkey):
                problem("REF_MISSING", "resource", res.resource_id, f"{path}/targets/{ti}",
                        f"Missing target {tkey!s}", version=res.version,
                        related_objects=[tkey], reason="ref_missing")
        if res.metering is not None:
            m = res.metering
            if m.node_id not in idx.nodes:
                problem("REF_MISSING", "resource", res.resource_id, f"{path}/metering/node_id",
                        f"Missing metering node {m.node_id!r}", version=res.version, reason="ref_missing")
            check_unique(m.edge_ids, "resource", res.resource_id, f"{path}/metering/edge_ids",
                         version=res.version)
            if m.kind == "node" and m.edge_ids:
                problem("FORMAT_INVALID", "resource", res.resource_id, f"{path}/metering/edge_ids",
                        "Node metering requires empty edge_ids", version=res.version,
                        reason="metering_edges_forbidden")
            elif m.kind in ("in_edges", "out_edges"):
                if not m.edge_ids:
                    problem("FORMAT_INVALID", "resource", res.resource_id, f"{path}/metering/edge_ids",
                            f"{m.kind} metering requires non-empty edge_ids", version=res.version,
                            reason="metering_edges_required")
                for ei, eid in enumerate(m.edge_ids):
                    if eid not in idx.edges:
                        problem("REF_MISSING", "resource", res.resource_id,
                                f"{path}/metering/edge_ids/{ei}",
                                f"Missing metering edge {eid!r}", version=res.version, reason="ref_missing")
                    else:
                        edge_obj = idx.edges[eid][1]
                        ok = (edge_obj.to_id == m.node_id) if m.kind == "in_edges" else (edge_obj.from_id == m.node_id)
                        if not ok:
                            problem("FORMAT_INVALID", "resource", res.resource_id,
                                    f"{path}/metering/edge_ids/{ei}",
                                    f"Metering edge {eid!r} direction does not match {m.kind} on {m.node_id!r}",
                                    version=res.version, reason="metering_edge_direction_mismatch")
        check_unique(res.rule_applicability_ids, "resource", res.resource_id,
                     f"{path}/rule_applicability_ids", version=res.version)
        for ri, raid in enumerate(res.rule_applicability_ids):
            if raid not in idx.rule_applicability:
                problem("REF_MISSING", "resource", res.resource_id,
                        f"{path}/rule_applicability_ids/{ri}",
                        f"Missing rule_applicability {raid!r}", version=res.version, reason="ref_missing")
        check_unique(res.position_mapping_ids, "resource", res.resource_id,
                     f"{path}/position_mapping_ids", version=res.version)
        for mi, mid in enumerate(res.position_mapping_ids):
            if mid not in idx.mappings:
                problem("REF_MISSING", "resource", res.resource_id,
                        f"{path}/position_mapping_ids/{mi}",
                        f"Missing mapping {mid!r}", version=res.version, reason="ref_missing")

    # 16. Bidirectional reference consistency (Spec V0.2 §3.1)
    # 16a. rule_applicability.target <-> reverse rule_applicability_ids (+ exit_paths union)
    ra_by_target: dict[ObjectKey, set[str]] = defaultdict(set)
    for ra in model.rule_applicability:
        ra_by_target[normalize_object_key(ra.target)].add(ra.applicability_id)

    reverse_ra_holders: list[tuple[ObjectKey, str, set[str]]] = []
    for i, cap in enumerate(model.capabilities):
        k = PlainObjectKey(type="capability", id=cap.capability_id)
        rev = set(cap.rule_applicability_ids)
        for ep in cap.exit_paths:
            rev.update(ep.rule_applicability_ids)
        reverse_ra_holders.append((k, pointer("capabilities", i, "rule_applicability_ids"), rev))
    for i, mode in enumerate(model.pvc_oven_modes):
        k = PlainObjectKey(type="pvc_oven_mode", id=mode.node_id)
        rev = set(mode.rule_applicability_ids)
        for ep in mode.exit_paths:
            rev.update(ep.rule_applicability_ids)
        reverse_ra_holders.append((k, pointer("pvc_oven_modes", i, "rule_applicability_ids"), rev))
    for i, edge in enumerate(model.edges):
        k = PlainObjectKey(type="edge", id=edge.edge_id)
        reverse_ra_holders.append((k, pointer("edges", i, "rule_applicability_ids"), set(edge.rule_applicability_ids)))
    for i, pp in enumerate(model.purpose_permissions):
        k = PurposePermissionKey(type="purpose_permission", id=pp.edge_id, purpose=pp.purpose)
        reverse_ra_holders.append((k, pointer("purpose_permissions", i, "rule_applicability_ids"), set(pp.rule_applicability_ids)))
    for i, rel in enumerate(model.production_relations):
        k = PlainObjectKey(type="production_relation", id=rel.relation_id)
        reverse_ra_holders.append((k, pointer("production_relations", i, "rule_applicability_ids"), set(rel.rule_applicability_ids)))
    for i, res in enumerate(model.resources):
        k = VersionedObjectKey(type="resource", id=res.resource_id, version=res.version)
        reverse_ra_holders.append((k, pointer("resources", i, "rule_applicability_ids"), set(res.rule_applicability_ids)))

    for holder_key, rev_path, rev_ids in reverse_ra_holders:
        auth_ids = ra_by_target.get(holder_key, set())
        # Present in reverse array, exists in rule_applicability, but points to another target:
        for raid in sorted(rev_ids - auth_ids):
            if raid in idx.rule_applicability:
                ra_idx, _ = idx.rule_applicability[raid]
                ra_key = PlainObjectKey(type="rule_applicability", id=raid)
                problem("FORMAT_INVALID", holder_key.type, holder_key.id, rev_path,
                        f"Reverse reference to rule_applicability {raid!r} disagrees with its target",
                        purpose=getattr(holder_key, "purpose", None),
                        version=getattr(holder_key, "version", None),
                        related_objects=[ra_key], reason="reverse_ref_mismatch")
                problem("FORMAT_INVALID", "rule_applicability", raid,
                        pointer("rule_applicability", ra_idx, "target"),
                        f"rule_applicability {raid!r} target disagrees with reverse reference on {holder_key!s}",
                        related_objects=[holder_key], reason="reverse_ref_mismatch")
        # Present in rule_applicability.target, missing from holder's reverse array:
        for raid in sorted(auth_ids - rev_ids):
            ra_idx, _ = idx.rule_applicability[raid]
            ra_key = PlainObjectKey(type="rule_applicability", id=raid)
            problem("FORMAT_INVALID", holder_key.type, holder_key.id, rev_path,
                    f"Missing reverse reference to rule_applicability {raid!r}",
                    purpose=getattr(holder_key, "purpose", None),
                    version=getattr(holder_key, "version", None),
                    related_objects=[ra_key], reason="reverse_ref_missing")
            problem("FORMAT_INVALID", "rule_applicability", raid,
                    pointer("rule_applicability", ra_idx, "target"),
                    f"rule_applicability {raid!r} is missing from reverse list on {holder_key!s}",
                    related_objects=[holder_key], reason="reverse_ref_missing")

    # 16b. resource.targets <-> reverse resource_refs (edge, capability, purpose_permission)
    res_by_target: dict[ObjectKey, set[VersionRef]] = defaultdict(set)
    for res in model.resources:
        vref = VersionRef(id=res.resource_id, version=res.version)
        for t in res.targets:
            res_by_target[normalize_object_key(t)].add(vref)

    reverse_res_holders: list[tuple[ObjectKey, str, set[VersionRef]]] = []
    for i, edge in enumerate(model.edges):
        reverse_res_holders.append((
            PlainObjectKey(type="edge", id=edge.edge_id),
            pointer("edges", i, "resource_refs"),
            set(edge.resource_refs),
        ))
    for i, cap in enumerate(model.capabilities):
        reverse_res_holders.append((
            PlainObjectKey(type="capability", id=cap.capability_id),
            pointer("capabilities", i, "resource_refs"),
            set(cap.resource_refs),
        ))
    for i, pp in enumerate(model.purpose_permissions):
        reverse_res_holders.append((
            PurposePermissionKey(type="purpose_permission", id=pp.edge_id, purpose=pp.purpose),
            pointer("purpose_permissions", i, "resource_refs"),
            set(pp.resource_refs),
        ))

    for holder_key, rev_path, rev_refs in reverse_res_holders:
        auth_refs = res_by_target.get(holder_key, set())
        for ref in sorted(rev_refs - auth_refs, key=lambda r: (r.id, r.version)):
            if (ref.id, ref.version) in idx.resources:
                r_idx, _ = idx.resources[(ref.id, ref.version)]
                res_key = VersionedObjectKey(type="resource", id=ref.id, version=ref.version)
                problem("FORMAT_INVALID", holder_key.type, holder_key.id, rev_path,
                        f"Reverse resource_ref ({ref.id!r}, v{ref.version}) disagrees with resource.targets",
                        purpose=getattr(holder_key, "purpose", None),
                        version=getattr(holder_key, "version", None),
                        related_objects=[res_key], reason="reverse_ref_mismatch")
                problem("FORMAT_INVALID", "resource", ref.id, pointer("resources", r_idx, "targets"),
                        f"Resource ({ref.id!r}, v{ref.version}) targets disagrees with reverse reference on {holder_key!s}",
                        version=ref.version, related_objects=[holder_key], reason="reverse_ref_mismatch")
        for ref in sorted(auth_refs - rev_refs, key=lambda r: (r.id, r.version)):
            r_idx, _ = idx.resources[(ref.id, ref.version)]
            res_key = VersionedObjectKey(type="resource", id=ref.id, version=ref.version)
            problem("FORMAT_INVALID", holder_key.type, holder_key.id, rev_path,
                    f"Missing reverse resource_ref ({ref.id!r}, v{ref.version})",
                    purpose=getattr(holder_key, "purpose", None),
                    version=getattr(holder_key, "version", None),
                    related_objects=[res_key], reason="reverse_ref_missing")
            problem("FORMAT_INVALID", "resource", ref.id, pointer("resources", r_idx, "targets"),
                    f"Resource ({ref.id!r}, v{ref.version}) is missing from resource_refs on {holder_key!s}",
                    version=ref.version, related_objects=[holder_key], reason="reverse_ref_missing")

    # 17. Layout references
    for nid in model.layout.nodes:
        if nid not in idx.nodes:
            problem("REF_MISSING", "node", nid, pointer("layout", "nodes", nid),
                    f"Missing node {nid!r}", reason="ref_missing")
    for gid in model.layout.groups:
        if gid not in idx.groups:
            problem("REF_MISSING", "group", gid, pointer("layout", "groups", gid),
                    f"Missing group {gid!r}", reason="ref_missing")

    # 18. Scope references (all 13 lists)
    scope = model.scope
    for field_name, lookup, target_kind in (
        ("node_ids", idx.nodes, "node"),
        ("edge_ids", idx.edges, "edge"),
        ("mapping_ids", idx.mappings, "mapping"),
        ("capability_ids", idx.capabilities, "capability"),
        ("production_section_ids", idx.production_sections, "production_section"),
        ("baseline_role_ids", idx.baseline_roles, "baseline_role"),
        ("production_relation_ids", idx.production_relations, "production_relation"),
        ("pvc_oven_node_ids", idx.pvc_oven_modes, "pvc_oven_mode"),
        ("rule_applicability_ids", idx.rule_applicability, "rule_applicability"),
    ):
        vals = getattr(scope, field_name)
        check_unique(vals, "scope", None, f"/scope/{field_name}")
        for i, val in enumerate(vals):
            if val not in lookup:
                problem("REF_MISSING", "scope", None, pointer("scope", field_name, i),
                        f"Missing {target_kind} {val!r}", reason="ref_missing")

    check_unique(scope.purpose_keys, "scope", None, "/scope/purpose_keys")
    for i, pk in enumerate(scope.purpose_keys):
        if (pk.edge_id, pk.purpose) not in idx.purpose_permissions:
            problem("REF_MISSING", "scope", None, pointer("scope", "purpose_keys", i),
                    f"Missing purpose_permission ({pk.edge_id!r}, {pk.purpose!r})",
                    purpose=pk.purpose, reason="ref_missing")

    for field_name, lookup, target_kind in (
        ("rule_refs", idx.rules, "rule"),
        ("catalog_refs", idx.catalogs, "catalog"),
        ("resource_refs", idx.resources, "resource"),
    ):
        refs = getattr(scope, field_name)
        check_unique(refs, "scope", None, f"/scope/{field_name}")
        for i, ref in enumerate(refs):
            if (ref.id, ref.version) not in lookup:
                problem("REF_MISSING", "scope", None, pointer("scope", field_name, i),
                        f"Missing {target_kind} ({ref.id!r}, v{ref.version})",
                        version=ref.version, reason="ref_missing")

    # 19. Baseline references
    baseline = model.baseline
    for field_name, lookup, target_kind in (
        ("pre_start_ids", idx.nodes, "node"),
        ("spray_ids", idx.nodes, "node"),
        ("stopped_spray_ids", idx.nodes, "node"),
        ("conditional_edge_ids", idx.edges, "edge"),
    ):
        vals = getattr(baseline, field_name)
        check_unique(vals, "baseline", None, f"/baseline/{field_name}")
        for i, val in enumerate(vals):
            if val not in lookup:
                problem("REF_MISSING", "baseline", None, pointer("baseline", field_name, i),
                        f"Missing {target_kind} {val!r}", reason="ref_missing")

    check_unique(baseline.conditional_purposes, "baseline", None, "/baseline/conditional_purposes")
    for i, pk in enumerate(baseline.conditional_purposes):
        if pk.edge_id not in idx.edges:
            problem("REF_MISSING", "baseline", None, pointer("baseline", "conditional_purposes", i),
                    f"Missing edge {pk.edge_id!r}", purpose=pk.purpose, reason="ref_missing")

    # 20. Device keys uniqueness
    check_unique((row.key for row in model.excluded_keys), "device", None, "/excluded_keys", "KEY_SHAPE")
    check_unique(((row.process_area, row.key) for row in model.device_index),
                 "device", None, "/device_index", "KEY_SHAPE")

    # 21. Release freeze view order
    if isinstance(model, ReleaseV2):
        views = tuple(pv.view for pv in model.freeze.permits)
        if views != PERMIT_VIEW_ORDER:
            problem("FORMAT_INVALID", "release", None, "/freeze/permits",
                    f"Freeze permits must appear in exact order {PERMIT_VIEW_ORDER!r}",
                    reason="permit_view_order_invalid")

    return sorted_issues_v2(issues)


def versioned_edit_issues_v2(original: DraftV2, working: DraftV2) -> list[IssueV2]:
    """Verify the business version transitions of a 2.0 draft save."""
    from .review_v2 import _business_v2

    issues = []
    review_fields = {"review_status", "evidence", "owner", "effective_from", "context"}

    for collection, identity, key_type in (("rules", "rule_id", "rule"), ("resources", "resource_id", "resource")):
        previous = {(getattr(obj, identity), obj.version): obj for obj in getattr(original, collection)}
        proposed = {(getattr(obj, identity), obj.version) for obj in getattr(working, collection)}
        known_versions = defaultdict(set)
        for obj_id, version in previous:
            known_versions[obj_id].add(version)
        proposed_versions = defaultdict(set)
        for obj_id, version in proposed:
            proposed_versions[obj_id].add(version)
        for index, obj in enumerate(getattr(working, collection)):
            obj_id = getattr(obj, identity)
            key = (obj_id, obj.version)
            old = previous.get(key)
            versions = known_versions[obj_id]
            if old is not None:
                object_key = VersionedObjectKey(type=key_type, id=obj_id, version=obj.version)
                old_fields = _business_v2(object_key, old)
                new_fields = _business_v2(object_key, obj)
                if all(old_fields[field] == new_fields[field] for field in old_fields.keys() - review_fields):
                    continue
                why = "An existing business version is immutable"
            elif not versions and (key_type != "resource" or len(proposed_versions[obj_id]) == 1):
                continue
            elif key_type == "resource":
                if versions and obj.version == max(versions) + 1 and len(proposed_versions[obj_id]) == 1:
                    continue
                why = "Replace the prior resource version and all of its references in the same edit"
            elif obj.version > max(versions) and all(
                (obj_id, version) in proposed for version in range(max(versions) + 1, obj.version)
            ):
                continue
            else:
                why = "Rule versions must advance consecutively"
            issues.append(issue_v2(
                "FORMAT_INVALID", key_type, obj_id, pointer(collection, index), why,
                "Submit a complete versioned edit", version=obj.version, reason="invalid_version_change",
            ))
    old_applicability = {ra.applicability_id: ra for ra in original.rule_applicability}
    idx = build_index_v2(working)
    local_targets = defaultdict(set)
    for ra in working.rule_applicability:
        if ra.rule_ref is not None:
            referenced = idx.rules.get((ra.rule_ref.id, ra.rule_ref.version))
            if referenced is not None and referenced[1].source_kind == "local":
                local_targets[ra.rule_ref.id].add(normalize_object_key(ra.target))
    for index, ra in enumerate(working.rule_applicability):
        previous = old_applicability.get(ra.applicability_id)
        if previous and previous.model_dump(exclude=review_fields) == ra.model_dump(exclude=review_fields):
            continue
        if ra.rule_ref is not None:
            ref = (ra.rule_ref.id, ra.rule_ref.version)
            rule = idx.rules.get(ref)
            if rule is not None and rule[1].source_kind == "local" and len(local_targets[ref[0]]) > 1:
                issues.append(issue_v2(
                    "FORMAT_INVALID", "rule_applicability", ra.applicability_id,
                    pointer("rule_applicability", index, "rule_ref"),
                    "A local rule ID can only attach to one target",
                    "Use a shared rule for multiple targets", reason="local_rule_multiple_targets",
                ))
    return sorted_issues_v2(issues)


def target_production_sections(idx: IndexV2, key: ObjectKey) -> set[str]:
    entry = idx.by_key.get(key)
    if entry is None:
        return set()
    obj = entry[1]
    if key.type == "production_relation":
        return {obj.production_section_id} if obj.kind != "return_or_transfer" else set()
    if key.type == "resource":
        return set().union(*(target_production_sections(idx, normalize_object_key(target)) for target in obj.targets))
    if key.type == "purpose_permission" and key.purpose != "production":
        return set()
    round_relations = [rel for _, rel in idx.production_relations.values() if rel.kind != "return_or_transfer"]
    if key.type in ("edge", "purpose_permission"):
        return {rel.production_section_id for rel in round_relations if rel.edge_id == key.id}
    if key.type not in ("capability", "pvc_oven_mode", "baseline_role"):
        return set()
    node_id = obj.node_id
    edge_ids = {identity for identity, (_, edge) in idx.edges.items() if node_id in (edge.from_id, edge.to_id)}
    if key.type == "baseline_role" and obj.edge_id is not None:
        edge_ids.intersection_update({obj.edge_id})
    sections = {rel.production_section_id for rel in round_relations if rel.edge_id in edge_ids}
    return sections & {obj.production_section_id} if key.type == "baseline_role" else sections


def target_operations(idx: IndexV2, key: ObjectKey):
    entry = idx.by_key.get(key)
    if entry is None:
        return []
    obj = entry[1]
    if key.type == "capability" and obj.kind == "operation" and obj.operation:
        return [(obj.operation, set(obj.step_codes))]
    if key.type == "pvc_oven_mode":
        return [("dry", set(STEP_CODES_BY_OPERATION["dry"]))]
    if key.type == "production_relation":
        section = idx.production_sections.get(obj.production_section_id)
        return [(section[1].operation, set(section[1].step_codes))] if section and section[1].operation else []
    if key.type == "resource":
        return [op for target in obj.targets for op in target_operations(idx, normalize_object_key(target))]
    if key.type == "edge":
        capabilities = obj.production_capability_ids
    elif key.type == "purpose_permission" and key.purpose == "production":
        capabilities = obj.capability_ids
    else:
        return []
    return [op for identity in capabilities
            for op in target_operations(idx, PlainObjectKey(type="capability", id=identity))]
