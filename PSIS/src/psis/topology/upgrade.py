"""Explicit isolated 1.0 -> 2.0 model upgrade with atomic commit and idempotent retry."""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
from typing import Any, Literal
from uuid import uuid4

from .canonical import canonical_json_str, canonical_sha256
from .devices import DeviceSnapshot, load_device_index
from .mappings import resolve_mappings
from .model import (
    Draft,
    Release,
    TopologyError,
    background_path,
    error,
    key_order,
    parse_document,
    pointer,
    strict_json,
)
from .model_v2 import (
    BaselineBoundary,
    BaselineV2,
    BoundaryEntry,
    BoundaryIdentity,
    Capability,
    DraftV2,
    EdgeV2,
    IssueV2,
    Migration,
    MigrationDifference,
    NodeV2,
    PlainObjectKey,
    RouteBoundaryLimit,
    RouteLimitValue,
    StoppedSprayBoundaryLimit,
    UpgradeBinding,
    UpgradePreview,
    UpgradeReceipt,
    UpgradeResult,
    empty_scope_v2,
    encode_document_v2,
    issue_v2,
    object_key_order,
    sorted_issues_v2,
    upgrade_issue_to_v2,
)
from .review import compare_devices
from .structure import structural_issues
from .validation import validate_model


_UUID_LOWER_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
UPGRADE_RECEIPT_FILE = "upgrade-receipt.json"
UPGRADE_LOCKS_DIR = ".upgrade-locks"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _diff_sort_key(item: MigrationDifference) -> tuple:
    cat_order = {"carried": 0, "review_required": 1, "mismatch": 2, "added": 3}
    key_ord = object_key_order(item.key) if item.key is not None else ("", "", "", 0)
    return (
        cat_order[item.category],
        key_ord,
        item.source_path or "",
        item.target_path or "",
        item.reason,
        item.before or "",
        item.after or "",
    )


def _check_safe_subpath(root: Path, relative: str) -> Path:
    from .storage import _safe_child

    try:
        background_path(relative)
    except ValueError as exc:
        raise error(
            "PATH_INVALID",
            "/layout/background/path",
            "Background path escapes controlled directory",
            "Use a relative path inside the controlled background directory",
        ) from exc
    cur = root
    for part in relative.replace("\\", "/").split("/"):
        cur = _safe_child(cur, part)
    return cur


def _check_not_same_file(path_a: Path, path_b: Path, *, msg: str) -> None:
    try:
        if os.path.normcase(str(path_a.resolve())) == os.path.normcase(str(path_b.resolve())):
            raise error("PATH_INVALID", "", msg, "Keep model, device and background assets isolated")
        if path_a.exists() and path_b.exists() and path_a.samefile(path_b):
            raise error("PATH_INVALID", "", msg, "Keep model, device and background assets isolated")
    except TopologyError:
        raise
    except OSError:
        pass


def _validate_request_id(request_id: str | None) -> str:
    if request_id is None:
        return str(uuid4())
    if not isinstance(request_id, str) or not _UUID_LOWER_RE.fullmatch(request_id):
        raise error(
            "FORMAT_INVALID",
            "/request_id",
            "request_id must be a lowercase UUID string",
            "Provide a lowercase UUID or omit request_id",
        )
    return request_id


@contextmanager
def external_target_lock(store: Any, target_model_id: str):
    """Acquire a mutex lock OUTSIDE target_dir so target_dir is never pre-created."""
    from .storage import _io_boundary, _safe_child, _write_lock

    with _io_boundary():
        target_dir = store.model_directory(target_model_id)
        store._protect_device_source(target_dir)
        locks_dir = _safe_child(store.root, UPGRADE_LOCKS_DIR)
        store.root.mkdir(parents=True, exist_ok=True)
        locks_dir.mkdir(exist_ok=True)
        lock_file = _safe_child(locks_dir, f"{target_dir.name}.lock")
        _check_not_same_file(
            lock_file,
            store.device_config,
            msg="Device configuration overlaps the target upgrade lock",
        )
        with _write_lock(lock_file):
            store._protect_device_source(target_dir)
            yield target_dir


def _read_background_spec(
    store: Any,
    source_dir: Path,
    bg: Any,
) -> tuple[str | None, bytes | None, bool, bool]:
    """Return (background_sha256, bytes_if_per_model, is_shared_root, missing)."""
    if bg is None:
        return None, None, store.background_root is not None, False

    is_shared = store.background_root is not None
    bg_root = store.background_root if is_shared else (source_dir / "backgrounds")
    if bg_root.is_symlink() or bg_root.is_junction():
        raise error(
            "PATH_INVALID",
            "/layout/background/path",
            "Background root redirects outside controlled storage",
            "Use a regular background directory",
        )
    bg_file = _check_safe_subpath(bg_root, bg.path)
    _check_not_same_file(
        bg_file,
        store.device_config,
        msg="Background file aliases the device configuration",
    )
    try:
        if bg_file.is_dir():
            return None, None, is_shared, True
        data = bg_file.read_bytes()
    except FileNotFoundError:
        return None, None, is_shared, True
    except OSError as exc:
        raise error(
            "IO_FAILED",
            "/layout/background/path",
            f"Failed to read source background: {exc}",
            "Check source background file permissions and retry",
        ) from exc

    digest = sha256(data).hexdigest()
    return digest, (None if is_shared else data), is_shared, False


