"""Project 1.0 (read-only) & 2.0 draft, validation, release and upgrade decisions into HTTP."""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
from hmac import compare_digest, digest
import json
import re
from secrets import token_bytes

from psis.topology import ModelStore, load_device_index, parse_document, validate_model
from psis.topology import catalog_update, rule_sets
from psis.topology.model import Checklist, Draft, TopologyError, error, key_order, strict_json
from psis.topology.model_v2 import (
    ChecklistV2,
    DraftV2,
    ReleaseV2,
    PlainObjectKey,
    VersionedObjectKey,
    parse_object_keys,
    sorted_issues_v2,
    upgrade_issue_to_v2,
)
from psis.topology.review import DeviceComparison, reconcile_draft
from psis.topology.review_v2 import DeviceComparisonV2, reconcile_draft_v2
from psis.topology.storage import _model_read_only_error, _safe_child
from psis.topology.structure import structural_issues
from psis.topology.structure_v2 import build_index_v2, structural_issues_v2, versioned_edit_issues_v2
from psis.topology.validation_v2 import ModelValidationV2

from . import contracts as api
from . import catalog_source
from .backgrounds import background_issues
from .errors import (
    ApiError,
    catalog_source_unavailable,
    problem,
    safe_draft_state,
    safe_export_preview,
    safe_issues,
    safe_recovery_state,
    safe_release_checklist,
    safe_release_state,
    safe_validation_state,
    topology_error,
)
from .plc_names import read_plc_names


def _comparison(value: DeviceComparison | DeviceComparisonV2) -> api.Comparison:
    return api.Comparison(
        previous_sha256=value.previous_sha256,
        current_sha256=value.current_sha256,
        device_changes=[
            api.DeviceChange(key=row.key, before=row.before, after=row.after, kind=row.kind)
            for row in value.device_changes
        ],
        index_order_changed=value.index_order_changed,
        summary_only=(
            value.previous_sha256 != value.current_sha256
            and not value.device_changes
            and not value.index_order_changed
            and not value.issues
        ),
        scope_changed=value.scope_changed,
        affected_ids={kind: list(ids) for kind, ids in value.affected_ids.items()},
        affected_keys=list(getattr(value, "affected_keys", ())),
        affected_exclusions=list(value.affected_exclusions),
        object_changes=[
            api.ObjectChange(
                object_type=row.object_type,
                object_id=row.object_id,
                before=row.before,
                after=row.after,
                key=getattr(row, "key", None),
            )
            for row in value.object_changes
        ],
        issues=list(value.issues),
    )


def _state(store, state, *, opening=False, project=True):
    comparison = state.comparison
    diagnostics = background_issues(store, state.working_copy)
    rejected = [entry for entry in diagnostics if entry.severity == "error"]
    if rejected:
        raise ApiError(422, rejected)
    unusable = comparison is not None and any(
        entry.code in {"BASELINE_MISSING", "IO_FAILED", "PATH_INVALID"} for entry in comparison.issues
    )
    permits = None
    if isinstance(state.working_copy, DraftV2) and state.review_result is not None:
        permits = list(state.review_result.permit_after)
    draft_state = api.DraftState(
        working_copy=state.working_copy,
        revision=state.revision,
        device_sha256=state.device_sha256,
        issues=[*state.issues, *diagnostics],
        comparison=_comparison(comparison) if comparison is not None else None,
        resolved_issues=list(state.resolved_issues),
        needs_reconcile=bool(
            opening
            and not state.read_only
            and comparison is not None
            and not unusable
            and (comparison.previous_sha256 != comparison.current_sha256)
        ),
        read_only=state.read_only,
        review_result=state.review_result,
        permits=permits,
    )
    return safe_draft_state(draft_state) if project else draft_state


def _require_safe_background(store, draft):
    rejected = [entry for entry in background_issues(store, draft) if entry.severity == "error"]
    if rejected:
        raise ApiError(422, rejected)


def _snapshot(store):
    try:
        return load_device_index(store.device_config)
    except TopologyError as exc:
        raise ApiError(503, exc.issues) from exc


