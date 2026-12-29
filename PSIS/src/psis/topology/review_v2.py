"""Trusted 2.0 diff, multi-hop demotion, scope contraction and batch confirmation."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

from .boundary_v2 import (
    capture_boundary_from_model,
    evaluate_boundary_v2,
    parallel_channel_evidence_issues,
)
from .devices import DeviceSnapshot
from .mappings import resolve_mappings
from .model import DeviceKey, TopologyError, error, key_order, pointer
from .model_v2 import (
    DraftV2,
    IssueV2,
    ObjectKey,
    PURPOSES,
    PlainObjectKey,
    PurposeKey,
    PurposePermissionKey,
    ReviewResult,
    VersionRef,
    VersionedObjectKey,
    apply_keys_to_scope_v2,
    clear_scope_v2,
    issue_v2,
    normalize_object_key,
    object_key_order,
    parse_object_keys,
    scope_all_keys,
    sorted_issues_v2,
)
from .review import DeviceChange, ObjectChange, _device_diff
from .structure_v2 import IndexV2, build_index_v2
from .validation_v2 import (
    _ROUND_REL_KINDS,
    _effective_ra_condition_keys,
    _empty_permits,
    _is_pvc_oven_node,
    _node_dry_cap_ids,
    _node_section_kind,
    capability_matches_production_section,
    direct_scope_dependencies_v2,
    object_effective_issues_v2,
    storage_capability_fit_missing,
    validate_model_v2,
)


@dataclass(frozen=True)
class DeviceComparisonV2:
    previous_sha256: str
    current_sha256: str
    device_changes: tuple[DeviceChange, ...]
    index_order_changed: bool
    affected_ids: dict[str, tuple[str, ...]]
    affected_exclusions: tuple[DeviceKey, ...]
    working_copy: DraftV2
    object_changes: tuple[ObjectChange, ...] = ()
    issues: tuple[IssueV2, ...] = field(default_factory=tuple)
    scope_changed: bool = False
    review_result: ReviewResult | None = None
    has_draft_changes: bool = False
    affected_keys: tuple[ObjectKey, ...] = ()


def _norm_exit_paths(exit_paths: list[Any]) -> list[dict]:
    out = []
    for ep in exit_paths:
        d = ep.model_dump(mode="python")
        d["rule_applicability_ids"] = sorted(d["rule_applicability_ids"])
        out.append(d)
    return out


def _business_v2(key: ObjectKey, obj: Any) -> dict[str, Any]:
    """Extract normalized business & review fields (ignoring cosmetic/ordering-only fields)."""
    base = {
        "evidence": [ev.model_dump(mode="python") for ev in obj.evidence],
        "owner": obj.owner,
        "effective_from": obj.effective_from,
        "context": obj.context,
    }
    t = key.type
    if t == "node":
        base.update(
            kind=obj.kind,
            line=obj.line,
            binding_status=obj.binding_status,
            process_section_id=obj.process_section_id,
        )
        if obj.binding_status == "not_required":
            base["note"] = obj.note
    elif t == "edge":
        base.update(
            from_id=obj.from_id,
            to_id=obj.to_id,
            kind=obj.kind,
            route_status=obj.route_status,
            rule_applicability_ids=sorted(obj.rule_applicability_ids),
            resource_refs=sorted((r.id, r.version) for r in obj.resource_refs),
            production_capability_ids=sorted(obj.production_capability_ids),
            storage_capability_ids=sorted(obj.storage_capability_ids),
            transit_capability_ids=sorted(obj.transit_capability_ids),
            channel_identity=obj.channel_identity.model_dump(mode="python")
            if obj.channel_identity is not None
            else None,
        )
    elif t == "mapping":
        base.update(
            node_id=obj.node_id,
            process_area=obj.process_area,
            mode=obj.mode,
            selected_keys=sorted((k.plc, k.tag) for k in obj.selected_keys),
        )
    elif t == "capability":
        base.update(
            node_id=obj.node_id,
            kind=obj.kind,
            operation=obj.operation,
            step_codes=sorted(obj.step_codes),
            rule_applicability_ids=sorted(obj.rule_applicability_ids),
            resource_refs=sorted((r.id, r.version) for r in obj.resource_refs),
            exit_paths=_norm_exit_paths(obj.exit_paths),
        )
    elif t == "purpose_permission":
        base.update(
            edge_id=obj.edge_id,
            purpose=obj.purpose,
            route_status=obj.route_status,
            capability_ids=sorted(obj.capability_ids),
            rule_applicability_ids=sorted(obj.rule_applicability_ids),
            resource_refs=sorted((r.id, r.version) for r in obj.resource_refs),
        )
    elif t == "production_section":
        base.update(
            process_section_id=obj.process_section_id,
            operation=obj.operation,
            step_codes=sorted(obj.step_codes),
            line_policy=obj.line_policy,
        )
    elif t == "baseline_role":
        base.update(
            kind=obj.kind,
            production_section_id=obj.production_section_id,
            node_id=obj.node_id,
            edge_id=obj.edge_id,
            mapping_ids=sorted(obj.mapping_ids),
        )
    elif t == "production_relation":
        base.update(
            production_section_id=obj.production_section_id,
            edge_id=obj.edge_id,
            kind=obj.kind,
            rule_applicability_ids=sorted(obj.rule_applicability_ids),
        )
    elif t == "pvc_oven_mode":
        base.update(
            node_id=obj.node_id,
            configuration=obj.configuration,
            rule_applicability_ids=sorted(obj.rule_applicability_ids),
            exit_paths=_norm_exit_paths(obj.exit_paths),
        )
    elif t == "rule":
        defn = obj.definition.model_dump(mode="python")
        if obj.kind == "set":
            if obj.definition.dimension == "body_type_color":
                defn["codes"] = sorted((c["body_type"], c["color"]) for c in defn["codes"])
                if defn["coverage"] is not None:
                    defn["coverage"]["catalog_refs"] = sorted(
                        (r["id"], r["version"]) for r in defn["coverage"]["catalog_refs"]
                    )
                    defn["coverage"]["codes"] = sorted(
                        (c["body_type"], c["color"]) for c in defn["coverage"]["codes"]
                    )
            else:
                defn["codes"] = sorted(defn["codes"])
                if defn["coverage"] is not None:
                    defn["coverage"]["catalog_refs"] = sorted(
                        (r["id"], r["version"]) for r in defn["coverage"]["catalog_refs"]
                    )
                    defn["coverage"]["codes"] = sorted(defn["coverage"]["codes"])
        else:
            defn["required_inputs"] = sorted(defn["required_inputs"])
        base.update(
            source_kind=obj.source_kind,
            source=obj.source.model_dump(mode="python") if obj.source is not None else None,
            kind=obj.kind,
            definition=defn,
        )
    elif t == "rule_applicability":
        base.update(
            target=normalize_object_key(obj.target).model_dump(mode="python"),
            process_section_id=obj.process_section_id,
            production_section_id=obj.production_section_id,
            operation=obj.operation,
            step_codes=sorted(obj.step_codes),
            condition_key=obj.condition_key,
            status=obj.status,
            rule_ref=(obj.rule_ref.id, obj.rule_ref.version) if obj.rule_ref is not None else None,
        )
    elif t == "catalog":
        # Spec §4.2 & B1-11: display label change ONLY does NOT trigger demotion!
        base.update(
            kind=obj.kind,
            source=obj.source.model_dump(mode="python") if obj.source is not None else None,
            items=sorted((item.code, item.source_kind, item.source_missing) for item in obj.items),
        )
    elif t == "resource":
        metering = None
        if obj.metering is not None:
            metering = {
                "kind": obj.metering.kind,
                "node_id": obj.metering.node_id,
                "edge_ids": sorted(obj.metering.edge_ids),
            }
        base.update(
            kind=obj.kind,
            targets=sorted(
                (object_key_order(normalize_object_key(tk)) for tk in obj.targets)
            ),
            metering=metering,
            rule_applicability_ids=sorted(obj.rule_applicability_ids),
            position_mapping_ids=sorted(obj.position_mapping_ids),
        )
    return base


def _build_dependents_graph(model: DraftV2, idx: IndexV2) -> dict[ObjectKey, set[ObjectKey]]:
    """Build directed dependency -> dependent propagation graph on `model`."""
    adj: dict[ObjectKey, set[ObjectKey]] = defaultdict(set)

    def link(dep: ObjectKey, dependent: ObjectKey) -> None:
        adj[normalize_object_key(dep)].add(normalize_object_key(dependent))

    # Mappings -> nodes
    for m in model.mappings:
        mk = PlainObjectKey(type="mapping", id=m.mapping_id)
        link(mk, PlainObjectKey(type="node", id=m.node_id))

    # Nodes -> edges, capabilities, roles, pvc_oven_modes
    for e in model.edges:
        ek = PlainObjectKey(type="edge", id=e.edge_id)
        link(PlainObjectKey(type="node", id=e.from_id), ek)
        link(PlainObjectKey(type="node", id=e.to_id), ek)
        for cid in (*e.production_capability_ids, *e.storage_capability_ids, *e.transit_capability_ids):
            link(PlainObjectKey(type="capability", id=cid), ek)

    for cap in model.capabilities:
        ck = PlainObjectKey(type="capability", id=cap.capability_id)
        link(PlainObjectKey(type="node", id=cap.node_id), ck)
        if cap.kind == "operation" and cap.operation == "dry" and cap.node_id in idx.pvc_oven_modes:
            link(ck, PlainObjectKey(type="pvc_oven_mode", id=cap.node_id))

    for pp in model.purpose_permissions:
        ppk = PurposePermissionKey(type="purpose_permission", id=pp.edge_id, purpose=pp.purpose)
        link(PlainObjectKey(type="edge", id=pp.edge_id), ppk)
        for cid in pp.capability_ids:
            link(PlainObjectKey(type="capability", id=cid), ppk)

    # Index round production relations by (section_id, from_node_id)
    round_rels_by_sec_from: dict[tuple[str, str], list[Any]] = defaultdict(list)
    for rel in model.production_relations:
        rk = PlainObjectKey(type="production_relation", id=rel.relation_id)
        link(PlainObjectKey(type="production_section", id=rel.production_section_id), rk)
        link(PlainObjectKey(type="edge", id=rel.edge_id), rk)
        if rel.kind in _ROUND_REL_KINDS and rel.edge_id in idx.edges:
            e = idx.edges[rel.edge_id][1]
            round_rels_by_sec_from[(rel.production_section_id, e.from_id)].append(rel)
            if e.route_status == "allowed":
                link(rk, PlainObjectKey(type="edge", id=rel.edge_id))
            if (rel.edge_id, "production") in idx.purpose_permissions:
                link(rk, PurposePermissionKey(type="purpose_permission", id=rel.edge_id, purpose="production"))

    # Transitive downstream production_relation -> next production_relation in same section,
    # AND upstream production purpose_permission / universal edge -> downstream production_relations (R06)!
    for rel in model.production_relations:
        if rel.kind not in _ROUND_REL_KINDS or rel.edge_id not in idx.edges:
            continue
        rk = PlainObjectKey(type="production_relation", id=rel.relation_id)
        e = idx.edges[rel.edge_id][1]
        to_node = e.to_id
        up_ppk = (
            PurposePermissionKey(type="purpose_permission", id=rel.edge_id, purpose="production")
            if (rel.edge_id, "production") in idx.purpose_permissions
            else None
        )
        for nxt_rel in round_rels_by_sec_from.get((rel.production_section_id, to_node), ()):
            if nxt_rel.relation_id != rel.relation_id:
                nxt_rk = PlainObjectKey(type="production_relation", id=nxt_rel.relation_id)
                link(rk, nxt_rk)
                if up_ppk is not None:
                    link(up_ppk, nxt_rk)

    # Baseline roles -> downstream production chain / spray entry edges
    for role in model.baseline_roles:
        rk = PlainObjectKey(type="baseline_role", id=role.role_id)
        link(PlainObjectKey(type="node", id=role.node_id), rk)
        for mid in role.mapping_ids:
            link(PlainObjectKey(type="mapping", id=mid), rk)
        if role.production_section_id is not None:
            link(PlainObjectKey(type="production_section", id=role.production_section_id), rk)
        if role.edge_id is not None:
            link(PlainObjectKey(type="edge", id=role.edge_id), rk)
        if role.kind == "spray_production_entry" and role.edge_id is not None and role.edge_id in idx.edges:
            e = idx.edges[role.edge_id][1]
            if e.route_status == "allowed":
                link(rk, PlainObjectKey(type="edge", id=role.edge_id))
            if (role.edge_id, "production") in idx.purpose_permissions:
                link(rk, PurposePermissionKey(type="purpose_permission", id=role.edge_id, purpose="production"))
        elif role.kind == "production_start" and role.production_section_id is not None:
            for rel in round_rels_by_sec_from.get((role.production_section_id, role.node_id), ()):
                link(rk, PlainObjectKey(type="production_relation", id=rel.relation_id))

    # PVC oven modes -> entering edges / purposes / dry capability
    for mode in model.pvc_oven_modes:
        mk = PlainObjectKey(type="pvc_oven_mode", id=mode.node_id)
        link(PlainObjectKey(type="node", id=mode.node_id), mk)
        for cid in _node_dry_cap_ids(mode.node_id, idx):
            link(mk, PlainObjectKey(type="capability", id=cid))
        for e in model.edges:
            if e.to_id == mode.node_id:
                if e.route_status == "allowed":
                    link(mk, PlainObjectKey(type="edge", id=e.edge_id))
                for p in PURPOSES:
                    if (e.edge_id, p) in idx.purpose_permissions:
                        link(mk, PurposePermissionKey(type="purpose_permission", id=e.edge_id, purpose=p))

    # Catalogs -> rules -> rule_applicability -> target
    for rule in model.rules:
        rk = VersionedObjectKey(type="rule", id=rule.rule_id, version=rule.version)
        if rule.kind == "set" and rule.definition.coverage is not None:
            for cref in rule.definition.coverage.catalog_refs:
                link(VersionedObjectKey(type="catalog", id=cref.id, version=cref.version), rk)

    for ra in model.rule_applicability:
        rak = PlainObjectKey(type="rule_applicability", id=ra.applicability_id)
        if ra.production_section_id is not None:
            link(PlainObjectKey(type="production_section", id=ra.production_section_id), rak)
        if ra.status == "applicable" and ra.rule_ref is not None:
            link(VersionedObjectKey(type="rule", id=ra.rule_ref.id, version=ra.rule_ref.version), rak)
        link(rak, normalize_object_key(ra.target))

    # Resources -> real targets & metering/mapping deps -> resource
    # NOTE: Targets do NOT link back to resource (so changing one purpose never demotes sibling purposes via shared resource!)
    for res in model.resources:
        res_k = VersionedObjectKey(type="resource", id=res.resource_id, version=res.version)
        if res.metering is not None:
            link(PlainObjectKey(type="node", id=res.metering.node_id), res_k)
            for eid in res.metering.edge_ids:
                link(PlainObjectKey(type="edge", id=eid), res_k)
        for mid in res.position_mapping_ids:
            link(PlainObjectKey(type="mapping", id=mid), res_k)
        for t in res.targets:
            link(res_k, normalize_object_key(t))

    return adj


def missing_review_issues(model: DraftV2, idx: IndexV2, dependents):
    from .catalog_update import missing_code_issues

    affected = defaultdict(list)
    for key, issues in missing_code_issues(model, idx).items():
        pending = deque([key])
        visited = {key}
        while pending:
            current = pending.popleft()
            affected[current].extend(issues)
            for dependent in sorted(dependents.get(current, set()) - visited, key=object_key_order):
                visited.add(dependent)
                pending.append(dependent)
    return affected


def _confirm_preconditions(
    key: ObjectKey,
    idx: IndexV2,
    resolution: Any,
    confirmed_pool: set[ObjectKey],
    work: DraftV2,
) -> list[IssueV2]:
    """Check §3.1 13-object confirmation preconditions assuming `confirmed_pool` are confirmed."""
    issues: list[IssueV2] = []
    _, obj, path = idx.by_key[key]
    purpose = getattr(key, "purpose", None)
    version = getattr(key, "version", None)

    def missing_precond(msg: str, rel: list[ObjectKey], reason: str = "precondition_unmet") -> None:
        issues.append(
            issue_v2(
                "REVIEW_REQUIRED",
                key.type,
                key.id,
                path,
                msg,
                "Confirm required prerequisite objects first or in the same batch",
                purpose=purpose,
                version=version,
                related_objects=rel,
                reason=reason,
            )
        )

    def require_confirmed(req_keys: list[ObjectKey], label: str) -> None:
        unmet = [k for k in req_keys if normalize_object_key(k) not in confirmed_pool]
        if unmet:
            missing_precond(f"Required {label} must be confirmed", unmet)

    if key.type == "mapping":
        if key.id in resolution.invalid_mappings or idx.nodes[obj.node_id][1].binding_status != "mapped":
            missing_precond(
                "Mapping requires a valid mapped node and device ownership",
                [PlainObjectKey(type="node", id=obj.node_id)],
            )
    elif key.type == "node":
        if obj.binding_status == "mapped":
            node_maps = [
                PlainObjectKey(type="mapping", id=mid)
                for mid, (_, m) in idx.mappings.items()
                if m.node_id == key.id
            ]
            require_confirmed(node_maps, "node mappings")
    elif key.type == "edge":
        require_confirmed(
            [PlainObjectKey(type="node", id=obj.from_id), PlainObjectKey(type="node", id=obj.to_id)],
            "endpoint nodes",
        )
        require_confirmed(
            [PlainObjectKey(type="rule_applicability", id=rid) for rid in obj.rule_applicability_ids],
            "edge rule_applicability",
        )
        require_confirmed(
            [VersionedObjectKey(type="resource", id=r.id, version=r.version) for r in obj.resource_refs],
            "edge resources",
        )
        if obj.route_status == "allowed":
            all_cids = [
                *obj.production_capability_ids,
                *obj.storage_capability_ids,
                *obj.transit_capability_ids,
            ]
            require_confirmed([PlainObjectKey(type="capability", id=c) for c in all_cids], "universal capabilities")
            to_has_op = any(c.node_id == obj.to_id and c.kind == "operation" for _, c in idx.capabilities.values())
            prod_caps = [
                idx.capabilities[c][1]
                for c in obj.production_capability_ids
                if idx.capabilities[c][1].node_id == obj.to_id
                and (idx.capabilities[c][1].kind == "operation" or (not to_has_op and idx.capabilities[c][1].kind == "transport"))
            ]
            if not prod_caps:
                missing_precond(
                    "Universal allowed edge requires a confirmed production capability on target node",
                    [PlainObjectKey(type="node", id=obj.to_id)],
                    "production_capability_missing",
                )
            else:
                edge_sections = [
                    idx.production_sections[r.production_section_id][1]
                    for r in work.production_relations
                    if r.edge_id == obj.edge_id and r.kind in _ROUND_REL_KINDS
                ]
                if to_has_op and edge_sections:
                    for ps in edge_sections:
                        if not any(capability_matches_production_section(c, ps, idx) for c in prod_caps):
                            issues.append(
                                issue_v2(
                                    "BASELINE_CONFLICT",
                                    "edge",
                                    key.id,
                                    path,
                                    f"Universal edge capability does not match production_section {ps.production_section_id!r} ({ps.operation!r}, {ps.step_codes!r})",
                                    "Attach a matching operation capability covering the section's operation and step_codes",
                                    related_objects=[key, PlainObjectKey(type="production_section", id=ps.production_section_id)],
                                    reason="capability_section_step_mismatch",
                                )
                            )
            if not any(idx.capabilities[c][1].node_id == obj.to_id and idx.capabilities[c][1].kind == "storage" for c in obj.storage_capability_ids):
                missing_precond("Universal allowed edge requires a confirmed storage capability on target node", [PlainObjectKey(type="node", id=obj.to_id)], "storage_capability_missing")
            if not any(idx.capabilities[c][1].node_id == obj.to_id and idx.capabilities[c][1].kind == "transport" for c in obj.transit_capability_ids):
                missing_precond("Universal allowed edge requires a confirmed transport capability on target node", [PlainObjectKey(type="node", id=obj.to_id)], "transport_capability_missing")
            if _is_pvc_oven_node(obj.to_id, idx):
                if obj.to_id not in idx.pvc_oven_modes:
                    missing_precond("Target PVC oven requires pvc_oven_mode", [PlainObjectKey(type="node", id=obj.to_id)])
                else:
                    require_confirmed([PlainObjectKey(type="pvc_oven_mode", id=obj.to_id)], "pvc_oven_mode")
                    cfg = idx.pvc_oven_modes[obj.to_id][1].configuration
                    if cfg in ("C", "D"):
                        issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                "edge",
                                key.id,
                                path,
                                f"Cannot confirm universal allowed edge entering PVC configuration {cfg!r} oven",
                                "Use purpose_restricted for allowed non-production uses on C, or block entry on D",
                                related_objects=[key, PlainObjectKey(type="pvc_oven_mode", id=obj.to_id)],
                                reason=f"pvc_{cfg.lower()}_conflict",
                            )
                        )
            if obj.to_id in work.baseline.stopped_spray_ids:
                issues.append(
                    issue_v2(
                        "BASELINE_CONFLICT",
                        "edge",
                        key.id,
                        path,
                        "Cannot confirm universal allowed edge entering stopped spray booth",
                        "Use purpose_restricted for storage/transit or switch baseline context",
                        related_objects=[key, PlainObjectKey(type="node", id=obj.to_id)],
                        reason="stopped_spray_production_conflict",
                    )
                )
    elif key.type == "purpose_permission":
        require_confirmed([PlainObjectKey(type="edge", id=obj.edge_id)], "parent edge")
        require_confirmed(
            [PlainObjectKey(type="rule_applicability", id=rid) for rid in obj.rule_applicability_ids],
            "purpose rule_applicability",
        )
        require_confirmed(
            [VersionedObjectKey(type="resource", id=r.id, version=r.version) for r in obj.resource_refs],
            "purpose resources",
        )
        if obj.route_status == "allowed":
            edge = idx.edges[obj.edge_id][1]
            if edge.route_status != "purpose_restricted":
                missing_precond(
                    "Confirming an allowed purpose_permission requires parent edge route_status='purpose_restricted'",
                    [PlainObjectKey(type="edge", id=obj.edge_id)],
                    "parent_not_purpose_restricted",
                )
            require_confirmed([PlainObjectKey(type="capability", id=c) for c in obj.capability_ids], "purpose capabilities")
            if obj.purpose == "storage":
                stor_caps = [
                    idx.capabilities[c][1]
                    for c in obj.capability_ids
                    if idx.capabilities[c][1].node_id == edge.to_id and idx.capabilities[c][1].kind == "storage"
                ]
                if not stor_caps:
                    missing_precond("Allowed storage purpose requires a confirmed storage capability on target node", [PlainObjectKey(type="node", id=edge.to_id)], "storage_capability_missing")
                else:
                    extra_ra = list(edge.rule_applicability_ids) + list(obj.rule_applicability_ids)
                    missing_fit = storage_capability_fit_missing(
                        stor_caps[0], idx, confirmed_pool, extra_ra_ids=extra_ra, require_selected=False
                    )
                    if missing_fit:
                        missing_precond(
                            f"Allowed storage purpose lacks confirmed physical fit rule_applicability: {missing_fit}",
                            [PlainObjectKey(type="capability", id=stor_caps[0].capability_id)],
                            "required_condition_missing",
                        )
            elif obj.purpose == "transit":
                tr_caps = [
                    idx.capabilities[c][1]
                    for c in obj.capability_ids
                    if idx.capabilities[c][1].node_id == edge.to_id and idx.capabilities[c][1].kind == "transport"
                ]
                if not tr_caps:
                    missing_precond("Allowed transit purpose requires a confirmed transport capability on target node", [PlainObjectKey(type="node", id=edge.to_id)], "transport_capability_missing")
            elif obj.purpose == "production":
                # R03: Shared capability, section, operation & step_codes matching during pure confirmation!
                to_has_op = any(c.node_id == edge.to_id and c.kind == "operation" for _, c in idx.capabilities.values())
                prod_caps = [
                    idx.capabilities[c][1]
                    for c in obj.capability_ids
                    if idx.capabilities[c][1].node_id == edge.to_id
                    and (idx.capabilities[c][1].kind == "operation" or (not to_has_op and idx.capabilities[c][1].kind == "transport"))
                ]
                if not prod_caps:
                    missing_precond(
                        f"Allowed production purpose requires a confirmed {'operation' if to_has_op else 'transport'} capability on target node",
                        [PlainObjectKey(type="node", id=edge.to_id)],
                        "production_capability_missing",
                    )
                if edge.to_id in work.baseline.stopped_spray_ids:
                    issues.append(
                        issue_v2(
                            "BASELINE_CONFLICT",
                            "purpose_permission",
                            obj.edge_id,
                            path,
                            "Cannot confirm allowed production purpose entering stopped spray booth",
                            "Switch baseline context to lift stopped_spray before permitting production",
                            purpose="production",
                            related_objects=[key, PlainObjectKey(type="node", id=edge.to_id)],
                            reason="stopped_spray_production_conflict",
                        )
                    )
                spray_nodes = {c.node_id for _, c in idx.capabilities.values() if c.kind == "operation" and c.operation == "spray"}
                if edge.to_id in spray_nodes:
                    entries = [
                        PlainObjectKey(type="baseline_role", id=r.role_id)
                        for r in work.baseline_roles
                        if r.kind == "spray_production_entry" and r.edge_id == obj.edge_id and r.node_id == edge.to_id
                    ]
                    if not entries or not any(ek in confirmed_pool for ek in entries):
                        missing_precond("Allowed production into spray booth requires confirmed spray_production_entry role", entries or [PlainObjectKey(type="node", id=edge.to_id)], "spray_entry_role_missing")
                    rels = [
                        PlainObjectKey(type="production_relation", id=r.relation_id)
                        for r in work.production_relations
                        if r.edge_id == obj.edge_id and r.kind in _ROUND_REL_KINDS
                    ]
                    if not rels or not any(rk in confirmed_pool for rk in rels):
                        missing_precond("Allowed production into spray booth requires confirmed production_relation", rels or [PlainObjectKey(type="edge", id=obj.edge_id)], "production_relation_missing")
                # Check section operation/step_codes & required rule_applicability match!
                edge_sections = [
                    idx.production_sections[r.production_section_id][1]
                    for r in work.production_relations
                    if r.edge_id == obj.edge_id and r.kind in _ROUND_REL_KINDS
                ]
                if prod_caps and to_has_op and edge_sections:
                    to_skind = _node_section_kind(edge.to_id, idx)
                    cap_ra = list(edge.rule_applicability_ids) + list(obj.rule_applicability_ids)
                    for c in prod_caps:
                        cap_ra.extend(c.rule_applicability_ids)
                    for ps in edge_sections:
                        sec_matched = [c for c in prod_caps if capability_matches_production_section(c, ps, idx)]
                        if not sec_matched:
                            issues.append(
                                issue_v2(
                                    "BASELINE_CONFLICT",
                                    "purpose_permission",
                                    obj.edge_id,
                                    path,
                                    f"Capability on {edge.to_id!r} does not cover production_section {ps.production_section_id!r} ({ps.operation!r}, {ps.step_codes!r})",
                                    "Attach an operation capability matching the section's process section, operation and step_codes",
                                    purpose="production",
                                    related_objects=[key, PlainObjectKey(type="production_section", id=ps.production_section_id)],
                                    reason="capability_section_step_mismatch",
                                )
                            )
                        elif to_skind in ("topcoat_main", "topcoat_bypass_41") and ps.operation == "spray":
                            covered = _effective_ra_condition_keys(
                                cap_ra,
                                set(),
                                idx,
                                confirmed_pool,
                                process_section_id=ps.process_section_id,
                                production_section_id=ps.production_section_id,
                                operation=ps.operation,
                                required_step_codes=ps.step_codes,
                                require_selected=False,
                            )
                            missing_conds = sorted({"body_type", "color", "body_type_color"} - covered)
                            if missing_conds:
                                missing_precond(
                                    f"Topcoat spray production lacks confirmed rule_applicability for section {ps.production_section_id!r}: {missing_conds}",
                                    [PlainObjectKey(type="production_section", id=ps.production_section_id)],
                                    "required_condition_missing",
                                )
            if _is_pvc_oven_node(edge.to_id, idx):
                if edge.to_id not in idx.pvc_oven_modes:
                    missing_precond("Target PVC oven requires confirmed pvc_oven_mode", [PlainObjectKey(type="node", id=edge.to_id)])
                else:
                    require_confirmed([PlainObjectKey(type="pvc_oven_mode", id=edge.to_id)], "pvc_oven_mode")
                    cfg = idx.pvc_oven_modes[edge.to_id][1].configuration
                    if cfg == "D" or (cfg == "C" and obj.purpose == "production"):
                        issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                "purpose_permission",
                                obj.edge_id,
                                path,
                                f"PVC configuration {cfg!r} prohibits confirming {obj.purpose!r} entry",
                                "Respect PVC oven configuration limits",
                                purpose=obj.purpose,
                                related_objects=[key, PlainObjectKey(type="pvc_oven_mode", id=edge.to_id)],
                                reason=f"pvc_{cfg.lower()}_conflict",
                            )
                        )
    elif key.type == "capability":
        require_confirmed([PlainObjectKey(type="node", id=obj.node_id)], "owner node")
        require_confirmed(
            [PlainObjectKey(type="rule_applicability", id=rid) for rid in obj.rule_applicability_ids],
            "capability rule_applicability",
        )
        require_confirmed(
            [VersionedObjectKey(type="resource", id=r.id, version=r.version) for r in obj.resource_refs],
            "capability resources",
        )
        if obj.kind == "storage":
            # R05: Physical storage capability MUST verify body_type & carrier_type fit rules at confirmation time!
            missing_fit = storage_capability_fit_missing(obj, idx, confirmed_pool, require_selected=False)
            if missing_fit:
                missing_precond(
                    f"Physical storage capability {key.id!r} requires confirmed fit rule_applicability: {missing_fit}",
                    [key],
                    "required_condition_missing",
                )
    elif key.type == "production_section":
        skind = idx.process_sections[obj.process_section_id][1].kind
        if skind in ("topcoat_main", "topcoat_bypass_41") and obj.line_policy != "same_line":
            issues.append(
                issue_v2(
                    "BASELINE_CONFLICT",
                    "production_section",
                    key.id,
                    path,
                    f"Topcoat section {skind!r} requires line_policy='same_line'",
                    "Set line_policy to 'same_line'",
                    related_objects=[key],
                    reason="topcoat_requires_same_line",
                )
            )
    elif key.type == "baseline_role":
        require_confirmed([PlainObjectKey(type="node", id=obj.node_id)], "role node")
        require_confirmed([PlainObjectKey(type="mapping", id=m) for m in obj.mapping_ids], "role mappings")
        if obj.production_section_id is not None:
            require_confirmed([PlainObjectKey(type="production_section", id=obj.production_section_id)], "production_section")
        if obj.kind == "spray_production_entry":
            # Role locates edge (does NOT require edge confirmed first!), and requires confirmed spray capability on node!
            spray_caps = [
                PlainObjectKey(type="capability", id=cid)
                for cid, (_, cap) in idx.capabilities.items()
                if cap.node_id == obj.node_id and cap.kind == "operation" and cap.operation == "spray"
            ]
            if not spray_caps or not any(ck in confirmed_pool for ck in spray_caps):
                missing_precond("spray_production_entry requires confirmed spray capability on target node", spray_caps or [PlainObjectKey(type="node", id=obj.node_id)])
    elif key.type == "production_relation":
        require_confirmed([PlainObjectKey(type="production_section", id=obj.production_section_id)], "production_section")
        edge = idx.edges[obj.edge_id][1]
        # Locates physical edge (does NOT require edge confirmed first!), requires both endpoints & own rule_applicability confirmed!
        require_confirmed(
            [PlainObjectKey(type="node", id=edge.from_id), PlainObjectKey(type="node", id=edge.to_id)],
            "relation endpoints",
        )
        require_confirmed(
            [PlainObjectKey(type="rule_applicability", id=rid) for rid in obj.rule_applicability_ids],
            "relation rule_applicability",
        )
    elif key.type == "pvc_oven_mode":
        require_confirmed([PlainObjectKey(type="node", id=obj.node_id)], "oven node")
        dry_caps = [PlainObjectKey(type="capability", id=cid) for cid in _node_dry_cap_ids(obj.node_id, idx)]
        require_confirmed(dry_caps, "oven dry capability")
        require_confirmed(
            [PlainObjectKey(type="rule_applicability", id=rid) for rid in obj.rule_applicability_ids],
            "oven mode rule_applicability",
        )
    elif key.type == "rule_applicability":
        # Locates target (does NOT require target confirmed first!)
        if obj.status == "applicable" and obj.rule_ref is not None:
            require_confirmed(
                [VersionedObjectKey(type="rule", id=obj.rule_ref.id, version=obj.rule_ref.version)],
                "referenced rule version",
            )
    elif key.type == "rule":
        if obj.kind == "set" and obj.definition.coverage is not None:
            require_confirmed(
                [VersionedObjectKey(type="catalog", id=r.id, version=r.version) for r in obj.definition.coverage.catalog_refs],
                "coverage catalog versions",
            )
    elif key.type == "resource":
        require_confirmed(
            [PlainObjectKey(type="rule_applicability", id=rid) for rid in obj.rule_applicability_ids],
            "resource rule_applicability",
        )

    return issues


def validate_operation_keys_v2(
    confirm_keys: list[ObjectKey] | list[dict] | None,
    withdraw_keys: list[ObjectKey] | list[dict] | None,
    idx: IndexV2,
) -> tuple[list[ObjectKey], list[ObjectKey]]:
    """Parse, deduplicate and verify existence & disjointness of confirm_keys and withdraw_keys."""
    parsed_confirm: list[ObjectKey] = []
    parsed_withdraw: list[ObjectKey] = []
    if confirm_keys is not None:
        raw_c = [
            k.model_dump(mode="python") if not isinstance(k, dict) else k
            for k in confirm_keys
        ]
        parsed_confirm = parse_object_keys(raw_c, field_name="confirm_keys")
    if withdraw_keys is not None:
        raw_w = [
            k.model_dump(mode="python") if not isinstance(k, dict) else k
            for k in withdraw_keys
        ]
        parsed_withdraw = parse_object_keys(raw_w, field_name="withdraw_keys")

    confirm_set = {normalize_object_key(k) for k in parsed_confirm}
    withdraw_set = {normalize_object_key(k) for k in parsed_withdraw}
    overlap = sorted(confirm_set & withdraw_set, key=object_key_order)
    if overlap:
        raise TopologyError([
            issue_v2(
                "FORMAT_INVALID",
                "model",
                None,
                "/confirm_keys",
                "confirm_keys and withdraw_keys must not contain the same ObjectKey",
                "Remove overlapping keys from either confirm_keys or withdraw_keys",
                related_objects=overlap,
                reason="confirm_withdraw_overlap",
            )
        ])

    missing_issues: list[IssueV2] = []
    for field_name, items in (("confirm_keys", parsed_confirm), ("withdraw_keys", parsed_withdraw)):
        for i, k in enumerate(items):
            nk = normalize_object_key(k)
            if not idx.contains(nk):
                missing_issues.append(
                    issue_v2(
                        "REF_MISSING",
                        nk.type,
                        nk.id,
                        pointer(field_name, i),
                        f"Object {nk!s} is absent from the draft",
                        "Select an existing object in this draft",
                        purpose=getattr(nk, "purpose", None),
                        version=getattr(nk, "version", None),
                        related_objects=[nk],
                        reason="ref_missing",
                    )
                )
    if missing_issues:
        raise TopologyError(missing_issues)

    return sorted(confirm_set, key=object_key_order), sorted(withdraw_set, key=object_key_order)


def reconcile_draft_v2(
    original: DraftV2,
    edited: DraftV2,
    snapshot: DeviceSnapshot,
    *,
    confirm_keys: list[ObjectKey] | list[dict] | None = None,
    withdraw_keys: list[ObjectKey] | list[dict] | None = None,
    incomparable: IssueV2 | None = None,
) -> DeviceComparisonV2:
    """Reconcile a structurally valid 2.0 edit against its trusted persisted revision."""
    work = edited.model_copy(deep=True)
    # Server ignores client-submitted migration and baseline_boundary overrides.
    work.migration = original.migration.model_copy(deep=True) if original.migration is not None else None
    baseline_snap = DeviceSnapshot(original.device_sha256, tuple(original.device_index))
    if incomparable is None and baseline_snap.sha256 == snapshot.sha256 and baseline_snap.rows != snapshot.rows:
        incomparable = issue_v2(
            "BASELINE_MISSING",
            "device",
            None,
            "/device_index",
            "Stored device index differs from identical configuration bytes",
            "Rebuild a pending draft or recover a usable backup",
            reason="same_config_different_index",
        )
    invalid_baseline = incomparable is not None
    changed_devices, order_changed = _device_diff(baseline_snap, snapshot)

    orig_idx = build_index_v2(original)
    cur_idx = build_index_v2(work)
    req_confirm, req_withdraw = validate_operation_keys_v2(confirm_keys, withdraw_keys, cur_idx)
    req_confirm_set = set(req_confirm)
    req_withdraw_set = set(req_withdraw)

    before_res = resolve_mappings(original, baseline_snap)
    # Capture trusted baseline_boundary from persisted original
    work.baseline_boundary = capture_boundary_from_model(
        original, orig_idx, before_res,
        evidence_revision=None if invalid_baseline else original.revision,
    )

    # Compute permit_before snapshot from trusted original (empty when baseline/history invalid — R07!)
    if invalid_baseline:
        permit_before = list(_empty_permits())
    else:
        before_val = validate_model_v2(original, baseline_snap, operation="preview")
        permit_before = list(before_val.permits)

    # Device exclusions reconciliation
    prev_exclusions = {item.key for item in original.excluded_keys}
    affected_exclusions = {
        row.key
        for row in work.excluded_keys
        if row.key in prev_exclusions
        and (invalid_baseline or baseline_snap.labels_for(row.key) != snapshot.labels_for(row.key))
    }
    work.excluded_keys = [row for row in work.excluded_keys if row.key not in affected_exclusions]
    after_res = resolve_mappings(work, snapshot)

    # Detect direct changes & manual revocations
    directly_changed: set[ObjectKey] = set()
    issues: list[IssueV2] = []
    if incomparable is not None:
        issues.append(incomparable)

    # Check process_sections changes (section removed or kind changed)
    orig_sec = {s.section_id: s.kind for s in original.process_sections}
    cur_sec = {s.section_id: s.kind for s in work.process_sections}
    changed_sec_ids = {sid for sid in orig_sec.keys() | cur_sec.keys() if orig_sec.get(sid) != cur_sec.get(sid)}
    if changed_sec_ids:
        for nid, (_, n) in cur_idx.nodes.items():
            if n.process_section_id in changed_sec_ids:
                directly_changed.add(PlainObjectKey(type="node", id=nid))
        for psid, (_, ps) in cur_idx.production_sections.items():
            if ps.process_section_id in changed_sec_ids:
                directly_changed.add(PlainObjectKey(type="production_section", id=psid))
        for raid, (_, ra) in cur_idx.rule_applicability.items():
            if ra.process_section_id in changed_sec_ids:
                directly_changed.add(PlainObjectKey(type="rule_applicability", id=raid))

    all_keys = set(orig_idx.by_key.keys()) | set(cur_idx.by_key.keys())
    for k in sorted(all_keys, key=object_key_order):
        old_entry = orig_idx.by_key.get(k)
        new_entry = cur_idx.by_key.get(k)
        old_obj = old_entry[1] if old_entry else None
        new_obj = new_entry[1] if new_entry else None
        if k in req_withdraw_set:
            directly_changed.add(k)
            continue
        if old_obj is None or new_obj is None:
            directly_changed.add(k)
            continue
        manually_revoked = (
            old_obj.review_status == "confirmed"
            and new_obj.review_status == "draft"
            and k not in req_confirm_set
        )
        if manually_revoked or _business_v2(k, old_obj) != _business_v2(k, new_obj):
            directly_changed.add(k)

    # Device drift affecting mappings
    for mid, (_, mapping) in cur_idx.mappings.items():
        need_review = mid in (after_res.invalid_mappings - before_res.invalid_mappings)
        keys = before_res.mapping_keys.get(mid, ()) + after_res.mapping_keys.get(mid, ())
        alias_change = any(baseline_snap.labels_for(key) != snapshot.labels_for(key) for key in keys)
        selection_lost = mapping.mode == "selected" and any(
            mapping.process_area in baseline_snap.labels_for(key)
            and mapping.process_area not in snapshot.labels_for(key)
            for key in mapping.selected_keys
        )
        if invalid_baseline or need_review or alias_change or selection_lost:
            directly_changed.add(PlainObjectKey(type="mapping", id=mid))

    # Top-level baseline registration sets (order-insensitive! Spec §4.1 & F03)
    baseline_list_changed = False
    for field_name, key_type in (
        ("pre_start_ids", "node"),
        ("spray_ids", "node"),
        ("stopped_spray_ids", "node"),
        ("conditional_edge_ids", "edge"),
    ):
        old_set = set(getattr(original.baseline, field_name))
        new_set = set(getattr(work.baseline, field_name))
        sym = old_set ^ new_set
        if sym:
            baseline_list_changed = True
            for oid in sym:
                directly_changed.add(PlainObjectKey(type=key_type, id=oid))  # type: ignore[arg-type]

    old_cp = {(pk.edge_id, pk.purpose) for pk in original.baseline.conditional_purposes}
    new_cp = {(pk.edge_id, pk.purpose) for pk in work.baseline.conditional_purposes}
    sym_cp = old_cp ^ new_cp
    if sym_cp:
        baseline_list_changed = True
        for eid, purp in sym_cp:
            if (eid, purp) in cur_idx.purpose_permissions or (eid, purp) in orig_idx.purpose_permissions:
                directly_changed.add(PurposePermissionKey(type="purpose_permission", id=eid, purpose=purp))
            else:
                directly_changed.add(PlainObjectKey(type="edge", id=eid))

    context_changed = (original.scope.context, original.scope.as_of) != (work.scope.context, work.scope.as_of)
    clear_scope = invalid_baseline or baseline_list_changed or context_changed

    # Multi-hop propagation across BEFORE and AFTER dependency graphs!
    before_dep = _build_dependents_graph(original, orig_idx)
    after_dep = _build_dependents_graph(work, cur_idx)
    missing_issues = missing_review_issues(work, cur_idx, after_dep)
    directly_changed.update(missing_issues)
    reset: set[ObjectKey] = set(directly_changed)
    if context_changed or invalid_baseline:
        reset.update(cur_idx.by_key.keys())
    else:
        q = deque(sorted(directly_changed, key=object_key_order))
        while q:
            cur = q.popleft()
            if cur in orig_idx.by_key or cur.type not in ("production_relation", "purpose_permission", "baseline_role"):
                neighbors = before_dep.get(cur, set()) | after_dep.get(cur, set())
            else:
                neighbors = before_dep.get(cur, set())
            for nxt in sorted(neighbors, key=object_key_order):
                if nxt not in reset:
                    reset.add(nxt)
                    q.append(nxt)

    # Apply demotions (server ignores any client-forged confirmation flags)
    was_confirmed = {
        k for k, (_, obj, _) in orig_idx.by_key.items() if obj.review_status == "confirmed"
    }
    for k, (_, obj, _) in cur_idx.by_key.items():
        if k in reset or k not in was_confirmed:
            obj.review_status = "draft"
        else:
            obj.review_status = "confirmed"

    demoted_keys = sorted((was_confirmed & reset) & set(cur_idx.by_key.keys()), key=object_key_order)
    demoted_set = set(demoted_keys)

    # Scope contraction (R06: also prune downstream production scope items whose upstream supply was removed/demoted!)
    orig_scope_keys = scope_all_keys(original.scope) if original.scope.purpose == "confirmed" else set()
    edited_scope_keys = scope_all_keys(work.scope) if work.scope.purpose == "confirmed" else set()
    scope_removed_for_contraction = (orig_scope_keys - edited_scope_keys) | reset
    if clear_scope:
        clear_scope_v2(work.scope)
    elif work.scope.purpose == "confirmed" and (scope_removed_for_contraction & (edited_scope_keys | orig_scope_keys)):
        retained = edited_scope_keys - reset
        changed_iter = True
        while changed_iter:
            changed_iter = False
            for k in list(retained):
                deps, _ = direct_scope_dependencies_v2(k, cur_idx)
                if not (deps <= retained):
                    retained.remove(k)
                    changed_iter = True
            # Prune downstream production items whose upstream round relation/purpose left `retained`
            removed_or_reset = (
                ((orig_scope_keys | edited_scope_keys) - retained)
                | (reset & set(orig_idx.by_key.keys()) & set(cur_idx.by_key.keys()))
            )
            if removed_or_reset:
                q_pr = deque(sorted(removed_or_reset & set(after_dep.keys()), key=object_key_order))
                seen_pr = set(q_pr)
                while q_pr:
                    cur_k = q_pr.popleft()
                    # Only cascade production_relation / production purpose / production start removals
                    if cur_k.type not in ("production_relation", "purpose_permission", "baseline_role"):
                        continue
                    if cur_k.type == "purpose_permission" and cur_k.purpose != "production":
                        continue
                    for nxt in after_dep.get(cur_k, ()):
                        if nxt.type in ("production_relation", "purpose_permission") and nxt in retained:
                            if nxt.type == "purpose_permission" and nxt.purpose != "production":
                                continue
                            retained.remove(nxt)
                            changed_iter = True
                            if nxt not in seen_pr:
                                seen_pr.add(nxt)
                                q_pr.append(nxt)
            # Prune orphaned intermediate production edges that lost all confirmed downstream paths to an operation
            conf_round_adj: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
            rels_by_edge_sec: dict[str, list[Any]] = defaultdict(list)
            for rel in work.production_relations:
                if rel.kind in _ROUND_REL_KINDS and rel.review_status == "confirmed" and rel.edge_id in cur_idx.edges:
                    e_r = cur_idx.edges[rel.edge_id][1]
                    conf_round_adj[rel.production_section_id][e_r.from_id].append(e_r.to_id)
                    rels_by_edge_sec[rel.edge_id].append(rel)
            for k in list(retained):
                if k.type != "purpose_permission" or k.purpose != "production":
                    continue
                if (k.id, "production") not in cur_idx.purpose_permissions:
                    continue
                pp_obj = cur_idx.purpose_permissions[(k.id, "production")][1]
                if pp_obj.route_status != "allowed" or k.id not in cur_idx.edges:
                    continue
                e_obj = cur_idx.edges[k.id][1]
                has_op_cap = any(
                    cid in cur_idx.capabilities and cur_idx.capabilities[cid][1].kind == "operation"
                    for cid in pp_obj.capability_ids
                )
                if has_op_cap:
                    continue
                # Intermediate production edge: verify at least one confirmed round relation in `retained` reaches a matching op node
                edge_rels = [
                    r for r in rels_by_edge_sec.get(k.id, ())
                    if PlainObjectKey(type="production_relation", id=r.relation_id) in retained
                ]
                reaches_op = False
                for rel in edge_rels:
                    ps_entry = cur_idx.production_sections.get(rel.production_section_id)
                    if ps_entry is None:
                        continue
                    ps_obj = ps_entry[1]
                    op_nodes = {
                        c.node_id for c in work.capabilities
                        if c.kind == "operation" and c.operation == ps_obj.operation
                    }
                    seen_n = {e_obj.to_id}
                    q_n = deque([e_obj.to_id])
                    while q_n and not reaches_op:
                        u_n = q_n.popleft()
                        if u_n in op_nodes:
                            reaches_op = True
                            break
                        for v_n in conf_round_adj[rel.production_section_id].get(u_n, ()):
                            if v_n not in seen_n:
                                seen_n.add(v_n)
                                q_n.append(v_n)
                    if reaches_op:
                        break
                if not reaches_op:
                    retained.remove(k)
                    for rel in edge_rels:
                        rk_rem = PlainObjectKey(type="production_relation", id=rel.relation_id)
                        retained.discard(rk_rem)
                    changed_iter = True
        apply_keys_to_scope_v2(work.scope, retained)

    final_scope_keys = scope_all_keys(work.scope) if work.scope.purpose == "confirmed" else set()
    removed_scope_only_keys = sorted(
        (orig_scope_keys - final_scope_keys) & set(cur_idx.by_key.keys()) - demoted_set,
        key=object_key_order,
    )

    # Iterative batch confirmation (Spec §3.1 & §5)
    candidates: set[ObjectKey] = set()
    rejected_confirm: dict[ObjectKey, list[IssueV2]] = defaultdict(list)
    boundary = work.baseline_boundary
    unproved_current_baseline = boundary.verification == "review_required" and work.scope.context == boundary.context

    # Pre-count edges per directed pair for parallel-edge channel_identity requirement
    directed_pair_counts: dict[tuple[str, str], int] = defaultdict(int)
    for e in work.edges:
        directed_pair_counts[(e.from_id, e.to_id)] += 1

    for ck in req_confirm:
        if ck in missing_issues:
            rejected_confirm[ck].extend(missing_issues[ck])
            continue
        if unproved_current_baseline:
            rejected_confirm[ck].append(
                issue_v2(
                    "REVIEW_REQUIRED",
                    ck.type,
                    ck.id,
                    cur_idx.by_key[ck][2],
                    "Cannot confirm an object under a baseline that could not be proved",
                    "Verify current baseline evidence or switch scope.context and re-review",
                    purpose=getattr(ck, "purpose", None),
                    version=getattr(ck, "version", None),
                    related_objects=[ck],
                    reason="boundary_unverified",
                )
            )
            continue
        if ck in reset or ck not in orig_idx.by_key:
            rejected_confirm[ck].append(
                issue_v2(
                    "REVIEW_REQUIRED",
                    ck.type,
                    ck.id,
                    cur_idx.by_key[ck][2],
                    "Cannot confirm an object added, modified or demoted in the same save",
                    "Save edits first, then explicitly confirm the stored object",
                    purpose=getattr(ck, "purpose", None),
                    version=getattr(ck, "version", None),
                    related_objects=[ck],
                    reason="confirm_affected_by_edit",
                )
            )
            continue
        _, obj, path = cur_idx.by_key[ck]
        if obj.review_status == "confirmed":
            continue
        own_issues = object_effective_issues_v2(
            ck, obj, path, cur_idx, after_res, work.scope, require_confirmed_flag=False
        )
        if own_issues:
            rejected_confirm[ck].extend(own_issues)
            continue
        if ck.type == "edge":
            par_issues = parallel_channel_evidence_issues(work, cur_idx, active_edge_ids={ck.id})
            if par_issues:
                rejected_confirm[ck].extend(par_issues)
                continue
        candidates.add(ck)

    active_resource_versions = defaultdict(set)
    for (identity, version), (_, resource) in cur_idx.resources.items():
        key = VersionedObjectKey(type="resource", id=identity, version=version)
        if resource.review_status == "confirmed" or key in candidates:
            active_resource_versions[identity].add(key)
    for key in sorted(candidates, key=object_key_order):
        if key.type != "resource" or len(active_resource_versions[key.id]) < 2:
            continue
        candidates.remove(key)
        rejected_confirm[key].append(issue_v2(
            "REVIEW_REQUIRED", "resource", key.id, cur_idx.by_key[key][2],
            "Only one version of a shared resource may be confirmed",
            "Withdraw or replace the other resource version", version=key.version,
            related_objects=sorted(active_resource_versions[key.id], key=object_key_order),
            reason="multiple_resource_versions",
        ))

    # Check D3 baseline_boundary on confirming candidates
    if candidates:
        b_eval = evaluate_boundary_v2(
            work,
            cur_idx,
            after_res,
            proposed_edge_purposes={},
            storage_exit_confirmed_nodes=set(),
            check_confirmed_only=False,
            confirming_keys=candidates,
        )
        for ck in sorted(b_eval.blocked_keys & candidates, key=object_key_order):
            candidates.remove(ck)
            matching_iss = [
                it for it in b_eval.issues
                if ck in it.related_objects or (it.object_type == ck.type and it.object_id == ck.id)
            ]
            rejected_confirm[ck].extend(
                matching_iss
                or [
                    issue_v2(
                        "BASELINE_CONFLICT",
                        ck.type,
                        ck.id,
                        cur_idx.by_key[ck][2],
                        "Confirmation violates baseline_boundary restriction",
                        "Switch scope.context and re-review under new baseline evidence",
                        purpose=getattr(ck, "purpose", None),
                        version=getattr(ck, "version", None),
                        related_objects=[ck],
                        reason="boundary_violation",
                    )
                ]
            )

    # Fixed-point precondition pruning on candidates
    already_effective = {
        k
        for k, (_, obj, path) in cur_idx.by_key.items()
        if obj.review_status == "confirmed"
        and not object_effective_issues_v2(k, obj, path, cur_idx, after_res, work.scope)
    }
    confirmed_pool = already_effective | candidates
    pruning = True
    while pruning:
        pruning = False
        for ck in sorted(candidates, key=object_key_order):
            pre_iss = _confirm_preconditions(ck, cur_idx, after_res, confirmed_pool, work)
            if pre_iss:
                candidates.remove(ck)
                confirmed_pool.remove(ck)
                rejected_confirm[ck].extend(pre_iss)
                pruning = True

    # Promote surviving candidates
    confirmed_keys = sorted(candidates, key=object_key_order)
    for ck in confirmed_keys:
        cur_idx.by_key[ck][1].review_status = "confirmed"

    rejected_confirm_keys = sorted(rejected_confirm.keys(), key=object_key_order)
    review_issues: list[IssueV2] = list(issues)
    for ck in rejected_confirm_keys:
        review_issues.extend(rejected_confirm[ck])

    # R06: Attach impact witnesses for propagated demotions / scope contractions in review_result.issues
    direct_causes = sorted(directly_changed & (set(orig_idx.by_key.keys()) | set(cur_idx.by_key.keys())), key=object_key_order)
    propagated_demoted = [k for k in demoted_keys if k not in directly_changed]
    for dk in propagated_demoted:
        if dk not in cur_idx.by_key:
            continue
        witness_edges = [dk.id] if dk.type in ("edge", "purpose_permission") else []
        if dk.type == "production_relation":
            witness_edges = [cur_idx.production_relations[dk.id][1].edge_id]
        review_issues.append(
            issue_v2(
                "REVIEW_REQUIRED",
                dk.type,
                dk.id,
                cur_idx.by_key[dk][2],
                f"Object {dk!s} was demoted due to upstream/dependency change",
                "Re-verify and confirm after stabilizing upstream dependencies",
                severity="review",
                purpose=getattr(dk, "purpose", None),
                version=getattr(dk, "version", None),
                related_objects=[dk, *direct_causes[:8]],
                witness_edge_ids=witness_edges,
                reason="dependency_demoted",
            )
        )

    # Update device snapshot and capture any newly confirmed hard limits into baseline_boundary
    work.device_sha256 = snapshot.sha256
    work.device_index = list(snapshot.rows)
    work.baseline_boundary = capture_boundary_from_model(work, cur_idx, after_res)

    # Compute permit_after snapshot
    after_val = validate_model_v2(work, snapshot, operation="preview")
    permit_after = list(after_val.permits)

    review_result = ReviewResult(
        confirmed_keys=confirmed_keys,
        rejected_confirm_keys=rejected_confirm_keys,
        demoted_keys=demoted_keys,
        removed_scope_only_keys=removed_scope_only_keys,
        permit_before=permit_before,
        permit_after=permit_after,
        issues=sorted_issues_v2(review_issues),
    )

    # Build affected_ids and object_changes summary (grouped by object type)
    affected_by_type: dict[str, set[str]] = defaultdict(set)
    for k in reset:
        affected_by_type[k.type].add(k.id)
    for k in removed_scope_only_keys:
        affected_by_type[k.type].add(k.id)
    affected = {t: tuple(sorted(ids)) for t, ids in sorted(affected_by_type.items())}

    object_changes: list[ObjectChange] = []
    for k in sorted(all_keys, key=object_key_order):
        old_entry = orig_idx.by_key.get(k)
        new_entry = cur_idx.by_key.get(k)
        old_d = old_entry[1].model_dump(mode="python") if old_entry else None
        new_d = new_entry[1].model_dump(mode="python") if new_entry else None
        if k.type == "mapping":
            if old_d is not None:
                old_d["resolved_keys"] = [dk.model_dump() for dk in before_res.mapping_keys[k.id]]
            if new_d is not None:
                new_d["resolved_keys"] = [dk.model_dump() for dk in after_res.mapping_keys[k.id]]
        if old_d != new_d or k in removed_scope_only_keys:
            object_changes.append(ObjectChange(k.type, k.id, old_d, new_d, key=k))

    # Determine whether anything in the persisted draft actually changed (used for pure-confirm zero-success check)
    orig_comparable = original.model_dump(mode="python")
    work_comparable = work.model_dump(mode="python")
    orig_comparable.pop("updated_at", None)
    work_comparable.pop("updated_at", None)
    has_draft_changes = orig_comparable != work_comparable

    return DeviceComparisonV2(
        previous_sha256=original.device_sha256,
        current_sha256=snapshot.sha256,
        device_changes=tuple(changed_devices),
        index_order_changed=order_changed,
        affected_ids=affected,
        affected_exclusions=tuple(sorted(affected_exclusions, key=key_order)),
        working_copy=work,
        object_changes=tuple(object_changes),
        issues=tuple(sorted_issues_v2(review_issues)),
        scope_changed=(original.scope != work.scope),
        review_result=review_result,
        has_draft_changes=has_draft_changes,
        affected_keys=tuple(sorted(set(reset) | set(removed_scope_only_keys), key=object_key_order)),
    )


def compare_devices_v2(original: DraftV2, snapshot: DeviceSnapshot) -> DeviceComparisonV2:
    """Prepare a working copy and report changes without mutating the persisted 2.0 draft."""
    return reconcile_draft_v2(original, original, snapshot)