def _read_background_for_upgrade(
    store: Any,
    source_dir: Path,
    source_doc: Draft | Release,
) -> tuple[str | None, bytes | None, bool, bool]:
    return _read_background_spec(store, source_dir, source_doc.layout.background)


@dataclass
class _UpgradePlan:
    draft_v2: DraftV2
    binding: UpgradeBinding
    preview_sha256: str
    differences: list[MigrationDifference]
    background_bytes: bytes | None
    background_rel_path: str | None
    source_file: Path
    source_bytes: bytes
    source_dir: Path
    source_background: Any
    issues: list[IssueV2]


def _build_upgrade_plan(
    store: Any,
    source_model_id: str,
    source_kind: Literal["draft", "release"],
    source_revision: int,
    target_model_id: str,
    *,
    request_id: str,
) -> _UpgradePlan:
    from .storage import _DIAGNOSTICS, _LEDGER, _regular_bytes, _safe_child

    if source_kind not in ("draft", "release"):
        raise error("FORMAT_INVALID", "/source_kind", "source_kind must be 'draft' or 'release'",
                    "Choose 'draft' or 'release'")
    if type(source_revision) is not int or source_revision <= 0:
        raise error("FORMAT_INVALID", "/source_revision", "source_revision must be a positive integer",
                    "Provide a positive revision number")
    if not isinstance(source_model_id, str) or not source_model_id.strip():
        raise error("FORMAT_INVALID", "/source_model_id", "source_model_id must be nonblank",
                    "Provide the source model ID")
    if not isinstance(target_model_id, str) or not target_model_id.strip():
        raise error("FORMAT_INVALID", "/target_model_id", "target_model_id must be nonblank",
                    "Provide a distinct target model ID")
    if source_model_id == target_model_id:
        raise error("FORMAT_INVALID", "/target_model_id",
                    "target_model_id must differ from source_model_id",
                    "Choose a new isolated model ID for 2.0 upgrade")

    source_dir = store.model_directory(source_model_id)
    target_dir = store.model_directory(target_model_id)
    if os.path.normcase(str(source_dir)) == os.path.normcase(str(target_dir)):
        raise error("FORMAT_INVALID", "/target_model_id",
                    "Target directory collides with source directory on this platform",
                    "Choose a target_model_id that maps to a distinct directory")
    store._protect_device_source(source_dir)
    store._protect_device_source(target_dir)

    if not source_dir.is_dir():
        raise error("NOT_FOUND", "/source_model_id", f"Source model {source_model_id!r} not found",
                    "Select an existing 1.0 model")

    if source_kind == "draft":
        source_file = _safe_child(source_dir, "draft.json")
    else:
        releases_dir = _safe_child(source_dir, "releases")
        source_file = _safe_child(releases_dir, f"{source_revision}.json")

    _check_not_same_file(
        source_file,
        store.device_config,
        msg="Source model file aliases the device configuration",
    )

    try:
        source_bytes = _regular_bytes(source_file)
    except OSError as exc:
        raise error("IO_FAILED", "", str(exc), "Check source file access and retry") from exc
    if source_bytes is None:
        raise error("NOT_FOUND", "/source_revision", f"Source {source_kind} not found",
                    "Check source_model_id, source_kind and source_revision")

    source_sha256 = sha256(source_bytes).hexdigest()

    # Version & format check FIRST (Spec §2.1 & §6 item 1)
    parsed = parse_document(source_bytes)
    if not isinstance(parsed, (Draft, Release)):
        raise error("FORMAT_INVALID", "/schema_version",
                    f"Upgrade source must be a 1.0 document, got {parsed.schema_version!r}",
                    "Only 1.0 models can be upgraded via 1.0 -> 2.0 upgrade")
    if source_kind == "draft" and not isinstance(parsed, Draft):
        raise error("FORMAT_INVALID", "/document_type", "Expected a 1.0 draft document",
                    "Specify source_kind='release' for release files")
    if source_kind == "release" and not isinstance(parsed, Release):
        raise error("FORMAT_INVALID", "/document_type", "Expected a 1.0 release document",
                    "Specify source_kind='draft' for draft files")
    if parsed.model_id != source_model_id:
        raise error("FORMAT_INVALID", "/model_id", "Source model_id differs from its directory",
                    "Check source_model_id")
    if parsed.revision != source_revision:
        if source_kind == "release":
            raise error("RELEASE_INCONSISTENT", "/source_revision",
                        f"Release revision {parsed.revision} differs from requested {source_revision}",
                        "Use an intact published release")
        raise error("REVISION_CONFLICT", "/source_revision",
                    f"Expected draft revision {source_revision}; found {parsed.revision}",
                    "Preview upgrade again with the current source revision",
                    expected_revision=source_revision, current_revision=parsed.revision)

    struct_err = structural_issues(parsed)
    if struct_err:
        raise TopologyError(struct_err)

    # Read existing incomparable ledger READ-ONLY (NEVER write or create lock in 1.0 source dir!)
    ledger_path = _safe_child(source_dir, _DIAGNOSTICS)
    try:
        ledger_raw = _regular_bytes(ledger_path)
        ledger = {} if ledger_raw is None else _LEDGER.validate_python(strict_json(ledger_raw))
    except (OSError, ValueError, RuntimeError) as exc:
        raise error("IO_FAILED", pointer(_DIAGNOSTICS),
                    "Source incomparable baseline ledger is unreadable",
                    "Inspect the source model directory") from exc

    observed_snapshot: DeviceSnapshot | None = None
    if source_kind == "draft":
        if source_sha256 in ledger:
            raise error("BASELINE_MISSING", "/device_index",
                        "Source draft is marked as an incomparable baseline",
                        "Use a comparable source draft or release")
        try:
            observed_snapshot = load_device_index(store.device_config)
        except TopologyError as exc:
            raise TopologyError(
                [
                    issue_v2(
                        "IO_FAILED",
                        "device",
                        None,
                        "",
                        "Current device configuration is unavailable for draft upgrade",
                        "Provide a readable device configuration",
                        reason="device_unavailable",
                    )
                ]
                if any(i.code == "IO_FAILED" for i in exc.issues)
                else exc.issues,
                device_unavailable=True,
            ) from exc
        if parsed.device_sha256 == observed_snapshot.sha256 and tuple(parsed.device_index) != observed_snapshot.rows:
            raise error("BASELINE_MISSING", "/device_index",
                        "Source draft index disagrees with identical configuration bytes",
                        "Source draft is incomparable and cannot be upgraded")
    else:
        # Release source MUST be independently replayable; live device config is optional!
        replayed = validate_model(parsed, operation="replay")
        if not replayed.can_publish:
            raise TopologyError(replayed.issues)
        try:
            observed_snapshot = load_device_index(store.device_config)
        except TopologyError:
            observed_snapshot = None

    observed_device_sha256 = observed_snapshot.sha256 if observed_snapshot is not None else None

    # Read background asset (preserving source untouched)
    bg_sha256, bg_bytes, bg_is_shared, bg_missing = _read_background_for_upgrade(store, source_dir, parsed)

    # Resolve source mappings on embedded index (to populate baseline_boundary device_keys)
    embedded_snap = DeviceSnapshot(parsed.device_sha256, tuple(parsed.device_index))
    src_res = resolve_mappings(parsed, embedded_snap)

    # Build conversion differences & 2.0 objects (Spec §6 items 2–3)
    diffs: list[MigrationDifference] = []
    preview_issues: list[IssueV2] = []

    def add_diff(
        category: Literal["carried", "review_required", "mismatch", "added"],
        key,
        source_path: str | None,
        target_path: str | None,
        before: Any,
        after: Any,
        evidence: list,
        reason: str,
    ) -> None:
        b_str = None if before is None else (before if isinstance(before, str) else canonical_json_str(before))
        a_str = None if after is None else (after if isinstance(after, str) else canonical_json_str(after))
        diffs.append(
            MigrationDifference(
                category=category,
                key=key,
                source_path=source_path,
                target_path=target_path,
                before=b_str,
                after=a_str,
                evidence=list(evidence),
                reason=reason,
            )
        )

    # Device drift comparison if live device config differs from source digest
    if observed_snapshot is not None and observed_snapshot.sha256 != parsed.device_sha256:
        if isinstance(parsed, Draft):
            comp = compare_devices(parsed, observed_snapshot)
            for dc in comp.device_changes:
                add_diff(
                    "mismatch",
                    None,
                    "/device_index",
                    "/device_index",
                    {"key": dc.key.model_dump(), "before": dc.before},
                    {"key": dc.key.model_dump(), "after": dc.after, "kind": dc.kind},
                    [],
                    f"device_config_{dc.kind}",
                )
        add_diff(
            "mismatch",
            None,
            "/device_sha256",
            "/device_sha256",
            parsed.device_sha256,
            observed_snapshot.sha256,
            [],
            "device_digest_differs",
        )

    # Nodes: carry over with review_status="draft", process_section_id=None
    nodes_v2: list[NodeV2] = []
    for ni, node in enumerate(parsed.nodes):
        nk = PlainObjectKey(type="node", id=node.node_id)
        nodes_v2.append(
            NodeV2(
                node_id=node.node_id,
                name=node.name,
                kind=node.kind,
                group_id=node.group_id,
                line=node.line,
                binding_status=node.binding_status,
                note=node.note,
                process_section_id=None,
                review_status="draft",
                evidence=list(node.evidence),
                owner=node.owner,
                effective_from=node.effective_from,
                context=node.context,
            )
        )
        add_diff("carried", nk, pointer("nodes", ni), pointer("nodes", ni),
                 node.review_status, "draft", node.evidence, "node_carried_reset_to_draft")
        if node.review_status == "confirmed":
            add_diff("review_required", nk, pointer("nodes", ni, "review_status"),
                     pointer("nodes", ni, "review_status"), "confirmed", "draft",
                     node.evidence, "node_reconfirmation_required")

    # Mappings: carry over without resolved_keys, review_status="draft"
    mappings_v2 = []
    for mi, m in enumerate(parsed.mappings):
        mk = PlainObjectKey(type="mapping", id=m.mapping_id)
        mappings_v2.append({
            "mapping_id": m.mapping_id,
            "node_id": m.node_id,
            "process_area": m.process_area,
            "mode": m.mode,
            "selected_keys": [k.model_dump() for k in m.selected_keys],
            "review_status": "draft",
            "evidence": [ev.model_dump() for ev in m.evidence],
            "owner": m.owner,
            "effective_from": m.effective_from,
            "context": m.context,
        })
        add_diff("carried", mk, pointer("mappings", mi), pointer("mappings", mi),
                 m.review_status, "draft", m.evidence, "mapping_carried_reset_to_draft")

    # Detect parallel directed edges in 1.0 source
    pair_counts: dict[tuple[str, str], int] = defaultdict(int)
    for edge in parsed.edges:
        pair_counts[(edge.from_id, edge.to_id)] += 1

    # Edges + baseline_boundary entries for old blocked edges
    edges_v2: list[EdgeV2] = []
    boundary_entries: list[BoundaryEntry] = []
    for ei, edge in enumerate(parsed.edges):
        ek = PlainObjectKey(type="edge", id=edge.edge_id)
        new_status = "unknown" if edge.route_status == "allowed" else edge.route_status
        edges_v2.append(
            EdgeV2(
                edge_id=edge.edge_id,
                from_id=edge.from_id,
                to_id=edge.to_id,
                kind=edge.kind,
                route_status=new_status,
                note=edge.note,
                review_status="draft",
                evidence=list(edge.evidence),
                owner=edge.owner,
                effective_from=edge.effective_from,
                context=edge.context,
                rule_applicability_ids=[],
                resource_refs=[],
                production_capability_ids=[],
                storage_capability_ids=[],
                transit_capability_ids=[],
                channel_identity=None,
            )
        )
        add_diff("carried", ek, pointer("edges", ei), pointer("edges", ei),
                 edge.route_status, new_status, edge.evidence, "edge_carried")
        if edge.route_status == "allowed":
            add_diff("review_required", ek, pointer("edges", ei, "route_status"),
                     pointer("edges", ei, "route_status"), "allowed", "unknown",
                     edge.evidence, "allowed_downgraded_to_unknown")
        elif edge.route_status == "blocked":
            boundary_entries.append(
                BoundaryEntry(
                    subject=ek,
                    identity=BoundaryIdentity(
                        node_id=None,
                        device_keys=[],
                        from_id=edge.from_id,
                        to_id=edge.to_id,
                        from_device_keys=sorted(src_res.node_keys.get(edge.from_id, ()), key=key_order),
                        to_device_keys=sorted(src_res.node_keys.get(edge.to_id, ()), key=key_order),
                        channel_identity=None,
                    ),
                    limit=RouteBoundaryLimit(
                        kind="route",
                        context=parsed.scope.context,
                        as_of=parsed.scope.as_of,
                        value=RouteLimitValue(route_status="blocked", purpose=None),
                    ),
                    evidence=list(edge.evidence),
                    successor_keys=[],
                    replacements=[],
                )
            )
            add_diff("carried", ek, pointer("edges", ei, "route_status"),
                     "/baseline_boundary/entries", "blocked", "blocked",
                     edge.evidence, "blocked_edge_recorded_in_boundary")
        if pair_counts[(edge.from_id, edge.to_id)] > 1:
            add_diff("review_required", ek, pointer("edges", ei), pointer("edges", ei, "channel_identity"),
                     None, None, edge.evidence, "parallel_edge_missing_channel_identity")

    # Spray capabilities generated from 1.0 baseline.spray_ids (all draft)
    capabilities_v2: list[Capability] = []
    for ci, nid in enumerate(parsed.baseline.spray_ids):
        cap_id = f"cap-spray-{nid}"
        ck = PlainObjectKey(type="capability", id=cap_id)
        capabilities_v2.append(
            Capability(
                capability_id=cap_id,
                node_id=nid,
                kind="operation",
                operation="spray",
                step_codes=[],
                rule_applicability_ids=[],
                resource_refs=[],
                exit_paths=[],
                review_status="draft",
                evidence=[],
                owner=None,
                effective_from=None,
                context=None,
            )
        )
        add_diff("added", ck, "/baseline/spray_ids", pointer("capabilities", ci),
                 None, {"node_id": nid, "kind": "operation", "operation": "spray"},
                 [], "spray_capability_synthesized_from_v1_spray_ids")

    # Stopped spray booths recorded into baseline_boundary
    node_map = {n.node_id: n for n in parsed.nodes}
    for nid in parsed.baseline.stopped_spray_ids:
        nk = PlainObjectKey(type="node", id=nid)
        n_obj = node_map[nid]
        boundary_entries.append(
            BoundaryEntry(
                subject=nk,
                identity=BoundaryIdentity(
                    node_id=nid,
                    device_keys=sorted(src_res.node_keys.get(nid, ()), key=key_order),
                    from_id=None,
                    to_id=None,
                    from_device_keys=[],
                    to_device_keys=[],
                    channel_identity=None,
                ),
                limit=StoppedSprayBoundaryLimit(
                    kind="stopped_spray",
                    context=parsed.scope.context,
                    as_of=parsed.scope.as_of,
                    value=True,
                ),
                evidence=list(n_obj.evidence),
                successor_keys=[],
                replacements=[],
            )
        )
        add_diff("carried", nk, "/baseline/stopped_spray_ids", "/baseline_boundary/entries",
                 nid, nid, n_obj.evidence, "stopped_spray_recorded_in_boundary")

    # Historical 1.0 pre_start_ids -> cleared in 2.0 baseline.pre_start_ids, preserved in migration history!
    if parsed.baseline.pre_start_ids:
        add_diff(
            "review_required",
            None,
            "/baseline/pre_start_ids",
            "/baseline/pre_start_ids",
            list(parsed.baseline.pre_start_ids),
            [],
            [],
            "v1_pre_start_ids_archived_require_v2_sanding_anchors",
        )

    # Conditional edges preserved as independent pending
    if parsed.baseline.conditional_edge_ids:
        add_diff(
            "carried",
            None,
            "/baseline/conditional_edge_ids",
            "/baseline/conditional_edge_ids",
            list(parsed.baseline.conditional_edge_ids),
            list(parsed.baseline.conditional_edge_ids),
            [],
            "conditional_edge_ids_preserved",
        )

    # Scope cleared for 2.0 candidate
    if parsed.scope.purpose == "confirmed" or parsed.scope.node_ids or parsed.scope.edge_ids or parsed.scope.mapping_ids:
        add_diff(
            "review_required",
            None,
            "/scope",
            "/scope",
            parsed.scope.model_dump(mode="python"),
            empty_scope_v2(parsed.scope.context, parsed.scope.as_of).model_dump(mode="python"),
            [],
            "scope_cleared_for_v2_candidate",
        )

    # Background carry / missing hint
    if parsed.layout.background is not None:
        if bg_missing:
            add_diff(
                "review_required",
                None,
                "/layout/background/path",
                "/layout/background/path",
                parsed.layout.background.path,
                parsed.layout.background.path,
                [],
                "BACKGROUND_MISSING",
            )
            preview_issues.append(
                issue_v2(
                    "BACKGROUND_MISSING",
                    "layout",
                    None,
                    "/layout/background/path",
                    "Referenced background is unavailable in source",
                    "Restore the background file or update the retained reference after upgrade",
                    severity="warning",
                    reason="background_missing",
                )
            )
        else:
            add_diff(
                "carried",
                None,
                "/layout/background/path",
                "/layout/background/path",
                parsed.layout.background.path,
                parsed.layout.background.path,
                [],
                "background_shared_reference_retained" if bg_is_shared else "background_copied_to_target",
            )

    diffs.sort(key=_diff_sort_key)

    differences_sha256 = canonical_sha256([d.model_dump(mode="python") for d in diffs])
    binding = UpgradeBinding(
        source_model_id=source_model_id,
        source_kind=source_kind,
        source_revision=source_revision,
        source_sha256=source_sha256,
        target_model_id=target_model_id,
        request_id=request_id,
        observed_device_sha256=observed_device_sha256,
        background_sha256=bg_sha256,
        differences_sha256=differences_sha256,
    )
    preview_sha256 = canonical_sha256(binding.model_dump(mode="python"))

    draft_v2_dict = {
        "schema_version": "2.0",
        "document_type": "draft",
        "model_id": target_model_id,
        "name": parsed.name,
        "revision": 1,
        "updated_at": _now(),
        "device_sha256": parsed.device_sha256,
        "device_index": [r.model_dump(mode="python") for r in parsed.device_index],
        "nodes": [n.model_dump(mode="python") for n in nodes_v2],
        "edges": [e.model_dump(mode="python") for e in edges_v2],
        "groups": [g.model_dump(mode="python") for g in parsed.groups],
        "mappings": mappings_v2,
        "excluded_keys": [ek.model_dump(mode="python") for ek in parsed.excluded_keys],
        "process_sections": [],
        "capabilities": [c.model_dump(mode="python") for c in capabilities_v2],
        "purpose_permissions": [],
        "production_sections": [],
        "baseline_roles": [],
        "production_relations": [],
        "pvc_oven_modes": [],
        "rule_applicability": [],
        "rules": [],
        "catalogs": [],
        "resources": [],
        "scope": empty_scope_v2(parsed.scope.context, parsed.scope.as_of).model_dump(mode="python"),
        "baseline": BaselineV2(
            pre_start_ids=[],
            spray_ids=list(parsed.baseline.spray_ids),
            stopped_spray_ids=list(parsed.baseline.stopped_spray_ids),
            conditional_edge_ids=list(parsed.baseline.conditional_edge_ids),
            conditional_purposes=[],
        ).model_dump(mode="python"),
        "layout": parsed.layout.model_dump(mode="python"),
        "migration": Migration(
            source_model_id=source_model_id,
            source_kind=source_kind,
            source_revision=source_revision,
            source_sha256=source_sha256,
            request_id=request_id,
            differences=diffs,
        ).model_dump(mode="python"),
        "baseline_boundary": BaselineBoundary(
            context=parsed.scope.context,
            as_of=parsed.scope.as_of,
            source_revision=None,
            verification="verified",
            entries=sorted(boundary_entries, key=lambda entry: object_key_order(entry.subject)),
        ).model_dump(mode="python"),
    }
    draft_v2 = parse_document(draft_v2_dict)
    assert isinstance(draft_v2, DraftV2)

    return _UpgradePlan(
        draft_v2=draft_v2,
        binding=binding,
        preview_sha256=preview_sha256,
        differences=diffs,
        background_bytes=bg_bytes,
        background_rel_path=parsed.layout.background.path if (bg_bytes is not None and parsed.layout.background) else None,
        source_file=source_file,
        source_bytes=source_bytes,
        source_dir=source_dir,
        source_background=parsed.layout.background,
        issues=sorted_issues_v2(preview_issues),
    )