def list_models(store: ModelStore):
    models = []
    findings = []
    if not store.root.exists():
        return api.ModelList(models=[], issues=[])
    for directory in sorted(store.root.iterdir()):
        if not re.fullmatch(r"(?:[a-z0-9][a-z0-9_-]{0,119}|~[0-9a-f]{64})", directory.name):
            continue
        if not (directory.is_dir() or directory.is_symlink() or directory.is_junction()):
            continue
        try:
            path = _safe_child(_safe_child(store.root, directory.name), "draft.json")
            data = strict_json(path.read_bytes())
            model_id = data.get("model_id") if isinstance(data, dict) else None
            if not isinstance(model_id, str) or store.model_directory(model_id) != directory:
                raise ValueError("Draft identity does not map to its directory")
            draft = store.read_stored_draft(model_id)
        except (OSError, ValueError, RecursionError) as exc:
            if isinstance(exc, TopologyError):
                findings.extend(
                    entry.model_copy(update={"object_id": directory.name}) for entry in exc.issues
                )
            else:
                findings.extend(
                    problem(
                        422,
                        "FORMAT_INVALID",
                        "/model_id",
                        "A model entry has no usable draft",
                        "Open the desired model by its known ID",
                    ).issues
                )
                findings[-1].object_id = directory.name
            continue
        models.append(
            api.ModelListItem(
                model_id=draft.model_id,
                name=draft.name,
                revision=draft.revision,
                schema_version=draft.schema_version,
                read_only=isinstance(draft, Draft),
            )
        )
    models.sort(key=lambda item: item.model_id)
    return api.ModelList(models=models, issues=safe_issues(findings))


def _matches(word, *values):
    return not word or any(word in value.casefold() for value in values)


def list_labels(store, q, plc, offset, limit):
    snapshot = _snapshot(store)
    word = (q or "").strip().casefold()
    items = []
    for label, keys in sorted(snapshot.by_label.items()):
        if not _matches(word, label):
            continue
        counts = Counter(key.plc for key in keys)
        if plc is not None and plc not in counts:
            continue
        items.append(
            api.DeviceLabel(
                process_area=label,
                point_count=len(keys),
                plc_counts=[
                    api.PlcCount(plc=name, point_count=count) for name, count in sorted(counts.items())
                ],
            )
        )
    return api.LabelPage(
        device_sha256=snapshot.sha256,
        total=len(items),
        items=items[offset : offset + limit],
        issues=safe_issues(snapshot.issues),
    )


def plc_names(source):
    if source is None:
        raise problem(
            404,
            "NOT_FOUND",
            "/plc-names",
            "No PLC name artifact is configured",
            "Start the editor with --plc-names to annotate PLC codes",
        )
    try:
        return read_plc_names(source)
    except TopologyError as exc:
        raise ApiError(503, exc.issues) from exc


def _config_conflict(expected, current, *, model_id=None, comparison=None, issues=()):
    fields = dict(expected_device_sha256=expected, current_device_sha256=current)
    if model_id is not None:
        fields["model_id"] = model_id
    if comparison is not None:
        fields.update(comparison=_comparison(comparison), working_copy=comparison.working_copy)
    conflict = api.Conflict(**fields)
    failure = problem(
        409,
        "CONFIG_CHANGED",
        "/device_sha256",
        "Device configuration differs from the observed digest",
        "Refresh the configuration and review the changes",
        object_type="device",
        conflict=conflict,
    )
    failure.issues.extend(issues)
    return failure


def list_points(store, label, expected, q, plc, offset, limit):
    snapshot = _snapshot(store)
    if expected != snapshot.sha256:
        raise _config_conflict(expected, snapshot.sha256)
    if label not in snapshot.by_label:
        raise problem(
            404,
            "LABEL_MISSING",
            "/process_area",
            "Exact source label is unavailable",
            "Refresh and select a label",
            object_type="device",
        )
    word = (q or "").strip().casefold()
    rows = [
        row
        for row in snapshot.rows
        if row.process_area == label
        and (plc is None or row.plc == plc)
        and _matches(word, row.tag, row.rb_index, row.plc)
    ]
    items = [
        api.DevicePoint(plc=row.plc, tag=row.tag, rb_index=row.rb_index)
        for row in rows[offset : offset + limit]
    ]
    return api.PointPage(
        device_sha256=snapshot.sha256,
        process_area=label,
        total=len(rows),
        items=items,
        issues=safe_issues(snapshot.issues),
    )


def _revision(expected, current, model_id):
    if expected != current:
        raise problem(
            409,
            "REVISION_CONFLICT",
            "/revision",
            "Draft revision differs from the saved revision",
            "Reopen the current draft before saving or validating",
            conflict=api.Conflict(
                model_id=model_id, expected_revision=expected, current_revision=current
            ),
        )


def _baseline_conflict(request, stored, issues, sha256=None, comparison=None):
    fields = dict(
        model_id=stored.model_id,
        expected_revision=request.expected_revision,
        current_revision=stored.revision,
        expected_device_sha256=request.expected_device_sha256,
    )
    if sha256 is not None:
        fields["current_device_sha256"] = sha256
    if comparison is not None:
        fields["comparison"] = _comparison(comparison)
    return ApiError(409, issues, api.Conflict(**fields))


def _trusted(store, request):
    try:
        stored = store.read_stored_draft(request.model_id)
        _revision(request.expected_revision, stored.revision, stored.model_id)
        stored = store.read_stored_draft(request.model_id, check_history=True)
        _revision(request.expected_revision, stored.revision, stored.model_id)
    except TopologyError as exc:
        raise topology_error(exc, model_id=request.model_id) from exc
    return stored


