"""D3 baseline_boundary capture, merge, bypass detection, channel distinction and replacement vouchers."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass

from .mappings import MappingResolution
from .model import DeviceKey, key_order, pointer
from .model_v2 import (
    BaselineBoundary,
    BoundaryEntry,
    BoundaryIdentity,
    BoundaryReplacement,
    CapabilityBoundaryLimit,
    ChannelIdentity,
    DraftV2,
    IssueV2,
    ObjectKey,
    PURPOSES,
    PlainObjectKey,
    Purpose,
    PurposePermissionKey,
    PvcOvenModeBoundaryLimit,
    ReleaseV2,
    ResourceBoundaryLimit,
    RoleBoundaryLimit,
    RouteBoundaryLimit,
    RouteLimitValue,
    RuleApplicabilityBoundaryLimit,
    RuleBoundaryLimit,
    StoppedSprayBoundaryLimit,
    VersionedObjectKey,
    issue_v2,
    normalize_object_key,
    object_key_order,
    scope_all_keys,
)
from .structure_v2 import IndexV2


def _entry_key(entry: BoundaryEntry) -> tuple:
    subj = normalize_object_key(entry.subject)
    lim = entry.limit
    purpose = lim.value.purpose if lim.kind == "route" else None
    identity = (object_key_order(subj), lim.kind, lim.context, lim.as_of, purpose or "")
    if lim.kind == "rule_applicability":
        ref = lim.value.rule_ref
        return (*identity, object_key_order(normalize_object_key(lim.value.target)),
                (ref.id, ref.version) if ref else ("", 0))
    return identity


def _replacement_key(rep: BoundaryReplacement) -> tuple:
    return (
        rep.context,
        rep.as_of,
        rep.revision,
        object_key_order(normalize_object_key(rep.key)),
        rep.purpose or "",
    )


def _sorted_keys(keys: list[DeviceKey] | tuple[DeviceKey, ...]) -> list[DeviceKey]:
    return sorted(set(keys), key=key_order)


def _merge_entry(base: BoundaryEntry, incoming: BoundaryEntry) -> BoundaryEntry:
    succ = sorted(
        {normalize_object_key(k) for k in (*base.successor_keys, *incoming.successor_keys)},
        key=object_key_order,
    )
    rep_map = {_replacement_key(r): r for r in base.replacements}
    for r in incoming.replacements:
        rep_map.setdefault(_replacement_key(r), r)
    reps = sorted(
        rep_map.values(),
        key=lambda r: (r.revision, r.context, object_key_order(r.key), r.purpose or ""),
    )
    ev = list(base.evidence) if base.evidence else list(incoming.evidence)
    return base.model_copy(update={"successor_keys": succ, "replacements": reps, "evidence": ev})


def merge_boundaries(
    boundaries: list[BaselineBoundary],
    *,
    context: str,
    as_of: str,
    source_revision: int | None,
    verification: str = "verified",
) -> BaselineBoundary:
    """Merge boundary records in revision order without dropping historical limits or vouchers."""
    merged: dict[tuple, BoundaryEntry] = {}
    for b in boundaries:
        for entry in b.entries:
            ek = _entry_key(entry)
            if ek in merged:
                merged[ek] = _merge_entry(merged[ek], entry)
            else:
                merged[ek] = entry.model_copy(deep=True)
    entries = sorted(merged.values(), key=_entry_key)
    return BaselineBoundary(
        context=context,
        as_of=as_of,
        source_revision=source_revision,
        verification=verification,  # type: ignore[arg-type]
        entries=entries,
    )


def _empty_identity(
    *,
    node_id: str | None = None,
    device_keys: list[DeviceKey] | None = None,
    from_id: str | None = None,
    to_id: str | None = None,
    from_device_keys: list[DeviceKey] | None = None,
    to_device_keys: list[DeviceKey] | None = None,
    channel_identity: ChannelIdentity | None = None,
) -> BoundaryIdentity:
    return BoundaryIdentity(
        node_id=node_id,
        device_keys=device_keys or [],
        from_id=from_id,
        to_id=to_id,
        from_device_keys=from_device_keys or [],
        to_device_keys=to_device_keys or [],
        channel_identity=channel_identity.model_copy(deep=True) if channel_identity is not None else None,
    )


def capture_boundary_from_model(
    model: DraftV2 | ReleaseV2,
    idx: IndexV2,
    resolution: MappingResolution | None,
    *,
    evidence_revision: int | None = None,
) -> BaselineBoundary:
    """Capture limits, with a new source only if the evidence is already stored."""
    node_keys = resolution.node_keys if resolution is not None else {}
    captured: list[BoundaryEntry] = []

    def _eff_ctx(obj) -> str:
        return obj.context or model.scope.context

    def _eff_date(obj) -> str:
        return obj.effective_from or model.scope.as_of

    # 1. Confirmed blocked edges
    for edge in model.edges:
        if edge.review_status == "confirmed" and edge.route_status == "blocked":
            captured.append(
                BoundaryEntry(
                    subject=PlainObjectKey(type="edge", id=edge.edge_id),
                    identity=_empty_identity(
                        from_id=edge.from_id,
                        to_id=edge.to_id,
                        from_device_keys=_sorted_keys(node_keys.get(edge.from_id, ())),
                        to_device_keys=_sorted_keys(node_keys.get(edge.to_id, ())),
                        channel_identity=edge.channel_identity,
                    ),
                    limit=RouteBoundaryLimit(
                        kind="route",
                        context=_eff_ctx(edge),
                        as_of=_eff_date(edge),
                        value=RouteLimitValue(route_status="blocked", purpose=None),
                    ),
                    evidence=list(edge.evidence),
                    successor_keys=[],
                    replacements=[],
                )
            )

    # 2. Confirmed blocked purpose_permissions
    for pp in model.purpose_permissions:
        if pp.review_status == "confirmed" and pp.route_status == "blocked" and pp.edge_id in idx.edges:
            edge = idx.edges[pp.edge_id][1]
            captured.append(
                BoundaryEntry(
                    subject=PurposePermissionKey(
                        type="purpose_permission", id=pp.edge_id, purpose=pp.purpose
                    ),
                    identity=_empty_identity(
                        from_id=edge.from_id,
                        to_id=edge.to_id,
                        from_device_keys=_sorted_keys(node_keys.get(edge.from_id, ())),
                        to_device_keys=_sorted_keys(node_keys.get(edge.to_id, ())),
                        channel_identity=edge.channel_identity,
                    ),
                    limit=RouteBoundaryLimit(
                        kind="route",
                        context=_eff_ctx(pp),
                        as_of=_eff_date(pp),
                        value=RouteLimitValue(route_status="blocked", purpose=pp.purpose),
                    ),
                    evidence=list(pp.evidence),
                    successor_keys=[],
                    replacements=[],
                )
            )

    # 3. Confirmed stopped spray booths
    for nid in model.baseline.stopped_spray_ids:
        if nid in idx.nodes:
            node = idx.nodes[nid][1]
            if node.review_status == "confirmed":
                captured.append(
                    BoundaryEntry(
                        subject=PlainObjectKey(type="node", id=nid),
                        identity=_empty_identity(
                            node_id=nid,
                            device_keys=_sorted_keys(node_keys.get(nid, ())),
                        ),
                        limit=StoppedSprayBoundaryLimit(
                            kind="stopped_spray",
                            context=_eff_ctx(node),
                            as_of=_eff_date(node),
                            value=True,
                        ),
                        evidence=list(node.evidence),
                        successor_keys=[],
                        replacements=[],
                    )
                )

    # 4. Confirmed PVC C/D oven modes
    for mode in model.pvc_oven_modes:
        if mode.review_status == "confirmed" and mode.configuration in ("C", "D"):
            captured.append(
                BoundaryEntry(
                    subject=PlainObjectKey(type="pvc_oven_mode", id=mode.node_id),
                    identity=_empty_identity(
                        node_id=mode.node_id,
                        device_keys=_sorted_keys(node_keys.get(mode.node_id, ())),
                    ),
                    limit=PvcOvenModeBoundaryLimit(
                        kind="pvc_oven_mode",
                        context=_eff_ctx(mode),
                        as_of=_eff_date(mode),
                        value=mode.model_copy(deep=True),
                    ),
                    evidence=list(mode.evidence),
                    successor_keys=[],
                    replacements=[],
                )
            )

    # 5. All confirmed capabilities (tracks trusted spray facilities + confirmed operation/step_codes upper bounds)
    for cap in model.capabilities:
        if cap.review_status == "confirmed":
            captured.append(
                BoundaryEntry(
                    subject=PlainObjectKey(type="capability", id=cap.capability_id),
                    identity=_empty_identity(
                        node_id=cap.node_id,
                        device_keys=_sorted_keys(node_keys.get(cap.node_id, ())),
                    ),
                    limit=CapabilityBoundaryLimit(
                        kind="capability",
                        context=_eff_ctx(cap),
                        as_of=_eff_date(cap),
                        value=cap.model_copy(deep=True),
                    ),
                    evidence=list(cap.evidence),
                    successor_keys=[],
                    replacements=[],
                )
            )

    # 6. Confirmed baseline roles
    for role in model.baseline_roles:
        if role.review_status == "confirmed":
            captured.append(
                BoundaryEntry(
                    subject=PlainObjectKey(type="baseline_role", id=role.role_id),
                    identity=_empty_identity(
                        node_id=role.node_id,
                        device_keys=_sorted_keys(node_keys.get(role.node_id, ())),
                    ),
                    limit=RoleBoundaryLimit(
                        kind="role",
                        context=_eff_ctx(role),
                        as_of=_eff_date(role),
                        value=role.model_copy(deep=True),
                    ),
                    evidence=list(role.evidence),
                    successor_keys=[],
                    replacements=[],
                )
            )

    # 7. Confirmed resources (tracks metering, targets & position bounds)
    for res in model.resources:
        if res.review_status == "confirmed":
            m_node = res.metering.node_id if res.metering is not None else None
            captured.append(
                BoundaryEntry(
                    subject=VersionedObjectKey(type="resource", id=res.resource_id, version=res.version),
                    identity=_empty_identity(
                        node_id=m_node,
                        device_keys=_sorted_keys(node_keys.get(m_node, ())) if m_node else [],
                    ),
                    limit=ResourceBoundaryLimit(
                        kind="resource",
                        context=_eff_ctx(res),
                        as_of=_eff_date(res),
                        value=res.model_copy(deep=True),
                    ),
                    evidence=list(res.evidence),
                    successor_keys=[],
                    replacements=[],
                )
            )

    # 8. Confirmed restrictive rules (set allow_list/deny_list & condition rules)
    for rule in model.rules:
        if rule.review_status == "confirmed":
            captured.append(
                BoundaryEntry(
                    subject=VersionedObjectKey(type="rule", id=rule.rule_id, version=rule.version),
                    identity=_empty_identity(),
                    limit=RuleBoundaryLimit(
                        kind="rule",
                        context=_eff_ctx(rule),
                        as_of=_eff_date(rule),
                        value=rule.model_copy(deep=True),
                    ),
                    evidence=list(rule.evidence),
                    successor_keys=[],
                    replacements=[],
                )
            )

    # 9. Confirmed non-pending rule_applicability
    for ra in model.rule_applicability:
        if ra.review_status == "confirmed" and ra.status != "pending":
            t_node: str | None = None
            tk = normalize_object_key(ra.target)
            if tk.type == "capability" and tk.id in idx.capabilities:
                t_node = idx.capabilities[tk.id][1].node_id
            elif tk.type == "pvc_oven_mode":
                t_node = tk.id
            elif tk.type == "baseline_role" and tk.id in idx.baseline_roles:
                t_node = idx.baseline_roles[tk.id][1].node_id
            captured.append(
                BoundaryEntry(
                    subject=PlainObjectKey(type="rule_applicability", id=ra.applicability_id),
                    identity=_empty_identity(
                        node_id=t_node,
                        device_keys=_sorted_keys(node_keys.get(t_node, ())) if t_node else [],
                    ),
                    limit=RuleApplicabilityBoundaryLimit(
                        kind="rule_applicability",
                        context=_eff_ctx(ra),
                        as_of=_eff_date(ra),
                        value=ra.model_copy(deep=True),
                    ),
                    evidence=list(ra.evidence),
                    successor_keys=[],
                    replacements=[],
                )
            )

    prior = model.baseline_boundary
    unresolved = prior.verification == "review_required"
    merged = merge_boundaries(
        [prior, prior.model_copy(update={"entries": captured})],
        context=prior.context if unresolved else model.scope.context,
        as_of=prior.as_of if unresolved else model.scope.as_of,
        source_revision=prior.source_revision,
        verification=prior.verification,
    )
    if evidence_revision is not None and not unresolved:
        # A previously stored release may predate source tracking for its own vouchers.
        own_vouchers = isinstance(model, ReleaseV2) and any(
            voucher.revision == evidence_revision
            for entry in prior.entries for voucher in entry.replacements
        )
        if own_vouchers or merged.entries != sorted(prior.entries, key=_entry_key):
            merged.source_revision = max(prior.source_revision or 0, evidence_revision)
    return merged


def _has_voucher(entry: BoundaryEntry, context: str, target_key: ObjectKey, purpose: Purpose | None) -> bool:
    norm = normalize_object_key(target_key)
    for rep in entry.replacements:
        if rep.context != context:
            continue
        rep_key = normalize_object_key(rep.key)
        key_matches = rep_key == norm or (
            rep_key.type == "edge" and norm.type == "purpose_permission" and rep_key.id == norm.id
        )
        if not key_matches:
            continue
        if rep.purpose is None or purpose is None or rep.purpose == purpose:
            return True
    return False


def _has_any_voucher_for_context(entry: BoundaryEntry, context: str, purpose: Purpose | None = None) -> bool:
    for rep in entry.replacements:
        if rep.context != context:
            continue
        if rep.purpose is None or purpose is None or rep.purpose == purpose:
            return True
    return False


def _match_nodes(
    idx: IndexV2,
    node_keys: dict[str, tuple[DeviceKey, ...]],
    orig_node_id: str | None,
    orig_device_keys: list[DeviceKey],
) -> set[str]:
    matched: set[str] = set()
    if orig_node_id and orig_node_id in idx.nodes:
        matched.add(orig_node_id)
    orig_set = set(orig_device_keys)
    if orig_set:
        for nid, keys in node_keys.items():
            if orig_set.intersection(keys):
                matched.add(nid)
    return matched


def _channels_indistinguishable(ci1: ChannelIdentity, ci2: ChannelIdentity) -> bool:
    """Return True if two ChannelIdentity declarations fail to prove distinct physical channels (§2.2 & R02)."""
    if ci1.channel_id == ci2.channel_id:
        return True
    s1, s2 = list(ci1.station_sequence), list(ci2.station_sequence)
    if s1 and s2:
        # Identical or overlapping physical station sequences do not distinguish independent channels
        if s1 == s2 or bool(set(s1) & set(s2)):
            return True
        return False
    # Without distinguishing station sequences on both sides, identical evidence tuple cannot claim independence
    ev1 = (ci1.evidence.source, ci1.evidence.version_or_date, ci1.evidence.locator)
    ev2 = (ci2.evidence.source, ci2.evidence.version_or_date, ci2.evidence.locator)
    return ev1 == ev2


def parallel_channel_evidence_issues(
    model: DraftV2 | ReleaseV2,
    idx: IndexV2,
    *,
    active_edge_ids: set[str],
) -> list[IssueV2]:
    """Validate that parallel directed edges carry distinct physical channel_identity evidence (§2.2 & R02)."""
    issues: list[IssueV2] = []
    by_pair: dict[tuple[str, str], list] = defaultdict(list)
    for e in sorted(model.edges, key=lambda x: x.edge_id):
        by_pair[(e.from_id, e.to_id)].append(e)

    for pair, group in sorted(by_pair.items()):
        if len(group) <= 1:
            continue
        for edge in group:
            if edge.edge_id not in active_edge_ids:
                continue
            if edge.route_status not in ("allowed", "purpose_restricted"):
                continue
            ek = PlainObjectKey(type="edge", id=edge.edge_id)
            epath = idx.by_key[ek][2]
            if edge.channel_identity is None:
                issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "edge",
                        edge.edge_id,
                        f"{epath}/channel_identity",
                        "Parallel directed edge requires physical channel_identity evidence",
                        "Provide channel_identity distinguishing the physical path",
                        related_objects=[ek],
                        witness_edge_ids=[edge.edge_id],
                        reason="parallel_edge_channel_evidence_missing",
                    )
                )
                continue
            dup_others = [
                other
                for other in group
                if other.edge_id != edge.edge_id
                and other.channel_identity is not None
                and _channels_indistinguishable(edge.channel_identity, other.channel_identity)
            ]
            if dup_others:
                issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "edge",
                        edge.edge_id,
                        f"{epath}/channel_identity",
                        f"Parallel edge {edge.edge_id!r} shares indistinguishable channel_identity with {[o.edge_id for o in dup_others]!r}",
                        "Provide distinct physical channel_id, station_sequence or independent path evidence for parallel edges",
                        related_objects=[ek, *(PlainObjectKey(type="edge", id=o.edge_id) for o in dup_others)],
                        witness_edge_ids=[edge.edge_id, *(o.edge_id for o in dup_others)],
                        reason="parallel_edge_channel_evidence_duplicate",
                    )
                )
    return issues


def _classify_corridor_edge(
    edge: object,
    orig_eid: str,
    orig_ci: ChannelIdentity | None,
    orig_still_blocked: bool,
    successor_keys: list[ObjectKey],
) -> str:
    """Classify a single corridor edge against an original blocked route as 'same', 'independent', or 'ambiguous'."""
    succ_eids = {k.id for k in successor_keys if k.type in ("edge", "purpose_permission")}
    if edge.edge_id == orig_eid or edge.edge_id in succ_eids:  # type: ignore[attr-defined]
        return "same"
    ci = edge.channel_identity  # type: ignore[attr-defined]
    if orig_ci is not None:
        if ci is None:
            return "ambiguous"
        if ci.channel_id == orig_ci.channel_id:
            return "same"
        if orig_ci.station_sequence and ci.station_sequence and (
            ci.station_sequence == orig_ci.station_sequence
            or bool(set(ci.station_sequence) & set(orig_ci.station_sequence))
        ):
            return "same"
        distinct_stations = bool(ci.station_sequence) and ci.station_sequence != orig_ci.station_sequence
        distinct_evidence = (
            ci.evidence.locator != orig_ci.evidence.locator
            or ci.evidence.source != orig_ci.evidence.source
            or ci.evidence.version_or_date != orig_ci.evidence.version_or_date
        )
        if ci.channel_id != orig_ci.channel_id and (distinct_stations or distinct_evidence):
            return "independent"
        return "ambiguous"
    # Original had no channel_identity (e.g. upgraded from 1.0)
    if orig_still_blocked and ci is not None and (ci.station_sequence or ci.evidence.locator.strip()):
        return "independent"
    return "ambiguous"


def _find_simple_path_through_edge(
    corridor_edges: list,
    from_nodes: set[str],
    to_nodes: set[str],
    target_edge: object,
    *,
    max_expansions: int = 4096,
) -> tuple[list[str] | None, bool]:
    """Find a deterministic shortest simple path from `from_nodes` to `to_nodes` traversing `target_edge`.

    Returns `(edge_ids, truncated)`:
    - `(edge_ids, False)` when a simple path through `target_edge` is found.
    - `(None, False)` when proved no simple path exists through `target_edge`.
    - `(None, True)` when search budget exhausted without proving absence (caller treats conservatively).
    """
    out_adj: dict[str, list] = defaultdict(list)
    for e in sorted(corridor_edges, key=lambda x: x.edge_id):
        out_adj[e.from_id].append(e)

    # Fast path: build shortest prefix from_nodes -> target_edge.from_id and shortest suffix target_edge.to_id -> to_nodes
    def _shortest_path(starts: set[str], goals: set[str], forbidden_nodes: set[str]) -> tuple[list[str], set[str]] | None:
        if starts & goals:
            return [], set(starts & goals)
        q: deque[tuple[str, tuple[str, ...], frozenset[str]]] = deque()
        seen: set[str] = set()
        for s in sorted(starts - forbidden_nodes):
            q.append((s, (), frozenset({s})))
            seen.add(s)
        while q:
            u, epath, vnodes = q.popleft()
            for e in out_adj.get(u, ()):
                v = e.to_id
                if v in forbidden_nodes or v in seen:
                    continue
                npath = (*epath, e.edge_id)
                nv = vnodes | {v}
                if v in goals:
                    return list(npath), set(nv)
                seen.add(v)
                q.append((v, npath, nv))
        return None

    t_from = target_edge.from_id  # type: ignore[attr-defined]
    t_to = target_edge.to_id  # type: ignore[attr-defined]
    t_eid = target_edge.edge_id  # type: ignore[attr-defined]
    if t_from == t_to:
        return None, False

    pre = _shortest_path(from_nodes, {t_from}, {t_to})
    if pre is not None:
        pre_eids, pre_nodes = pre
        suf = _shortest_path({t_to}, to_nodes, pre_nodes)
        if suf is not None:
            suf_eids, _ = suf
            return [*pre_eids, t_eid, *suf_eids], False

    # Fallback: exact bounded BFS over simple paths with hit_target flag
    queue: deque[tuple[str, bool, tuple[str, ...], frozenset[str]]] = deque()
    for s in sorted(from_nodes):
        queue.append((s, False, (), frozenset({s})))
    expansions = 0
    while queue:
        if expansions >= max_expansions:
            return None, True
        expansions += 1
        u, hit, epath, visited = queue.popleft()
        for e in out_adj.get(u, ()):
            v = e.to_id
            if v in visited:
                continue
            nhit = hit or (e.edge_id == t_eid)
            npath = (*epath, e.edge_id)
            if v in to_nodes and nhit:
                return list(npath), False
            queue.append((v, nhit, npath, visited | {v}))
    return None, False


def _rule_is_restrictive(rule: object) -> bool:
    if rule.kind == "condition":  # type: ignore[attr-defined]
        return True
    return rule.definition.declaration != "all_allowed_confirmed"  # type: ignore[attr-defined]


def _set_rule_domains(definition):
    """Each domain is a finite set, or the complement of a finite set."""
    codes = set(definition.codes)
    if definition.declaration == "allow_list":
        return (False, codes), (definition.complete and definition.unlisted_denied,
                                codes if definition.complete and definition.unlisted_denied else set())
    if definition.declaration == "deny_list":
        covered = set(definition.coverage.codes) if definition.coverage is not None else set()
        return (False, covered - codes), (False, codes)
    return (definition.declaration == "all_allowed_confirmed", set()), (False, set())


def _domain_is_subset(inner, outer):
    inner_complement, inner_codes = inner
    outer_complement, outer_codes = outer
    if inner_complement:
        return outer_complement and outer_codes <= inner_codes
    if outer_complement:
        return inner_codes.isdisjoint(outer_codes)
    return inner_codes <= outer_codes


def _rule_expanded(orig_rule: object, cur_rule: object, *, current_admission: bool = True) -> bool:
    """Return True if `cur_rule` widens/relaxes permissions relative to `orig_rule`."""
    if cur_rule.kind != orig_rule.kind:  # type: ignore[attr-defined]
        return True
    if orig_rule.kind == "condition":  # type: ignore[attr-defined]
        d1, d2 = orig_rule.definition, cur_rule.definition  # type: ignore[attr-defined]
        return (
            d1.condition_key != d2.condition_key
            or d1.statement != d2.statement
            or not (set(d1.required_inputs) <= set(d2.required_inputs))
        )
    d1, d2 = orig_rule.definition, cur_rule.definition  # type: ignore[attr-defined]
    if d1.dimension != d2.dimension:
        return True
    if current_admission:
        old_allowed, old_denied = _set_rule_domains(d1)
        new_allowed, new_denied = _set_rule_domains(d2)
        return not (
            _domain_is_subset(new_allowed, old_allowed)
            and _domain_is_subset(old_denied, new_denied)
        )
    if d1.declaration == "all_allowed_confirmed":
        return False
    if d2.declaration == "all_allowed_confirmed":
        return True
    c1, c2 = set(d1.codes), set(d2.codes)
    if d1.declaration == "allow_list":
        if d2.declaration == "allow_list":
            if bool(c2 - c1):
                return True
            if d1.unlisted_denied and not d2.unlisted_denied:
                return True
            if d1.complete and not d2.complete:
                return True
            return False
        # Legacy allow_list -> deny_list comparison.
        return True
    if d1.declaration == "deny_list":
        if d2.declaration == "deny_list":
            # Removing a previously denied code is an expansion
            if bool(c1 - c2):
                return True
            # Expanding coverage domain beyond original confirmed coverage widens complement allowance
            if d1.coverage is not None and d2.coverage is not None:
                if bool(set(d2.coverage.codes) - set(d1.coverage.codes)):
                    return True
            elif d1.coverage is None and d2.coverage is not None:
                return True
            return False
        if d2.declaration == "allow_list":
            # Allowing any previously denied code, or non-strict allow_list
            if bool(c1 & c2) or not d2.unlisted_denied:
                return True
            return False
    return False


@dataclass
class BoundaryEvalResult:
    issues: list[IssueV2]
    replacements: list[tuple[int, BoundaryReplacement]]
    blocked_keys: set[ObjectKey]


def evaluate_boundary_v2(
    model: DraftV2 | ReleaseV2,
    idx: IndexV2,
    resolution: MappingResolution | None,
    *,
    proposed_edge_purposes: dict[str, set[Purpose]],
    storage_exit_confirmed_nodes: set[str],
    check_confirmed_only: bool = True,
    confirming_keys: set[ObjectKey] | None = None,
    current_admission: bool = True,
) -> BoundaryEvalResult:
    """Evaluate D3 baseline_boundary rules across all §4.3 boundary kinds."""
    issues: list[IssueV2] = []
    replacements: list[tuple[int, BoundaryReplacement]] = []
    blocked_keys: set[ObjectKey] = set()

    boundary = model.baseline_boundary
    current_ctx = model.scope.context
    current_as_of = model.scope.as_of
    node_keys = resolution.node_keys if resolution is not None else {}
    confirming = confirming_keys or set()
    selected = scope_all_keys(model.scope) if model.scope.purpose == "confirmed" else set()

    # Index historical rule snapshots from boundary entries for rule_applicability comparisons
    historical_rules: dict[tuple[str, int], object] = {}
    for entry in boundary.entries:
        if entry.limit.kind == "rule":
            r = entry.limit.value
            historical_rules[(r.rule_id, r.version)] = r

    # Active keys = keys in confirmed scope or proposed edges/purposes or confirming batch
    active_keys: set[ObjectKey] = set(selected) | set(confirming)
    for eid, purps in proposed_edge_purposes.items():
        active_keys.add(PlainObjectKey(type="edge", id=eid))
        for p in purps:
            active_keys.add(PurposePermissionKey(type="purpose_permission", id=eid, purpose=p))
    active_resources = {}
    for key in sorted(active_keys, key=object_key_order):
        if key.type == "resource" and (key.id, key.version) in idx.resources:
            active_resources[key.id] = key

    # 0. Unverified baseline boundary (recovery/rebuild where latest baseline was unprovable)
    if boundary.verification == "review_required" and current_ctx == boundary.context:
        for eid, purposes in sorted(proposed_edge_purposes.items()):
            edge = idx.edges[eid][1]
            if edge.route_status == "allowed":
                ek = PlainObjectKey(type="edge", id=eid)
                blocked_keys.add(ek)
                issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "edge",
                        eid,
                        "/baseline_boundary/verification",
                        "Baseline boundary is unverified; re-verify or switch context before permitting edge",
                        "Provide current baseline evidence or switch scope.context to re-review",
                        related_objects=[ek],
                        witness_edge_ids=[eid],
                        reason="boundary_unverified",
                    )
                )
            else:
                for p in sorted(purposes):
                    pk = PurposePermissionKey(type="purpose_permission", id=eid, purpose=p)
                    blocked_keys.add(pk)
                    issues.append(
                        issue_v2(
                            "REVIEW_REQUIRED",
                            "purpose_permission",
                            eid,
                            "/baseline_boundary/verification",
                            "Baseline boundary is unverified; re-verify or switch context before permitting purpose",
                            "Provide current baseline evidence or switch scope.context to re-review",
                            purpose=p,
                            related_objects=[pk],
                            witness_edge_ids=[eid],
                            reason="boundary_unverified",
                        )
                    )
        for ck in sorted(confirming, key=object_key_order):
            if ck.type == "edge" and ck.id in idx.edges and idx.edges[ck.id][1].route_status == "allowed":
                blocked_keys.add(ck)
                issues.append(
                    issue_v2(
                        "REVIEW_REQUIRED",
                        "edge",
                        ck.id,
                        "/baseline_boundary/verification",
                        "Cannot confirm allowed edge while baseline_boundary verification is review_required",
                        "Switch scope.context and re-review under the new baseline",
                        related_objects=[ck],
                        reason="boundary_unverified",
                    )
                )
            elif ck.type == "purpose_permission" and (ck.id, ck.purpose) in idx.purpose_permissions:
                if idx.purpose_permissions[(ck.id, ck.purpose)][1].route_status == "allowed":
                    blocked_keys.add(ck)
                    issues.append(
                        issue_v2(
                            "REVIEW_REQUIRED",
                            "purpose_permission",
                            ck.id,
                            "/baseline_boundary/verification",
                            "Cannot confirm allowed purpose while baseline_boundary verification is review_required",
                            "Switch scope.context and re-review under the new baseline",
                            purpose=ck.purpose,
                            related_objects=[ck],
                            reason="boundary_unverified",
                        )
                    )

    def _is_active_node(nid: str) -> bool:
        if not check_confirmed_only:
            return True
        if model.scope.purpose == "confirmed":
            return True
        return PlainObjectKey(type="node", id=nid) in confirming

    spray_cap_nodes = {
        cap.node_id for cap in model.capabilities if cap.kind == "operation" and cap.operation == "spray"
    }
    stopped_set = set(model.baseline.stopped_spray_ids)

    for entry_idx, entry in enumerate(boundary.entries):
        lim = entry.limit
        orig_ctx = lim.context
        subj = normalize_object_key(entry.subject)
        entry_path = pointer("baseline_boundary", "entries", entry_idx)

        # Case 1: stopped_spray
        if lim.kind == "stopped_spray":
            matched = _match_nodes(idx, node_keys, entry.identity.node_id, entry.identity.device_keys)
            if not matched:
                if (model.scope.purpose == "confirmed" or confirming) and not _has_any_voucher_for_context(entry, current_ctx):
                    if current_ctx == orig_ctx:
                        issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                "node",
                                entry.identity.node_id,
                                entry_path,
                                f"Stopped spray facility {entry.identity.node_id!r} was removed under the same context",
                                "Switch scope.context to replace a baseline stopped-spray restriction",
                                related_objects=[subj],
                                reason="boundary_stopped_spray_removed",
                            )
                        )
                continue
            for nid in sorted(matched):
                nk = PlainObjectKey(type="node", id=nid)
                if _has_voucher(entry, current_ctx, nk, None):
                    continue
                removed_from_stopped = nid not in stopped_set
                entering_prod_edges = sorted(
                    eid
                    for eid, purposes in proposed_edge_purposes.items()
                    if idx.edges[eid][1].to_id == nid and "production" in purposes
                )
                if removed_from_stopped or entering_prod_edges:
                    if not _is_active_node(nid) and not entering_prod_edges:
                        continue
                    if current_ctx == orig_ctx:
                        blocked_keys.add(nk)
                        for eid in entering_prod_edges:
                            blocked_keys.add(PlainObjectKey(type="edge", id=eid))
                            blocked_keys.add(PurposePermissionKey(type="purpose_permission", id=eid, purpose="production"))
                        issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                "node",
                                nid,
                                entry_path,
                                f"Cannot lift stopped_spray restriction on {nid!r} under baseline context {orig_ctx!r}",
                                "Switch scope.context and re-review under new baseline evidence",
                                related_objects=[subj, nk],
                                witness_edge_ids=entering_prod_edges,
                                reason="boundary_stopped_spray_expansion",
                            )
                        )
                    else:
                        node_obj = idx.nodes[nid][1]
                        if node_obj.review_status == "confirmed" and node_obj.context == current_ctx and model.scope.purpose == "confirmed":
                            replacements.append((
                                entry_idx,
                                BoundaryReplacement(
                                    context=current_ctx,
                                    as_of=current_as_of,
                                    revision=model.revision,
                                    key=nk,
                                    purpose=None,
                                ),
                            ))

        # Case 2: pvc_oven_mode (C or D)
        elif lim.kind == "pvc_oven_mode":
            orig_cfg = lim.value.configuration
            if orig_cfg not in ("C", "D"):
                continue
            matched = _match_nodes(idx, node_keys, entry.identity.node_id, entry.identity.device_keys)
            for nid in sorted(matched):
                mk = PlainObjectKey(type="pvc_oven_mode", id=nid)
                if _has_voucher(entry, current_ctx, mk, None):
                    continue
                mode_entry = idx.pvc_oven_modes.get(nid)
                cur_cfg = mode_entry[1].configuration if mode_entry is not None else None
                cfg_expanded = (
                    (orig_cfg == "D" and cur_cfg in ("C", "normal", None))
                    or (orig_cfg == "C" and cur_cfg in ("normal", None))
                )
                bad_edges = sorted(
                    eid
                    for eid, purposes in proposed_edge_purposes.items()
                    if idx.edges[eid][1].to_id == nid
                    and (orig_cfg == "D" or "production" in purposes)
                )
                if cfg_expanded or bad_edges:
                    if model.scope.purpose != "confirmed" and mk not in confirming and not bad_edges:
                        continue
                    if current_ctx == orig_ctx:
                        blocked_keys.add(mk)
                        for eid in bad_edges:
                            blocked_keys.add(PlainObjectKey(type="edge", id=eid))
                        issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                "pvc_oven_mode",
                                nid,
                                entry_path,
                                f"Cannot expand PVC oven {nid!r} from configuration {orig_cfg!r} under context {orig_ctx!r}",
                                "Switch scope.context and re-review under new baseline evidence",
                                related_objects=[subj, mk],
                                witness_edge_ids=bad_edges,
                                reason="boundary_pvc_oven_expansion",
                            )
                        )
                    else:
                        if (
                            mode_entry is not None
                            and mode_entry[1].review_status == "confirmed"
                            and mode_entry[1].context == current_ctx
                            and model.scope.purpose == "confirmed"
                        ):
                            replacements.append((
                                entry_idx,
                                BoundaryReplacement(
                                    context=current_ctx,
                                    as_of=current_as_of,
                                    revision=model.revision,
                                    key=mk,
                                    purpose=None,
                                ),
                            ))

        # Case 3: capability (trusted spray facility coverage AND confirmed capability step/operation upper bounds — R01)
        elif lim.kind == "capability":
            orig_cap = lim.value
            matched = _match_nodes(idx, node_keys, entry.identity.node_id, entry.identity.device_keys)

            # 3a. Trusted spray facility must not disappear from full-graph spray coverage without replacement
            if orig_cap.kind == "operation" and orig_cap.operation == "spray":
                if (model.scope.purpose == "confirmed" or confirming) and not (
                    _has_voucher(entry, current_ctx, subj, None)
                    or any(_has_voucher(entry, current_ctx, PlainObjectKey(type="node", id=nid), None) for nid in matched)
                ):
                    still_present = any(nid in spray_cap_nodes and nid in model.baseline.spray_ids for nid in matched)
                    if not still_present:
                        rel_objs: list[ObjectKey] = [subj] + [PlainObjectKey(type="node", id=n) for n in sorted(matched)]
                        issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                "capability",
                                entry.subject.id,
                                entry_path,
                                f"Trusted spray facility {entry.identity.node_id!r} capability/role is missing",
                                "Restore the spray capability and baseline.spray_ids entry or switch context with replacement evidence",
                                related_objects=rel_objs,
                                reason="boundary_spray_facility_missing",
                            )
                        )

            # 3b. Check capability expansion on matched node (e.g. adding 'blacktop' to confirmed 'main_color'!)
            cur_caps_on_matched = [
                cap
                for _, cap in idx.capabilities.values()
                if (cap.capability_id == orig_cap.capability_id)
                or (
                    cap.node_id in matched
                    and cap.kind == orig_cap.kind
                    and cap.operation == orig_cap.operation
                )
            ]
            orig_steps = set(orig_cap.step_codes)
            for cur_cap in sorted(cur_caps_on_matched, key=lambda c: c.capability_id):
                ck = PlainObjectKey(type="capability", id=cur_cap.capability_id)
                if ck not in active_keys:
                    continue
                if _has_voucher(entry, current_ctx, ck, None):
                    continue
                expanded = (
                    cur_cap.kind != orig_cap.kind
                    or cur_cap.operation != orig_cap.operation
                    or bool(set(cur_cap.step_codes) - orig_steps)
                )
                if not expanded:
                    continue
                if current_ctx == orig_ctx:
                    blocked_keys.add(ck)
                    issues.append(
                        issue_v2(
                            "BASELINE_CONFLICT",
                            "capability",
                            cur_cap.capability_id,
                            entry_path,
                            f"Cannot expand confirmed capability {cur_cap.capability_id!r} (step_codes {sorted(orig_steps)!r} -> {sorted(cur_cap.step_codes)!r}) under context {orig_ctx!r}",
                            "Switch scope.context and re-review under new baseline evidence",
                            related_objects=[subj, ck],
                            reason="boundary_capability_expansion",
                        )
                    )
                else:
                    if (
                        cur_cap.review_status == "confirmed"
                        and cur_cap.context == current_ctx
                        and model.scope.purpose == "confirmed"
                    ):
                        replacements.append((
                            entry_idx,
                            BoundaryReplacement(
                                context=current_ctx,
                                as_of=current_as_of,
                                revision=model.revision,
                                key=ck,
                                purpose=None,
                            ),
                        ))

        # Case 4: route (blocked whole-edge or blocked purpose_permission — R02 full reachability & same-ID split)
        elif lim.kind == "route" and lim.value.route_status == "blocked":
            limit_purpose = lim.value.purpose
            restricted_purposes: tuple[Purpose, ...] = (
                PURPOSES if limit_purpose is None else (limit_purpose,)
            )
            orig_eid = entry.subject.id
            from_nodes = _match_nodes(idx, node_keys, entry.identity.from_id, entry.identity.from_device_keys)
            to_nodes = _match_nodes(idx, node_keys, entry.identity.to_id, entry.identity.to_device_keys)

            orig_edge_entry = idx.edges.get(orig_eid)
            orig_exists_same_endpoints = (
                orig_edge_entry is not None
                and orig_edge_entry[1].from_id in from_nodes
                and orig_edge_entry[1].to_id in to_nodes
            )

            # 4a. Check direct original edge (only when endpoints still match!)
            if orig_exists_same_endpoints:
                orig_edge = orig_edge_entry[1]
                active_purposes = set(proposed_edge_purposes.get(orig_eid, set()))
                if PlainObjectKey(type="edge", id=orig_eid) in confirming and orig_edge.route_status == "allowed":
                    active_purposes.update(PURPOSES)
                for p in restricted_purposes:
                    ppk = PurposePermissionKey(type="purpose_permission", id=orig_eid, purpose=p)
                    if ppk in confirming and (orig_eid, p) in idx.purpose_permissions:
                        if idx.purpose_permissions[(orig_eid, p)][1].route_status == "allowed":
                            active_purposes.add(p)

                for p in restricted_purposes:
                    if p not in active_purposes:
                        continue
                    target_key: ObjectKey = (
                        PurposePermissionKey(type="purpose_permission", id=orig_eid, purpose=p)
                        if orig_edge.route_status == "purpose_restricted"
                        else PlainObjectKey(type="edge", id=orig_eid)
                    )
                    if _has_voucher(entry, current_ctx, target_key, p):
                        continue
                    if current_ctx == orig_ctx:
                        blocked_keys.add(target_key)
                        issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                target_key.type,
                                orig_eid,
                                entry_path,
                                f"Cannot expand blocked route {orig_eid!r} ({p}) under baseline context {orig_ctx!r}",
                                "Switch scope.context and re-review under new baseline evidence",
                                purpose=p if target_key.type == "purpose_permission" else None,
                                related_objects=[subj, target_key],
                                witness_edge_ids=[orig_eid],
                                reason="boundary_route_expansion",
                            )
                        )
                    else:
                        if limit_purpose is None and p == "storage":
                            if (
                                p in proposed_edge_purposes.get(orig_eid, set())
                                and model.scope.purpose == "confirmed"
                                and orig_edge.to_id not in storage_exit_confirmed_nodes
                            ):
                                blocked_keys.add(target_key)
                                issues.append(
                                    issue_v2(
                                        "BASELINE_CONFLICT",
                                        target_key.type,
                                        orig_eid,
                                        entry_path,
                                        f"Expanding previously blocked route {orig_eid!r} to storage requires a confirmed exit path",
                                        "Confirm a valid exit path before publishing expanded storage permission",
                                        purpose=p if target_key.type == "purpose_permission" else None,
                                        related_objects=[subj, target_key],
                                        witness_edge_ids=[orig_eid],
                                        reason="boundary_storage_exit_required",
                                    )
                                )
                                continue
                        obj_confirmed = (
                            (
                                target_key.type == "edge"
                                and orig_edge.review_status == "confirmed"
                                and orig_edge.context == current_ctx
                            )
                            or (
                                target_key.type == "purpose_permission"
                                and (orig_eid, p) in idx.purpose_permissions
                                and idx.purpose_permissions[(orig_eid, p)][1].review_status == "confirmed"
                                and idx.purpose_permissions[(orig_eid, p)][1].context == current_ctx
                            )
                        )
                        if obj_confirmed and model.scope.purpose == "confirmed":
                            replacements.append((
                                entry_idx,
                                BoundaryReplacement(
                                    context=current_ctx,
                                    as_of=current_as_of,
                                    revision=model.revision,
                                    key=target_key,
                                    purpose=p,
                                ),
                            ))

            # 4b. Per-purpose full corridor reachability (R02: includes same-ID splits & has NO silent 32-path cap!)
            if not proposed_edge_purposes and not confirming:
                continue
            if not from_nodes or not to_nodes:
                continue
            orig_still_blocked = orig_exists_same_endpoints and (
                orig_edge_entry[1].route_status == "blocked"
                or (
                    limit_purpose is not None
                    and orig_edge_entry[1].route_status == "purpose_restricted"
                    and (orig_eid, limit_purpose) in idx.purpose_permissions
                    and idx.purpose_permissions[(orig_eid, limit_purpose)][1].route_status == "blocked"
                )
            )
            # Only exclude orig_eid when it STILL spans the exact original (from_nodes -> to_nodes) handled in 4a!
            # If orig_eid was shortened/split (src -> mid), keep it in the corridor so [orig_eid, e2] is caught!
            exclude_eid = orig_eid if orig_exists_same_endpoints else None

            for p in restricted_purposes:
                active_edges_p = []
                edge_key_p: dict[str, ObjectKey] = {}
                for e in sorted(model.edges, key=lambda x: x.edge_id):
                    if exclude_eid is not None and e.edge_id == exclude_eid:
                        continue
                    e_purps = set(proposed_edge_purposes.get(e.edge_id, set()))
                    ek = PlainObjectKey(type="edge", id=e.edge_id)
                    ppk = PurposePermissionKey(type="purpose_permission", id=e.edge_id, purpose=p)
                    if ek in confirming and e.route_status == "allowed":
                        e_purps.add(p)
                    if ppk in confirming and (e.edge_id, p) in idx.purpose_permissions:
                        if idx.purpose_permissions[(e.edge_id, p)][1].route_status == "allowed":
                            e_purps.add(p)
                    if p in e_purps:
                        active_edges_p.append(e)
                        edge_key_p[e.edge_id] = ppk if e.route_status == "purpose_restricted" else ek

                if not active_edges_p:
                    continue

                # Forward ∩ backward reachability in active_edges_p (exact O(V+E))
                out_adj: dict[str, list[str]] = defaultdict(list)
                in_adj: dict[str, list[str]] = defaultdict(list)
                for e in active_edges_p:
                    out_adj[e.from_id].append(e.to_id)
                    in_adj[e.to_id].append(e.from_id)

                fwd_nodes: set[str] = set(from_nodes)
                q = deque(sorted(from_nodes))
                while q:
                    u = q.popleft()
                    for v in out_adj.get(u, ()):
                        if v not in fwd_nodes:
                            fwd_nodes.add(v)
                            q.append(v)

                bwd_nodes: set[str] = set(to_nodes)
                q = deque(sorted(to_nodes))
                while q:
                    v = q.popleft()
                    for u in in_adj.get(v, ()):
                        if u not in bwd_nodes:
                            bwd_nodes.add(u)
                            q.append(u)

                corridor_nodes = fwd_nodes & bwd_nodes
                if not corridor_nodes:
                    continue
                corridor_edges = [
                    e for e in active_edges_p
                    if e.from_id in corridor_nodes and e.to_id in corridor_nodes
                ]
                if not corridor_edges:
                    continue

                # Classify every corridor edge individually
                same_edges = []
                ambiguous_edges = []
                for e in corridor_edges:
                    cls = _classify_corridor_edge(
                        e,
                        orig_eid,
                        entry.identity.channel_identity,
                        orig_still_blocked,
                        entry.successor_keys,
                    )
                    if cls == "same":
                        same_edges.append(e)
                    elif cls == "ambiguous":
                        ambiguous_edges.append(e)

                # Check every 'same' corridor edge for a simple path from_nodes -> to_nodes
                seen_witness_paths: set[tuple[str, ...]] = set()
                for se in same_edges:
                    wpath, truncated = _find_simple_path_through_edge(
                        corridor_edges, from_nodes, to_nodes, se
                    )
                    if truncated:
                        pk = edge_key_p[se.edge_id]
                        blocked_keys.add(pk)
                        issues.append(
                            issue_v2(
                                "REVIEW_REQUIRED",
                                pk.type,
                                pk.id,
                                entry_path,
                                f"Corridor reachability through {se.edge_id!r} could not be exhaustively ruled out; conservative review required",
                                "Clarify physical channel identity or switch baseline context",
                                purpose=p if pk.type == "purpose_permission" else None,
                                related_objects=[subj, pk],
                                witness_edge_ids=[se.edge_id],
                                reason="boundary_corridor_unprovable",
                            )
                        )
                        continue
                    if wpath is None or tuple(wpath) in seen_witness_paths:
                        continue
                    seen_witness_paths.add(tuple(wpath))
                    path_keys = [edge_key_p[eid] for eid in wpath]
                    if all(_has_voucher(entry, current_ctx, pk, p) for pk in path_keys):
                        continue
                    if current_ctx == orig_ctx:
                        for pk in path_keys:
                            blocked_keys.add(pk)
                        issues.append(
                            issue_v2(
                                "BASELINE_CONFLICT",
                                path_keys[0].type,
                                path_keys[0].id,
                                entry_path,
                                f"Path {wpath!r} bypasses blocked baseline route {orig_eid!r} ({p}) under context {orig_ctx!r}",
                                "Switch scope.context and re-review under new baseline evidence",
                                purpose=p if path_keys[0].type == "purpose_permission" else None,
                                related_objects=[subj, *path_keys],
                                witness_edge_ids=wpath,
                                reason="boundary_bypass_proven",
                            )
                        )
                    else:
                        if limit_purpose is None and p == "storage":
                            final_to = idx.edges[wpath[-1]][1].to_id
                            path_proposed = all(p in proposed_edge_purposes.get(eid, set()) for eid in wpath)
                            if (
                                path_proposed
                                and model.scope.purpose == "confirmed"
                                and final_to not in storage_exit_confirmed_nodes
                            ):
                                for pk in path_keys:
                                    blocked_keys.add(pk)
                                issues.append(
                                    issue_v2(
                                        "BASELINE_CONFLICT",
                                        path_keys[0].type,
                                        path_keys[0].id,
                                        entry_path,
                                        f"Expanding replaced route {wpath!r} to storage requires a confirmed exit path",
                                        "Confirm a valid exit path before publishing expanded storage permission",
                                        purpose=p if path_keys[0].type == "purpose_permission" else None,
                                        related_objects=[subj, *path_keys],
                                        witness_edge_ids=wpath,
                                        reason="boundary_storage_exit_required",
                                    )
                                )
                                continue
                        if model.scope.purpose == "confirmed":
                            for pk in path_keys:
                                replacements.append((
                                    entry_idx,
                                    BoundaryReplacement(
                                        context=current_ctx,
                                        as_of=current_as_of,
                                        revision=model.revision,
                                        key=pk,
                                        purpose=p,
                                    ),
                                ))

                # Check every 'ambiguous' corridor edge (not already on a proven 'same' path)
                for ae in ambiguous_edges:
                    wpath, truncated = _find_simple_path_through_edge(
                        corridor_edges, from_nodes, to_nodes, ae
                    )
                    if truncated:
                        pk = edge_key_p[ae.edge_id]
                        blocked_keys.add(pk)
                        issues.append(
                            issue_v2(
                                "REVIEW_REQUIRED",
                                pk.type,
                                pk.id,
                                entry_path,
                                f"Corridor reachability through {ae.edge_id!r} could not be exhaustively ruled out; conservative review required",
                                "Provide physical channel_identity evidence distinguishing this channel or switch baseline context",
                                purpose=p if pk.type == "purpose_permission" else None,
                                related_objects=[subj, pk],
                                witness_edge_ids=[ae.edge_id],
                                reason="boundary_corridor_unprovable",
                            )
                        )
                        continue
                    if wpath is None or tuple(wpath) in seen_witness_paths:
                        continue
                    seen_witness_paths.add(tuple(wpath))
                    path_keys = [edge_key_p[eid] for eid in wpath]
                    if all(_has_voucher(entry, current_ctx, pk, p) for pk in path_keys):
                        continue
                    # If any edge on wpath is 'same', treat as 'same' (already caught above); otherwise 'ambiguous'
                    if any(
                        _classify_corridor_edge(
                            idx.edges[eid][1],
                            orig_eid,
                            entry.identity.channel_identity,
                            orig_still_blocked,
                            entry.successor_keys,
                        )
                        == "same"
                        for eid in wpath
                    ):
                        continue
                    for pk in path_keys:
                        blocked_keys.add(pk)
                    issues.append(
                        issue_v2(
                            "REVIEW_REQUIRED",
                            path_keys[0].type,
                            path_keys[0].id,
                            entry_path,
                            f"Candidate path {wpath!r} between restricted endpoints lacks channel evidence to distinguish from {orig_eid!r}",
                            "Provide physical channel_identity evidence distinguishing this channel or switch baseline context",
                            purpose=p if path_keys[0].type == "purpose_permission" else None,
                            related_objects=[subj, *path_keys],
                            witness_edge_ids=wpath,
                            reason="boundary_successor_ambiguous",
                        )
                    )

        # Case 5: role (confirmed baseline_role boundary — R01)
        elif lim.kind == "role":
            orig_role = lim.value
            rk = PlainObjectKey(type="baseline_role", id=orig_role.role_id)
            if _has_voucher(entry, current_ctx, rk, None):
                continue
            cur_role_entry = idx.baseline_roles.get(orig_role.role_id)
            if cur_role_entry is None:
                continue
            cur_role = cur_role_entry[1]
            if rk not in active_keys:
                continue
            matched = _match_nodes(idx, node_keys, entry.identity.node_id, entry.identity.device_keys)
            role_changed = (
                cur_role.kind != orig_role.kind
                or cur_role.node_id not in matched
                or cur_role.edge_id != orig_role.edge_id
                or cur_role.production_section_id != orig_role.production_section_id
                or (bool(orig_role.mapping_ids) and not (set(orig_role.mapping_ids) <= set(cur_role.mapping_ids)))
            )
            if not role_changed:
                continue
            if current_ctx == orig_ctx:
                blocked_keys.add(rk)
                issues.append(
                    issue_v2(
                        "BASELINE_CONFLICT",
                        "baseline_role",
                        cur_role.role_id,
                        entry_path,
                        f"Cannot modify confirmed baseline_role {cur_role.role_id!r} boundary under context {orig_ctx!r}",
                        "Switch scope.context and re-review under new baseline evidence",
                        related_objects=[subj, rk],
                        reason="boundary_role_expansion",
                    )
                )
            elif cur_role.review_status == "confirmed" and cur_role.context == current_ctx and model.scope.purpose == "confirmed":
                replacements.append((
                    entry_idx,
                    BoundaryReplacement(
                        context=current_ctx,
                        as_of=current_as_of,
                        revision=model.revision,
                        key=rk,
                        purpose=None,
                    ),
                ))

        # Case 6: resource (confirmed resource boundary — R01)
        elif lim.kind == "resource":
            orig_res = lim.value
            orig_targets = {normalize_object_key(t) for t in orig_res.targets}
            # Only check when this resource or any of its original targets is active
            active_orig_targets = sorted(orig_targets & active_keys, key=object_key_order)
            rk_orig = VersionedObjectKey(type="resource", id=orig_res.resource_id, version=orig_res.version)
            if rk_orig not in active_keys and not active_orig_targets and not (
                current_admission and orig_res.resource_id in active_resources
            ):
                continue
            if _has_voucher(entry, current_ctx, rk_orig, None):
                continue
            # Find matching current resource (same id+version or any active version with same resource_id)
            cur_res_candidates = [
                r
                for (rid, _), (_, r) in idx.resources.items()
                if rid == orig_res.resource_id
                and VersionedObjectKey(type="resource", id=r.resource_id, version=r.version) in active_keys
            ]
            if not cur_res_candidates and (orig_res.resource_id, orig_res.version) in idx.resources:
                cur_res_candidates = [idx.resources[(orig_res.resource_id, orig_res.version)][1]]

            expanded_res = False
            check_res_key: ObjectKey = rk_orig
            cur_res_obj = None
            if not cur_res_candidates:
                # Resource removed completely while original targets remain active!
                expanded_res = bool(active_orig_targets)
            else:
                cur_res_obj = sorted(cur_res_candidates, key=lambda r: r.version)[-1]
                check_res_key = VersionedObjectKey(
                    type="resource", id=cur_res_obj.resource_id, version=cur_res_obj.version
                )
                if _has_voucher(entry, current_ctx, check_res_key, None):
                    continue
                cur_targets = {normalize_object_key(t) for t in cur_res_obj.targets}
                # Dropped an active target, removed/altered metering, or widened position_mapping_ids
                dropped_active = [t for t in active_orig_targets if t not in cur_targets]
                metering_relaxed = (
                    orig_res.metering is not None
                    and (
                        cur_res_obj.metering is None
                        or cur_res_obj.metering.kind != orig_res.metering.kind
                        or cur_res_obj.metering.node_id != orig_res.metering.node_id
                        or not (set(orig_res.metering.edge_ids) <= set(cur_res_obj.metering.edge_ids))
                    )
                )
                positions_widened = bool(set(cur_res_obj.position_mapping_ids) - set(orig_res.position_mapping_ids))
                expanded_res = bool(dropped_active) or metering_relaxed or positions_widened

            if not expanded_res:
                continue
            if current_ctx == orig_ctx:
                blocked_keys.add(check_res_key)
                for t in active_orig_targets:
                    blocked_keys.add(t)
                issues.append(
                    issue_v2(
                        "BASELINE_CONFLICT",
                        "resource",
                        orig_res.resource_id,
                        entry_path,
                        f"Cannot relax or remove confirmed resource boundary {orig_res.resource_id!r} under context {orig_ctx!r}",
                        "Switch scope.context and re-review under new baseline evidence",
                        version=orig_res.version,
                        related_objects=[subj, check_res_key, *active_orig_targets],
                        reason="boundary_resource_expansion",
                    )
                )
            elif (
                cur_res_obj is not None
                and cur_res_obj.review_status == "confirmed"
                and cur_res_obj.context == current_ctx
                and model.scope.purpose == "confirmed"
            ):
                replacements.append((
                    entry_idx,
                    BoundaryReplacement(
                        context=current_ctx,
                        as_of=current_as_of,
                        revision=model.revision,
                        key=check_res_key,
                        purpose=None,
                    ),
                ))

        # Case 7: rule (confirmed restrictive rule boundary — R01)
        elif lim.kind == "rule":
            orig_rule = lim.value
            if not _rule_is_restrictive(orig_rule):
                continue
            rk_orig = VersionedObjectKey(type="rule", id=orig_rule.rule_id, version=orig_rule.version)
            # Check in-place modification of exact version OR newer version of same rule_id active in scope/confirming
            candidate_rules = [
                r
                for (rid, _), (_, r) in idx.rules.items()
                if rid == orig_rule.rule_id
                and VersionedObjectKey(type="rule", id=r.rule_id, version=r.version) in active_keys
            ]
            for cur_rule in sorted(candidate_rules, key=lambda r: r.version):
                ck = VersionedObjectKey(type="rule", id=cur_rule.rule_id, version=cur_rule.version)
                if _has_voucher(entry, current_ctx, ck, None):
                    continue
                if not _rule_expanded(orig_rule, cur_rule, current_admission=current_admission):
                    continue
                if current_ctx == orig_ctx:
                    blocked_keys.add(ck)
                    issues.append(
                        issue_v2(
                            "BASELINE_CONFLICT",
                            "rule",
                            cur_rule.rule_id,
                            entry_path,
                            f"Cannot relax confirmed rule ({cur_rule.rule_id!r}, v{cur_rule.version}) under context {orig_ctx!r}",
                            "Switch scope.context and re-review under new baseline evidence",
                            version=cur_rule.version,
                            related_objects=[subj, ck],
                            reason="boundary_rule_expansion",
                        )
                    )
                elif cur_rule.review_status == "confirmed" and cur_rule.context == current_ctx and model.scope.purpose == "confirmed":
                    replacements.append((
                        entry_idx,
                        BoundaryReplacement(
                            context=current_ctx,
                            as_of=current_as_of,
                            revision=model.revision,
                            key=ck,
                            purpose=None,
                        ),
                    ))

        # Case 8: rule_applicability (confirmed restrictive applicability boundary — R01)
        elif lim.kind == "rule_applicability":
            orig_ra = lim.value
            if orig_ra.status != "applicable" or orig_ra.rule_ref is None:
                continue
            orig_rule_snap = historical_rules.get((orig_ra.rule_ref.id, orig_ra.rule_ref.version))
            if orig_rule_snap is None and (orig_ra.rule_ref.id, orig_ra.rule_ref.version) in idx.rules:
                orig_rule_snap = idx.rules[(orig_ra.rule_ref.id, orig_ra.rule_ref.version)][1]
            if orig_rule_snap is None or not _rule_is_restrictive(orig_rule_snap):
                continue

            rak = PlainObjectKey(type="rule_applicability", id=orig_ra.applicability_id)
            target_k = normalize_object_key(orig_ra.target)
            old_target = target_k
            if current_admission and target_k.type == "resource":
                target_k = active_resources.get(target_k.id, target_k)
            cur_ra_entry = idx.rule_applicability.get(orig_ra.applicability_id)
            same_target = cur_ra_entry is not None and normalize_object_key(cur_ra_entry[1].target) == target_k
            # An applicability ID is not its protected target. Treat a re-hang as
            # removal at the old target and independent review at the new target.
            if target_k not in active_keys and not (same_target and rak in active_keys):
                continue
            if _has_voucher(entry, current_ctx, target_k, None) or (
                same_target and _has_voucher(entry, current_ctx, rak, None)
            ):
                continue

            def preserves_restriction(ra):
                if (
                    normalize_object_key(ra.target) != target_k
                    or ra.condition_key != orig_ra.condition_key
                    or ra.process_section_id != orig_ra.process_section_id
                    or ra.production_section_id != orig_ra.production_section_id
                    or ra.operation != orig_ra.operation
                    or ra.status != "applicable"
                    or ra.rule_ref is None
                ):
                    return False
                # An empty step list does not narrow a previously restricted list.
                if ra.step_codes and not (orig_ra.step_codes and set(orig_ra.step_codes) <= set(ra.step_codes)):
                    return False
                found = idx.rules.get((ra.rule_ref.id, ra.rule_ref.version))
                return found is not None and not _rule_expanded(
                    orig_rule_snap, found[1], current_admission=current_admission,
                )

            expanded_ra = False
            rep_key: ObjectKey = rak
            rep_confirmed = False
            if current_admission and old_target.type == "resource" and target_k in active_keys:
                matches = [
                    ra for _, ra in idx.rule_applicability.values()
                    if preserves_restriction(ra)
                    and (ra.review_status == "confirmed"
                         or PlainObjectKey(type="rule_applicability", id=ra.applicability_id) in confirming)
                ]
                expanded_ra = not matches
                rep_key = target_k
                target_resource = idx.by_key[target_k][1]
                rep_confirmed = target_resource.review_status == "confirmed" and target_resource.context == current_ctx
            elif not same_target:
                # A separately reviewed restriction on the original target may
                # preserve it; an applicability merely reusing the old ID cannot.
                if not any(
                    PlainObjectKey(type="rule_applicability", id=ra.applicability_id) in active_keys
                    and preserves_restriction(ra)
                    for _, ra in idx.rule_applicability.values()
                ):
                    expanded_ra = True
                    rep_key = target_k
                    if target_k in idx.by_key:
                        t_obj = idx.by_key[target_k][1]
                        rep_confirmed = t_obj.review_status == "confirmed" and t_obj.context == current_ctx
            else:
                cur_ra = cur_ra_entry[1]
                rep_confirmed = cur_ra.review_status == "confirmed" and cur_ra.context == current_ctx
                expanded_ra = not preserves_restriction(cur_ra)

            if not expanded_ra:
                continue
            if current_ctx == orig_ctx:
                blocked_keys.add(rep_key)
                blocked_keys.add(target_k)
                related = [subj, rep_key, target_k]
                if current_admission and old_target.type == "resource":
                    related.extend([old_target, VersionedObjectKey(
                        type="rule", id=orig_ra.rule_ref.id, version=orig_ra.rule_ref.version,
                    )])
                    if target_k in idx.by_key:
                        related.extend(normalize_object_key(target) for target in idx.by_key[target_k][1].targets)
                issues.append(
                    issue_v2(
                        "BASELINE_CONFLICT",
                        rep_key.type,
                        rep_key.id,
                        entry_path,
                        f"Cannot relax or remove confirmed rule_applicability {orig_ra.applicability_id!r} on {target_k!s} under context {orig_ctx!r}",
                        "Switch scope.context and re-review under new baseline evidence",
                        purpose=getattr(rep_key, "purpose", None),
                        related_objects=related,
                        reason="boundary_rule_applicability_expansion",
                    )
                )
            elif rep_confirmed and model.scope.purpose == "confirmed":
                replacements.append((
                    entry_idx,
                    BoundaryReplacement(
                        context=current_ctx,
                        as_of=current_as_of,
                        revision=model.revision,
                        key=rep_key,
                        purpose=None,
                    ),
                ))

    return BoundaryEvalResult(issues=issues, replacements=replacements, blocked_keys=blocked_keys)


def apply_boundary_replacements(
    boundary: BaselineBoundary,
    replacements: list[tuple[int, BoundaryReplacement]],
) -> BaselineBoundary:
    """Return a copy of `boundary` with newly proved confirmed-release replacements appended."""
    if not replacements:
        return boundary.model_copy(deep=True)
    result = boundary.model_copy(deep=True)
    for entry_idx, voucher in replacements:
        entry = result.entries[entry_idx]
        existing = {_replacement_key(r) for r in entry.replacements}
        if _replacement_key(voucher) not in existing:
            entry.replacements.append(voucher)
            entry.replacements.sort(
                key=lambda r: (r.revision, r.context, object_key_order(r.key), r.purpose or "")
            )
            result.source_revision = max(result.source_revision or 0, voucher.revision)
        succ = {normalize_object_key(k) for k in entry.successor_keys}
        succ.add(normalize_object_key(voucher.key))
        entry.successor_keys = sorted(succ, key=object_key_order)
    return result