def preview_upgrade(
    store: Any,
    *,
    source_model_id: str,
    source_kind: Literal["draft", "release"],
    source_revision: int,
    target_model_id: str,
    request_id: str | None = None,
) -> UpgradePreview:
    """Lock-free read-only preview of an explicit 1.0 -> 2.0 upgrade."""
    req_id = _validate_request_id(request_id)
    plan = _build_upgrade_plan(
        store, source_model_id, source_kind, source_revision, target_model_id, request_id=req_id
    )
    target_dir = store.model_directory(target_model_id)
    can_apply = not target_dir.exists()
    issues = list(plan.issues)
    if not can_apply:
        issues.append(
            issue_v2(
                "TARGET_EXISTS",
                "model",
                target_model_id,
                "/target_model_id",
                f"Target model {target_model_id!r} already exists",
                "Choose a new target_model_id or retry the original upgrade request",
                reason="target_exists",
            )
        )
    return UpgradePreview(
        binding=plan.binding,
        preview_sha256=plan.preview_sha256,
        differences=plan.differences,
        can_apply=can_apply,
        issues=sorted_issues_v2(issues),
    )


def _write_verified_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if path.read_bytes() != data:
        raise OSError(f"Staged file verification failed for {path.name}")


def apply_upgrade(
    store: Any,
    binding: UpgradeBinding | dict[str, Any],
    preview_sha256: str,
) -> UpgradeResult:
    """Atomically apply a previewed 1.0 -> 2.0 upgrade with idempotent receipt retry."""
    from .storage import _io_boundary, _regular_bytes, _safe_child, _write_lock

    # 1. Validate payload structure & self-consistency FIRST
    try:
        parsed_binding = (
            binding if isinstance(binding, UpgradeBinding) else UpgradeBinding.model_validate(binding)
        )
    except Exception as exc:
        raise error("FORMAT_INVALID", "/binding", f"Invalid upgrade binding: {exc}",
                    "Submit the exact binding returned by preview_upgrade") from exc
    if not isinstance(preview_sha256, str) or not re.fullmatch(r"^[0-9a-f]{64}$", preview_sha256):
        raise error("FORMAT_INVALID", "/preview_sha256", "Invalid preview_sha256 digest",
                    "Submit the exact preview_sha256 returned by preview_upgrade")
    if parsed_binding.source_model_id == parsed_binding.target_model_id:
        raise error("FORMAT_INVALID", "/binding/target_model_id",
                    "target_model_id must differ from source_model_id",
                    "Choose a distinct target_model_id")
    expected_preview_sha = canonical_sha256(parsed_binding.model_dump(mode="python"))
    if preview_sha256 != expected_preview_sha:
        raise error("FORMAT_INVALID", "/preview_sha256",
                    "preview_sha256 does not match the submitted binding",
                    "Submit the unaltered binding and preview_sha256 from preview_upgrade")

    source_dir = store.model_directory(parsed_binding.source_model_id)
    target_dir_check = store.model_directory(parsed_binding.target_model_id)
    if os.path.normcase(str(source_dir)) == os.path.normcase(str(target_dir_check)):
        raise error("FORMAT_INVALID", "/binding/target_model_id",
                    "Target directory collides with source directory",
                    "Choose a distinct target_model_id")

    # 2. Acquire external mutex lock (outside target_dir!)
    with external_target_lock(store, parsed_binding.target_model_id) as target_dir:
        # 3. Check existing target & upgrade-receipt.json FIRST (before reading source!)
        if target_dir.exists():
            receipt_path = _safe_child(target_dir, UPGRADE_RECEIPT_FILE)
            _check_not_same_file(
                receipt_path,
                store.device_config,
                msg="Upgrade receipt path aliases device configuration",
            )
            try:
                raw_receipt = receipt_path.read_bytes()
            except FileNotFoundError as exc:
                raise error(
                    "TARGET_EXISTS",
                    "/binding/target_model_id",
                    f"Target model {parsed_binding.target_model_id!r} already exists",
                    "Choose a new target_model_id",
                ) from exc
            except OSError as exc:
                raise error(
                    "IO_FAILED",
                    pointer(UPGRADE_RECEIPT_FILE),
                    f"Failed to read existing upgrade receipt: {exc}",
                    "Inspect target storage before retrying",
                ) from exc

            try:
                receipt = UpgradeReceipt.model_validate(strict_json(raw_receipt))
            except (ValueError, Exception) as exc:
                raise error(
                    "TARGET_EXISTS",
                    "/binding/target_model_id",
                    "Target directory already exists with an invalid upgrade receipt",
                    "Choose a new target_model_id or inspect target directory",
                ) from exc

            if receipt.binding != parsed_binding or receipt.preview_sha256 != preview_sha256:
                raise error(
                    "TARGET_EXISTS",
                    "/binding/target_model_id",
                    f"Target model {parsed_binding.target_model_id!r} was created by a different request",
                    "Choose a new target_model_id",
                )

            # Exact idempotent retry match! Inspect current target revision & trustworthiness under target's write lock!
            with _io_boundary():
                with _write_lock(_safe_child(target_dir, ".write.lock")):
                    draft_file = _safe_child(target_dir, "draft.json")
                    try:
                        raw_current = _regular_bytes(draft_file)
                        current = store._read_draft(
                            raw_current,
                            parsed_binding.target_model_id,
                            name="draft.json",
                        )
                        store._history(target_dir, parsed_binding.target_model_id, locked=True)
                        if not isinstance(current, DraftV2):
                            raise error("FORMAT_INVALID", "/schema_version", "Target draft is not 2.0",
                                        "Recover target draft")
                        # R08: Also verify target incomparable-baselines ledger & live device comparability!
                        live_snap = None
                        try:
                            live_snap = store._load_device()
                        except TopologyError:
                            live_snap = None
                        b_finding = store._baseline_issue(
                            target_dir,
                            raw_current,
                            current,
                            live_snap,
                            file="draft.json",
                            locked=True,
                        )
                        if b_finding is not None:
                            raise TopologyError([b_finding])
                    except TopologyError as exc:
                        return UpgradeResult(
                            target_model_id=parsed_binding.target_model_id,
                            initial_revision=receipt.initial_revision,
                            initial_draft_sha256=receipt.initial_draft_sha256,
                            current_revision=None,
                            issues=sorted_issues_v2([
                                issue_v2(
                                    "TARGET_DRAFT_INVALID",
                                    "model",
                                    parsed_binding.target_model_id,
                                    "/draft.json",
                                    "Upgrade succeeded earlier, but the current target draft is damaged or untrustworthy; use recovery",
                                    "Preview and apply E3 recovery on the target model instead of re-upgrading",
                                    reason="target_draft_invalid",
                                ),
                                *(upgrade_issue_to_v2(i) for i in exc.issues),
                            ]),
                        )
                    return UpgradeResult(
                        target_model_id=parsed_binding.target_model_id,
                        initial_revision=receipt.initial_revision,
                        initial_draft_sha256=receipt.initial_draft_sha256,
                        current_revision=current.revision,
                        issues=[],
                    )

        # 4. Target does NOT exist yet: recompute live plan and verify binding match!
        plan = _build_upgrade_plan(
            store,
            parsed_binding.source_model_id,
            parsed_binding.source_kind,
            parsed_binding.source_revision,
            parsed_binding.target_model_id,
            request_id=parsed_binding.request_id,
        )
        if plan.binding.observed_device_sha256 != parsed_binding.observed_device_sha256:
            raise error(
                "CONFIG_CHANGED",
                "/binding/observed_device_sha256",
                "Current device configuration changed since upgrade preview",
                "Run preview_upgrade again with the current device configuration",
                expected_device_sha256=parsed_binding.observed_device_sha256,
                current_device_sha256=plan.binding.observed_device_sha256,
            )
        if (
            plan.binding.source_sha256 != parsed_binding.source_sha256
            or plan.binding.source_revision != parsed_binding.source_revision
            or plan.binding.background_sha256 != parsed_binding.background_sha256
            or plan.binding.differences_sha256 != parsed_binding.differences_sha256
        ):
            raise error(
                "REVISION_CONFLICT",
                "/binding",
                "Source model, background or computed upgrade differences changed since preview",
                "Run preview_upgrade again before applying",
                expected_revision=parsed_binding.source_revision,
                current_revision=plan.binding.source_revision,
            )

        # 5. Stage complete target package in same-filesystem hidden directory
        staging_dir = _safe_child(store.root, f".upgrade-stage-{uuid4().hex}")
        store.root.mkdir(parents=True, exist_ok=True)
        try:
            staging_dir.mkdir(exist_ok=False)
            draft_bytes = encode_document_v2(plan.draft_v2)
            initial_draft_sha256 = sha256(draft_bytes).hexdigest()

            _write_verified_file(staging_dir / "draft.json", draft_bytes)
            _write_verified_file(staging_dir / "revision.counter", b"1\n")

            if plan.background_bytes is not None and plan.background_rel_path is not None:
                bg_target = _check_safe_subpath(staging_dir / "backgrounds", plan.background_rel_path)
                _write_verified_file(bg_target, plan.background_bytes)

            receipt = UpgradeReceipt(
                binding=parsed_binding,
                preview_sha256=preview_sha256,
                initial_revision=1,
                initial_draft_sha256=initial_draft_sha256,
            )
            receipt_bytes = (receipt.model_dump_json(indent=2) + "\n").encode("utf-8")
            _write_verified_file(staging_dir / UPGRADE_RECEIPT_FILE, receipt_bytes)

            # Re-verify parsed draft from staged bytes
            verified_draft = parse_document((staging_dir / "draft.json").read_bytes())
            if not isinstance(verified_draft, DraftV2) or verified_draft.model_id != parsed_binding.target_model_id:
                raise OSError("Staged 2.0 draft failed verification")

            # Final pre-commit re-check of source bytes, source background, device (both None & non-None), and target non-existence (R08)
            if plan.source_file.read_bytes() != plan.source_bytes:
                raise error(
                    "REVISION_CONFLICT",
                    "/binding/source_sha256",
                    "Source file changed during upgrade staging",
                    "Run preview_upgrade again before applying",
                )
            live_bg_sha, _, _, _ = _read_background_spec(store, plan.source_dir, plan.source_background)
            if live_bg_sha != parsed_binding.background_sha256:
                raise error(
                    "REVISION_CONFLICT",
                    "/binding/background_sha256",
                    "Source background changed during upgrade staging",
                    "Run preview_upgrade again before applying",
                )
            live_dev_sha: str | None = None
            try:
                live_dev_sha = load_device_index(store.device_config).sha256
            except TopologyError as exc:
                if parsed_binding.observed_device_sha256 is not None:
                    if parsed_binding.source_kind == "draft":
                        raise error(
                            "IO_FAILED",
                            "/device_sha256",
                            "Device configuration became unavailable",
                            "Check device configuration and retry",
                        ) from exc
                    live_dev_sha = None
            if live_dev_sha != parsed_binding.observed_device_sha256:
                raise error(
                    "CONFIG_CHANGED",
                    "/binding/observed_device_sha256",
                    "Device configuration status or digest changed before atomic commit",
                    "Run preview_upgrade again",
                    expected_device_sha256=parsed_binding.observed_device_sha256,
                    current_device_sha256=live_dev_sha,
                )
            if target_dir.exists():
                raise error(
                    "TARGET_EXISTS",
                    "/binding/target_model_id",
                    f"Target model {parsed_binding.target_model_id!r} appeared before commit",
                    "Choose a new target_model_id",
                )

            # Atomic exclusive directory commit (os.rename never overwrites an existing dir on Windows or POSIX)
            try:
                os.rename(staging_dir, target_dir)
            except FileExistsError as exc:
                raise error(
                    "TARGET_EXISTS",
                    "/binding/target_model_id",
                    f"Target model {parsed_binding.target_model_id!r} already exists",
                    "Choose a new target_model_id",
                ) from exc
            except OSError as exc:
                if target_dir.exists():
                    raise error(
                        "TARGET_EXISTS",
                        "/binding/target_model_id",
                        f"Target model {parsed_binding.target_model_id!r} already exists",
                        "Choose a new target_model_id",
                    ) from exc
                raise error("IO_FAILED", "", f"Atomic upgrade commit failed: {exc}",
                            "Retry with the same preview") from exc
        except TopologyError:
            shutil.rmtree(staging_dir, ignore_errors=True)
            raise
        except OSError as exc:
            shutil.rmtree(staging_dir, ignore_errors=True)
            raise error("IO_FAILED", "", f"Upgrade staging failed: {exc}",
                        "Check storage permissions and retry") from exc

        return UpgradeResult(
            target_model_id=parsed_binding.target_model_id,
            initial_revision=1,
            initial_draft_sha256=initial_draft_sha256,
            current_revision=1,
            issues=[],
        )