def _trusted_input(store, request):
    try:
        inspected = store.inspect_draft(request.model_id, expected_revision=request.expected_revision)
    except TopologyError as exc:
        raise topology_error(exc, model_id=request.model_id) from exc
    original, snapshot, finding = inspected.original, inspected.snapshot, inspected.baseline_issue
    if finding is not None:
        if finding.code != "BASELINE_MISSING":
            raise ApiError(503, [finding])
        if snapshot is not None:
            comparison = (
                reconcile_draft_v2(original, original, snapshot, incomparable=upgrade_issue_to_v2(finding))
                if isinstance(original, DraftV2)
                else reconcile_draft(original, original, snapshot, incomparable=finding)
            )
        else:
            comparison = None
        raise _baseline_conflict(
            request, original, [finding], snapshot.sha256 if snapshot else None, comparison
        )
    if snapshot is None:
        raise ApiError(503, inspected.device_issues)
    return original, snapshot


def _check_target(request):
    submitted = request.working_copy
    if submitted is None:
        return
    if submitted.get("model_id") != request.model_id:
        raise problem(
            422,
            "FORMAT_INVALID",
            "/model_id",
            "Draft identity differs from target",
            "Use the working copy opened for this model ID",
        )
    if submitted.get("document_type") == "release":
        raise problem(
            422,
            "FORMAT_INVALID",
            "/document_type",
            "An immutable release cannot be edited",
            "Use the draft opened for this model ID",
        )
    if "schema_version" not in submitted or not isinstance(submitted["schema_version"], str):
        parse_document(submitted)
    elif submitted["schema_version"] not in ("1.0", "2.0"):
        parse_document(submitted)


def _normalized(request, stored):
    if request.working_copy is None:
        return stored.model_copy(deep=True)
    edited = parse_document(request.working_copy)
    if not isinstance(edited, (Draft, DraftV2)):
        raise error("FORMAT_INVALID", "/document_type", "Expected a working draft",
                    "Use a draft for the editor")
    if edited.schema_version != stored.schema_version:
        raise error(
            "FORMAT_INVALID",
            "/schema_version",
            "Submitted schema_version differs from stored draft version",
            "Use explicit upgrade instead of altering schema_version directly",
        )
    _revision(edited.revision, stored.revision, stored.model_id)
    edited.device_sha256 = stored.device_sha256
    edited.device_index = list(stored.device_index)
    if isinstance(edited, DraftV2) and isinstance(stored, DraftV2):
        edited.migration = stored.migration.model_copy(deep=True) if stored.migration else None
        edited.baseline_boundary = stored.baseline_boundary.model_copy(deep=True)
    return edited


def _conflicting_edit(store, request, stored=None, snapshot=None):
    if stored is None:
        stored, snapshot = _trusted_input(store, request)
    try:
        edited = _normalized(request, stored)
    except TopologyError as exc:
        raise _config_conflict(
            request.expected_device_sha256,
            snapshot.sha256,
            model_id=stored.model_id,
            issues=exc.issues,
        ) from exc
    structure = (
        structural_issues_v2(edited) if isinstance(edited, DraftV2) else structural_issues(edited)
    )
    if structure:
        raise _config_conflict(
            request.expected_device_sha256,
            snapshot.sha256,
            model_id=stored.model_id,
            issues=structure,
        )
    comparison = (
        reconcile_draft_v2(stored, edited, snapshot)
        if isinstance(stored, DraftV2)
        else reconcile_draft(stored, edited, snapshot)
    )
    raise _config_conflict(
        request.expected_device_sha256,
        snapshot.sha256,
        model_id=stored.model_id,
        comparison=comparison,
        issues=comparison.issues,
    )


def _summary(resolution, snapshot):
    return api.MappingSummary(
        mappings=[
            api.MappingKeys(
                mapping_id=mid, keys=list(keys), valid=mid not in resolution.invalid_mappings
            )
            for mid, keys in sorted(resolution.mapping_keys.items())
        ],
        nodes=[
            api.NodeCount(node_id=nid, point_count=count)
            for nid, count in sorted(resolution.node_point_counts.items())
        ],
        owners=[
            api.Owners(key=key, mapping_ids=list(owners))
            for key, owners in sorted(resolution.key_owners.items(), key=lambda pair: key_order(pair[0]))
        ],
        unassigned_keys=list(resolution.unassigned_keys),
        excluded_keys=list(resolution.excluded_keys),
        label_counts=[
            api.LabelCount(
                process_area=label, bound_count=count, total_count=len(snapshot.by_label[label])
            )
            for label, count in sorted(resolution.label_bound_counts.items())
        ],
    )


def _validation(
    stored,
    snapshot,
    *,
    checklist,
    normalized=None,
    can_save=False,
    resolution=None,
    permission=None,
    review_result=None,
    permits=None,
    effective_review_keys=None,
):
    return safe_validation_state(api.ValidationState(
        model_id=stored.model_id,
        revision=stored.revision,
        device_sha256=snapshot.sha256,
        validated_draft=normalized,
        checklist=checklist,
        can_save=can_save,
        mapping_summary=_summary(resolution, snapshot) if resolution else None,
        permission=permission or api.Permission(state="invalid"),
        read_only=isinstance(stored, Draft),
        review_result=review_result,
        permits=list(permits) if permits is not None else None,
        effective_review_keys=list(effective_review_keys) if effective_review_keys is not None else None,
    ))


def _permission(checked):
    state = "invalid"
    if isinstance(checked, ModelValidationV2):
        has_any_permit = any(pv.node_ids for pv in checked.permits)
        if has_any_permit:
            state = "valid"
        elif checked.model.scope.purpose == "candidate" and not any(
            entry.code
            in {"SCOPE_OPEN", "BASELINE_CONFLICT", "BASELINE_MISSING", "PATH_INVALID", "CONFIG_CHANGED"}
            for entry in checked.issues
        ):
            state = "candidate"
    else:
        if checked.permitted_node_ids:
            state = "valid"
        elif checked.model.scope.purpose == "candidate" and not any(
            entry.code
            in {"SCOPE_OPEN", "BASELINE_CONFLICT", "BASELINE_MISSING", "PATH_INVALID", "CONFIG_CHANGED"}
            for entry in checked.issues
        ):
            state = "candidate"
    return api.Permission(
        state=state,
        node_ids=list(checked.permitted_node_ids),
        edge_ids=list(checked.permitted_edge_ids),
        exclusions=[
            api.EdgeExclusion(edge_id=eid, reason=reason)
            for eid, reason in sorted((checked.edge_exclusions or {}).items())
        ],
    )


def preview_edit(store, request):
    _check_target(request)
    stored, snapshot = _trusted_input(store, request)
    if request.expected_device_sha256 != snapshot.sha256:
        _conflicting_edit(store, request, stored, snapshot)
    return _preview_edit(store, request, stored, snapshot)


def _preview_edit(store, request, stored, snapshot):
    fields_set = request.model_fields_set
    has_v2_keys = (
        "confirm_keys" in fields_set
        or "withdraw_keys" in fields_set
        or request.confirm_keys is not None
        or request.withdraw_keys is not None
    )
    if isinstance(stored, Draft) and has_v2_keys:
        raise problem(
            422,
            "FORMAT_INVALID",
            "/confirm_keys" if ("confirm_keys" in fields_set or request.confirm_keys is not None) else "/withdraw_keys",
            "1.0 models reject 2.0 confirm_keys/withdraw_keys",
            "Upgrade the 1.0 model to 2.0 first",
        )

    parsed_ck = None
    parsed_wk = None
    if isinstance(stored, DraftV2):
        if request.confirm_keys is not None:
            parsed_ck = parse_object_keys(
                [k.model_dump(mode="python") if not isinstance(k, dict) else k for k in request.confirm_keys],
                field_name="confirm_keys",
            )
        if request.withdraw_keys is not None:
            parsed_wk = parse_object_keys(
                [k.model_dump(mode="python") if not isinstance(k, dict) else k for k in request.withdraw_keys],
                field_name="withdraw_keys",
            )

    try:
        edited = _normalized(request, stored)
    except TopologyError as exc:
        if any(
            entry.code in {"PATH_INVALID", "VERSION_UNSUPPORTED"}
            or entry.path in {"/document_type", "/model_id", "/schema_version"}
            for entry in exc.issues
        ):
            raise topology_error(exc) from exc
        empty_cl = (
            ChecklistV2(
                issues=sorted_issues_v2([upgrade_issue_to_v2(i) for i in exc.issues]),
                excluded=[],
                unassigned_keys=[],
            )
            if isinstance(stored, DraftV2)
            else Checklist(issues=exc.issues, excluded=[], unassigned_keys=[])
        )
        return _validation(stored, snapshot, checklist=empty_cl)

    diagnostics = background_issues(store, edited)
    if isinstance(edited, DraftV2) and isinstance(stored, DraftV2):
        diagnostics.extend(versioned_edit_issues_v2(stored, edited))
    rejected = [entry for entry in diagnostics if entry.severity == "error"]
    if rejected:
        raise ApiError(422, rejected)

    directory = _safe_child(store.model_directory(stored.model_id), "backgrounds")
    checked = validate_model(
        edited,
        snapshot,
        operation="preview",
        original=stored,
        background_root=directory,
        confirm_keys=parsed_ck,
        withdraw_keys=parsed_wk,
    )
    extra_bg = [upgrade_issue_to_v2(d) for d in diagnostics] if isinstance(stored, DraftV2) else diagnostics
    checklist = checked.checklist.model_copy(update={"issues": [*checked.issues, *extra_bg]})
    if checked.resolution is None:
        return _validation(stored, snapshot, checklist=checklist)
    if any(entry.code == "PATH_INVALID" for entry in checked.issues):
        raise ApiError(422, checked.issues)
    if any(entry.code == "BASELINE_MISSING" for entry in checked.issues):
        raise _baseline_conflict(request, stored, checked.issues, snapshot.sha256)
    return _validation(
        stored,
        snapshot,
        checklist=checklist,
        normalized=checked.model,
        can_save=checked.can_save and not isinstance(stored, Draft),
        resolution=checked.resolution,
        permission=_permission(checked),
        review_result=getattr(checked, "review_result", None),
        permits=getattr(checked, "permits", None),
        effective_review_keys=getattr(checked, "effective_review_keys", None),
    )


def preview_catalogs(store, request):
    edit = request.edit
    _check_target(edit)
    stored, snapshot = _trusted_input(store, edit)
    if edit.expected_device_sha256 != snapshot.sha256:
        _conflicting_edit(store, edit, stored, snapshot)
    if not isinstance(stored, DraftV2):
        raise topology_error(_model_read_only_error(edit.model_id), model_id=edit.model_id)
    if edit.confirm_keys or edit.withdraw_keys:
        raise problem(422, "FORMAT_INVALID", "/edit", "Catalog preview cannot confirm or withdraw objects",
                      "Submit a working copy without review actions")

    candidate = _normalized(edit, stored)
    catalog_update.validate_versions(stored, candidate)
    source = request.input
    targets = request.targets
    selected = catalog_update.select_catalogs(candidate, targets)
    collected_at = None
    if isinstance(source, api.CatalogCsvInput):
        rows = catalog_source.parse_csv(source.text)
        targets = {kind: target for kind, target in targets.items() if kind in rows}
        if not targets:
            raise problem(422, "FORMAT_INVALID", "/targets", "CSV contains no rows for a selected kind",
                          "Select a catalog kind present in the CSV")
    else:
        expected_kinds = set(catalog_source.QUERIES) if isinstance(source, api.CatalogPgInput) else {source.catalog_kind}
        if set(targets) != expected_kinds:
            raise problem(422, "FORMAT_INVALID", "/targets", "Catalog targets do not match the selected source",
                          "Select a target for each kind supplied by this source")
    if isinstance(source, api.CatalogPgInput):
        try:
            rows, collected_at = catalog_source.read_pg_snapshot()
        except catalog_source.SourceUnavailable:
            raise catalog_source_unavailable() from None

    changes = []
    for kind in sorted(targets):
        previous = selected[kind]
        catalog_id = targets[kind].catalog_id
        if isinstance(source, api.CatalogManualInput):
            catalog, diff = catalog_update.merge_manual(
                kind, catalog_id, previous,
                catalog_source.normalized_text(source.code, "/input/code"),
                catalog_source.normalized_text(source.label, "/input/label"),
                source.intent, source.evidence,
            )
        else:
            catalog, diff = catalog_update.merge_snapshot(
                candidate, kind, catalog_id, previous, rows[kind], source.kind,
            )
        if catalog is not None:
            candidate.catalogs.append(catalog)
        changes.extend(diff)

    catalog_update.validate_versions(stored, candidate)
    preview_edit_request = edit.model_copy(update={"working_copy": candidate.model_dump(mode="json")})
    validation = _preview_edit(store, preview_edit_request, stored, snapshot)
    # The original snapshot drives both merge and preflight. Check that the binding
    # is still current after source collection and validation.
    current, current_snapshot = _trusted_input(store, edit)
    if current_snapshot.sha256 != snapshot.sha256:
        _conflicting_edit(store, edit, current, current_snapshot)
    return api.CatalogPreviewResponse(
        candidate=candidate, changes=[
            api.CatalogChange.model_validate(change, from_attributes=True)
            for change in sorted(changes, key=lambda change: (change.kind, change.code or ""))
        ], source=source.kind, collected_at=collected_at, validation=validation,
    )


def preview_rules(store, request):
    edit = request.edit
    _check_target(edit)
    stored, snapshot = _trusted_input(store, edit)
    if edit.expected_device_sha256 != snapshot.sha256:
        _conflicting_edit(store, edit, stored, snapshot)
    if not isinstance(stored, DraftV2):
        raise topology_error(_model_read_only_error(edit.model_id), model_id=edit.model_id)
    if edit.confirm_keys or edit.withdraw_keys:
        raise problem(422, "FORMAT_INVALID", "/edit", "Rule preview cannot confirm or withdraw objects",
                      "Submit a working copy without review actions")
    validation = _preview_edit(store, edit, stored, snapshot)
    draft = validation.validated_draft
    if not isinstance(draft, DraftV2) or not validation.can_save:
        raise ApiError(422, validation.checklist.issues)
    idx = build_index_v2(draft)
    ids = request.applicability_ids
    if len(set(ids)) != len(ids) or any(identity not in idx.rule_applicability for identity in ids):
        raise problem(422, "FORMAT_INVALID", "/applicability_ids", "Expected unique existing applicability IDs",
                      "Select applicable conditions from the current working draft")
    applicability = [idx.rule_applicability[identity][1] for identity in ids]
    if any(ra.target != applicability[0].target for ra in applicability):
        raise problem(422, "FORMAT_INVALID", "/applicability_ids", "Conditions must belong to one target",
                      "Select conditions on the same target")
    effective = set(validation.effective_review_keys or ())
    conditions = []
    for ra in applicability:
        ref = ra.rule_ref
        rule = idx.rules[(ref.id, ref.version)][1] if ref else None
        coverage = rule.definition.coverage if rule is not None and rule.kind == "set" else None
        conditions.append(rule_sets.evaluate_condition(
            ra, rule, request.values,
            applicability_confirmed=PlainObjectKey(type="rule_applicability", id=ra.applicability_id) in effective,
            rule_confirmed=ref is not None and VersionedObjectKey(type="rule", id=ref.id, version=ref.version) in effective,
            coverage_confirmed=coverage is not None and all(
                VersionedObjectKey(type="catalog", id=cat.id, version=cat.version) in effective
                for cat in coverage.catalog_refs
            ),
        ))
    return api.RulePreviewResponse(
        model_id=draft.model_id, revision=draft.revision,
        result=rule_sets.intersect_conditions(conditions), conditions=conditions,
    )


def open_model(store, model_id):
    try:
        return _state(store, store.open_draft(model_id), opening=True)
    except TopologyError as exc:
        raise resource_error(store, model_id, exc) from exc


def resource_error(store, model_id, exc):
    missing_status = None
    if {entry.code for entry in exc.issues} == {"BASELINE_MISSING"}:
        missing_status = 409 if store.model_directory(model_id).exists() else 404
    return topology_error(exc, missing=missing_status, model_id=model_id)


def create_model(store, request):
    try:
        saved = store.create_draft(
            request.model_id,
            request.name,
            context=request.context,
            as_of=request.as_of,
            expected_revision=0,
            expected_device_sha256=request.expected_device_sha256,
            schema_version=request.schema_version,
        )
    except TopologyError as exc:
        if any(entry.object_type == "device" for entry in exc.issues):
            raise ApiError(503, exc.issues) from exc
        if any(entry.code == "CONFIG_CHANGED" for entry in exc.issues):
            raise _config_conflict(
                request.expected_device_sha256, exc.details["current_device_sha256"]
            ) from exc
        raise topology_error(exc, model_id=request.model_id) from exc
    return _state(store, saved)


def _check_versioned_save(original: DraftV2, edited: DraftV2) -> None:
    catalog_update.validate_versions(original, edited)
    findings = versioned_edit_issues_v2(original, edited)
    if findings:
        raise TopologyError(findings)


def save_model(store, request):
    # 1. Check cross-field confirm conflicts first (including explicit null fields via model_fields_set!)
    fields_set = request.model_fields_set
    has_confirm = "confirm" in fields_set or request.confirm is not None
    has_v2_keys = (
        "confirm_keys" in fields_set
        or "withdraw_keys" in fields_set
        or request.confirm_keys is not None
        or request.withdraw_keys is not None
    )
    if has_confirm and has_v2_keys:
        raise problem(
            422,
            "FORMAT_INVALID",
            "/confirm",
            "Cannot combine 1.0 confirm with 2.0 confirm_keys/withdraw_keys",
            "Use confirm_keys/withdraw_keys on 2.0 models",
        )
    # 2. Check submitted document identity, type, version & format FIRST (Spec §2.1 & B1-01)
    _check_target(request)
    if request.working_copy is not None:
        parsed_wc = parse_document(request.working_copy)
        if isinstance(parsed_wc, Draft) and has_v2_keys:
            raise problem(
                422,
                "FORMAT_INVALID",
                "/confirm_keys" if ("confirm_keys" in fields_set or request.confirm_keys is not None) else "/withdraw_keys",
                "1.0 models reject 2.0 confirm_keys/withdraw_keys",
                "Upgrade the 1.0 model to 2.0 first",
            )
        if isinstance(parsed_wc, DraftV2) and has_confirm:
            raise problem(
                422,
                "FORMAT_INVALID",
                "/confirm",
                "2.0 models reject legacy 1.0 confirm field",
                "Use confirm_keys with ObjectKey entries",
            )

    stored = _trusted(store, request)
    if isinstance(stored, Draft):
        if has_v2_keys:
            raise problem(
                422,
                "FORMAT_INVALID",
                "/confirm_keys" if ("confirm_keys" in fields_set or request.confirm_keys is not None) else "/withdraw_keys",
                "1.0 models reject 2.0 confirm_keys/withdraw_keys",
                "Upgrade the 1.0 model to 2.0 first",
            )
        raise topology_error(_model_read_only_error(request.model_id), model_id=request.model_id)

    if has_confirm:
        raise problem(
            422,
            "FORMAT_INVALID",
            "/confirm",
            "2.0 models reject legacy 1.0 confirm field",
            "Use confirm_keys with ObjectKey entries",
        )

    parsed_ck = (
        parse_object_keys(
            [k.model_dump(mode="python") if not isinstance(k, dict) else k for k in request.confirm_keys],
            field_name="confirm_keys",
        )
        if request.confirm_keys is not None
        else None
    )
    parsed_wk = (
        parse_object_keys(
            [k.model_dump(mode="python") if not isinstance(k, dict) else k for k in request.withdraw_keys],
            field_name="withdraw_keys",
        )
        if request.withdraw_keys is not None
        else None
    )

    try:
        edited = None if request.working_copy is None else _normalized(request, stored)
        if edited is not None:
            diagnostics = background_issues(store, edited)
            rejected = [entry for entry in diagnostics if entry.severity == "error"]
            if rejected:
                raise ApiError(422, rejected)
        saved = store.save_draft(
            request.model_id,
            edited,
            expected_revision=request.expected_revision,
            expected_device_sha256=request.expected_device_sha256,
            confirm_keys=parsed_ck,
            withdraw_keys=parsed_wk,
            idempotent_catalog_save=True,
            lock_in_check=_check_versioned_save,
        )
    except TopologyError as exc:
        if any(entry.code == "CONFIG_CHANGED" for entry in exc.issues):
            _conflicting_edit(store, request)
        if any(entry.code == "BASELINE_MISSING" for entry in exc.issues):
            raise _baseline_conflict(
                request,
                stored,
                exc.issues,
                exc.details.get("current_device_sha256"),
                exc.details.get("comparison"),
            ) from exc
        raise topology_error(exc, model_id=request.model_id) from exc
    return _state(store, saved)


class RecoveryTokens:
    """Process-local signatures over the recovery inputs observed under storage control."""

    def __init__(self):
        self.key = token_bytes(32)

    def _signature(self, model_id, binding):
        signed = json.dumps((model_id, binding)).encode("ascii")
        return digest(self.key, b"token:" + signed, sha256).hex()

    def issue(self, preview):
        action, model_id, draft, backup, counter, device, revision = preview.binding
        identity = json.dumps((action, model_id, draft, backup, counter, revision)).encode("ascii")
        version = digest(self.key, b"recovery:" + identity, sha256).hex()
        config = digest(self.key, b"device:" + identity + device.encode("ascii"), sha256).hex()
        binding = f"{version}.{config}"
        signature = self._signature(model_id, binding)
        return f"{binding}.{signature}"

    @staticmethod
    def expired():
        return problem(
            409,
            "REVISION_CONFLICT",
            "/restore_token",
            "Recovery preview is no longer current",
            "Preview recovery again",
        )

    def verify_signature(self, token, model_id):
        binding, _, signature = token.rpartition(".")
        if len(token) != 194 or not token.isascii() or not compare_digest(
            signature, self._signature(model_id, binding)
        ):
            raise self.expired()
        return binding

    def verify(self, binding, preview):
        version, config = binding.split(".")
        expected_version, expected_config, _ = self.issue(preview).split(".")
        if not compare_digest(version, expected_version):
            raise self.expired()
        if not compare_digest(config, expected_config):
            raise problem(
                409,
                "CONFIG_CHANGED",
                "/restore_token",
                "Configuration changed after preview",
                "Preview recovery again",
            )


def preview_recovery(store, model_id, tokens):
    try:
        preview = store.preview_recovery(model_id)
    except TopologyError as exc:
        raise resource_error(store, model_id, exc) from exc
    backup = _state(store, preview.backup, opening=True, project=False) if preview.backup else None
    rebuild = _state(store, preview.rebuild_preview, project=False) if preview.rebuild_preview else None
    token = None
    if not preview.read_only and (
        backup is None or not any(entry.code == "BASELINE_MISSING" for entry in backup.issues)
    ):
        token = tokens.issue(preview)
    return safe_recovery_state(api.RecoveryState(
        model_id=model_id,
        action=preview.action,
        backup=backup,
        rebuild_preview=rebuild,
        issues=list(preview.issues),
        restore_token=token,
        read_only=preview.read_only,
    ))


def apply_recovery(store, request, tokens):
    # Check 1.0 read-only before token expiration so valid 1.0 returns MODEL_READ_ONLY!
    try:
        preview = store.preview_recovery(request.model_id)
        if preview.read_only:
            raise _model_read_only_error(request.model_id)
    except TopologyError as exc:
        raise resource_error(store, request.model_id, exc) from exc

    binding = tokens.verify_signature(request.restore_token, request.model_id)

    def verify(live_preview):
        tokens.verify(binding, live_preview)
        state = live_preview.backup or live_preview.rebuild_preview
        _require_safe_background(store, state.working_copy)

    try:
        saved = store.apply_recovery(request.model_id, verify)
    except TopologyError as exc:
        raise resource_error(store, request.model_id, exc) from exc
    return _state(store, saved)


def _publication_error(store, request, exc):
    if any(entry.code == "CONFIG_CHANGED" for entry in exc.issues):
        comparison = exc.details["comparison"]
        expected = exc.details["expected_device_sha256"]
        current = exc.details["current_device_sha256"]
        return _config_conflict(
            expected, current, model_id=request.model_id, comparison=comparison, issues=comparison.issues
        )
    return resource_error(store, request.model_id, exc)


def preview_export(store, request):
    try:
        checked, device_sha256 = store.preview_publish(
            request.model_id,
            request.expected_revision,
            expected_device_sha256=request.expected_device_sha256,
        )
    except TopologyError as exc:
        raise _publication_error(store, request, exc) from exc
    draft = checked.model
    diagnostics = background_issues(store, draft)
    extra_bg = [upgrade_issue_to_v2(d) for d in diagnostics] if isinstance(draft, DraftV2) else diagnostics
    checklist = checked.checklist.model_copy(update={"issues": [*checked.issues, *extra_bg]})
    return safe_export_preview(api.ExportPreview(
        model_id=draft.model_id,
        revision=draft.revision,
        device_sha256=device_sha256,
        scope=draft.scope,
        checklist=checklist,
        permission=_permission(checked),
        can_publish=checked.can_publish and not any(entry.severity == "error" for entry in diagnostics),
        permits=list(checked.permits) if isinstance(checked, ModelValidationV2) else None,
    ))


def export_model(store, request):
    try:
        release = store.publish(
            request.model_id,
            request.expected_revision,
            expected_device_sha256=request.expected_device_sha256,
            check_background=lambda draft: _require_safe_background(store, draft),
        )
    except TopologyError as exc:
        raise _publication_error(store, request, exc) from exc
    return api.ExportReceipt(
        model_id=release.model_id,
        revision=release.revision,
        scope=release.scope,
        device_sha256=release.device_sha256,
        published_at=release.published_at,
        checklist=safe_release_checklist(release),
    )


def release_view(release):
    checked = validate_model(release, operation="replay")
    checklist = safe_release_checklist(release)
    effective = getattr(checked, "effective_review_keys", None)
    return safe_release_state(api.ReleaseState(
        release_view=release.model_copy(update={"checklist": checklist}),
        permission=_permission(checked),
        permits=list(release.freeze.permits) if isinstance(release, ReleaseV2) else None,
        effective_review_keys=list(effective) if effective is not None else None,
    ))


def preview_upgrade(store, request: api.UpgradePreviewRequest) -> api.UpgradePreviewResponse:
    try:
        preview = store.preview_upgrade(
            source_model_id=request.source_model_id,
            source_kind=request.source_kind,
            source_revision=request.source_revision,
            target_model_id=request.target_model_id,
            request_id=request.request_id,
        )
    except TopologyError as exc:
        raise topology_error(exc, model_id=request.source_model_id) from exc
    return api.UpgradePreviewResponse(
        binding=preview.binding,
        preview_sha256=preview.preview_sha256,
        differences=preview.differences,
        can_apply=preview.can_apply,
        issues=safe_issues(preview.issues),  # type: ignore[arg-type]
    )


def apply_upgrade(store, request: api.UpgradeApplyRequest) -> api.UpgradeApplyResponse:
    try:
        result = store.apply_upgrade(request.binding, request.preview_sha256)
    except TopologyError as exc:
        target_id = request.binding.get("target_model_id") if isinstance(request.binding, dict) else None
        raise topology_error(exc, model_id=target_id) from exc
    return api.UpgradeApplyResponse(
        target_model_id=result.target_model_id,
        initial_revision=result.initial_revision,
        initial_draft_sha256=result.initial_draft_sha256,
        current_revision=result.current_revision,
        issues=safe_issues(result.issues),  # type: ignore[arg-type]
    )
