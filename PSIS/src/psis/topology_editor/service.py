"""Project E1 draft and device decisions into the editor HTTP contract."""

from collections import Counter
from hashlib import sha256
from hmac import compare_digest, digest
import json
import re
from secrets import token_bytes

from psis.topology import ModelStore, load_device_index, parse_document, validate_model
from psis.topology.model import SCHEMA_VERSION, Checklist, Draft, TopologyError, error, key_order, strict_json
from psis.topology.review import DeviceComparison, reconcile_draft
from psis.topology.storage import _safe_child
from psis.topology.structure import structural_issues

from . import contracts as api
from .plc_names import read_plc_names
from .backgrounds import background_issues
from .errors import ApiError, problem, safe_issues, safe_release_checklist, topology_error


def _comparison(value: DeviceComparison) -> api.Comparison:
    return api.Comparison(
        previous_sha256=value.previous_sha256,
        current_sha256=value.current_sha256,
        device_changes=[api.DeviceChange(key=row.key, before=row.before, after=row.after, kind=row.kind)
                        for row in value.device_changes],
        index_order_changed=value.index_order_changed,
        summary_only=(value.previous_sha256 != value.current_sha256 and not value.device_changes
                      and not value.index_order_changed and not value.issues),
        scope_changed=value.scope_changed,
        affected_ids={kind: list(ids) for kind, ids in value.affected_ids.items()},
        affected_exclusions=list(value.affected_exclusions),
        object_changes=[api.ObjectChange(object_type=row.object_type, object_id=row.object_id,
                                         before=row.before, after=row.after)
                        for row in value.object_changes],
        issues=safe_issues(value.issues),
    )


def _state(store, state, *, opening=False):
    comparison = state.comparison
    diagnostics = background_issues(store, state.working_copy)
    rejected = [entry for entry in diagnostics if entry.severity == "error"]
    if rejected:
        raise ApiError(422, rejected)
    unusable = comparison is not None and any(
        entry.code in {"BASELINE_MISSING", "IO_FAILED", "PATH_INVALID"} for entry in comparison.issues
    )
    return api.DraftState(
        working_copy=state.working_copy, revision=state.revision,
        device_sha256=state.device_sha256, issues=safe_issues([*state.issues, *diagnostics]),
        comparison=_comparison(comparison) if comparison is not None else None,
        resolved_issues=safe_issues(state.resolved_issues),
        needs_reconcile=bool(opening and comparison is not None and not unusable and (
            comparison.previous_sha256 != comparison.current_sha256
        )),
    )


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
                findings.extend(entry.model_copy(update={"object_id": directory.name})
                                for entry in exc.issues)
            else:
                findings.extend(problem(422, "FORMAT_INVALID", "/model_id",
                                        "A model entry has no usable draft",
                                        "Open the desired model by its known ID").issues)
                findings[-1].object_id = directory.name
            continue
        models.append(api.ModelListItem(model_id=draft.model_id, name=draft.name, revision=draft.revision))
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
        items.append(api.DeviceLabel(
            process_area=label, point_count=len(keys),
            plc_counts=[api.PlcCount(plc=name, point_count=count)
                        for name, count in sorted(counts.items())],
        ))
    return api.LabelPage(device_sha256=snapshot.sha256, total=len(items),
                         items=items[offset:offset + limit], issues=safe_issues(snapshot.issues))


def plc_names(source):
    """Display-only PLC name map; 404 when the artifact was never configured."""
    if source is None:
        raise problem(404, "NOT_FOUND", "/plc-names", "No PLC name artifact is configured",
                      "Start the editor with --plc-names to annotate PLC codes")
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
    failure = problem(409, "CONFIG_CHANGED", "/device_sha256",
                      "Device configuration differs from the observed digest",
                      "Refresh the configuration and review the changes",
                      object_type="device", conflict=conflict)
    failure.issues.extend(issues)
    return failure


def list_points(store, label, expected, q, plc, offset, limit):
    snapshot = _snapshot(store)
    if expected != snapshot.sha256:
        raise _config_conflict(expected, snapshot.sha256)
    if label not in snapshot.by_label:
        raise problem(404, "LABEL_MISSING", "/process_area", "Exact source label is unavailable",
                      "Refresh and select a label", object_type="device")
    word = (q or "").strip().casefold()
    rows = [
        row for row in snapshot.rows
        if row.process_area == label and (plc is None or row.plc == plc)
        and _matches(word, row.tag, row.rb_index, row.plc)
    ]
    items = [api.DevicePoint(plc=row.plc, tag=row.tag, rb_index=row.rb_index)
             for row in rows[offset:offset + limit]]
    return api.PointPage(device_sha256=snapshot.sha256, process_area=label,
                         total=len(rows), items=items, issues=safe_issues(snapshot.issues))


def _revision(expected, current, model_id):
    if expected != current:
        raise problem(409, "REVISION_CONFLICT", "/revision", "Draft revision differs from the saved revision",
                      "Reopen the current draft before saving or validating",
                      conflict=api.Conflict(model_id=model_id, expected_revision=expected,
                                            current_revision=current))


def _baseline_conflict(request, stored, issues, sha256=None, comparison=None):
    fields = dict(model_id=stored.model_id, expected_revision=request.expected_revision,
                  current_revision=stored.revision, expected_device_sha256=request.expected_device_sha256)
    if sha256 is not None:
        fields["current_device_sha256"] = sha256
    if comparison is not None:
        fields["comparison"] = _comparison(comparison)
    return ApiError(409, issues, api.Conflict(**fields))


def _trusted(store, request):
    try:
        stored = store.read_stored_draft(request.model_id)
        _revision(request.expected_revision, stored.revision, stored.model_id)
        # Same E1 history checks as the writer. This read never creates a lock file.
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
        comparison = (reconcile_draft(original, original, snapshot, incomparable=finding)
                      if snapshot is not None else None)
        raise _baseline_conflict(request, original, [finding], snapshot.sha256 if snapshot else None,
                                 comparison)
    if snapshot is None:
        raise ApiError(503, inspected.device_issues)
    return original, snapshot


def _check_target(request):
    submitted = request.working_copy
    if submitted.get("model_id") != request.model_id:
        raise problem(422, "FORMAT_INVALID", "/model_id", "Draft identity differs from target",
                      "Use the working copy opened for this model ID")
    if submitted.get("document_type") == "release":
        raise problem(422, "FORMAT_INVALID", "/document_type", "An immutable release cannot be edited",
                      "Use the draft opened for this model ID")
    if "schema_version" in submitted and submitted["schema_version"] != SCHEMA_VERSION:
        parse_document(submitted)


def _normalized(request, stored):
    edited = parse_document(request.working_copy)
    if not isinstance(edited, Draft):
        raise error("FORMAT_INVALID", "/document_type", "Expected a working draft",
                    "Use a draft for the editor")
    _revision(edited.revision, stored.revision, stored.model_id)
    edited.device_sha256 = stored.device_sha256
    edited.device_index = list(stored.device_index)
    return edited


def _conflicting_edit(store, request, stored=None, snapshot=None):
    # A failed final E1 check may have already allocated a new number and
    # changed confirmation flags. Rebuild from the actual stored revision and
    # the user's untouched edit, without carrying the failed confirm request.
    if stored is None:
        stored, snapshot = _trusted_input(store, request)
    try:
        edited = _normalized(request, stored)
    except TopologyError as exc:
        raise _config_conflict(request.expected_device_sha256, snapshot.sha256,
                               model_id=stored.model_id, issues=exc.issues) from exc
    structure = structural_issues(edited)
    if structure:
        raise _config_conflict(request.expected_device_sha256, snapshot.sha256,
                               model_id=stored.model_id, issues=structure)
    comparison = reconcile_draft(stored, edited, snapshot)
    raise _config_conflict(request.expected_device_sha256, snapshot.sha256, model_id=stored.model_id,
                           comparison=comparison, issues=comparison.issues)


def _summary(resolution, snapshot):
    return api.MappingSummary(
        mappings=[api.MappingKeys(mapping_id=mid, keys=list(keys),
                                  valid=mid not in resolution.invalid_mappings)
                  for mid, keys in sorted(resolution.mapping_keys.items())],
        nodes=[api.NodeCount(node_id=nid, point_count=count)
               for nid, count in sorted(resolution.node_point_counts.items())],
        owners=[api.Owners(key=key, mapping_ids=list(owners))
                for key, owners in sorted(resolution.key_owners.items(), key=lambda pair: key_order(pair[0]))],
        unassigned_keys=list(resolution.unassigned_keys), excluded_keys=list(resolution.excluded_keys),
        label_counts=[api.LabelCount(process_area=label, bound_count=count,
                                     total_count=len(snapshot.by_label[label]))
                      for label, count in sorted(resolution.label_bound_counts.items())],
    )


def _validation(stored, snapshot, *, checklist, normalized=None, can_save=False, resolution=None,
                permission=None):
    return api.ValidationState(
        model_id=stored.model_id, revision=stored.revision, device_sha256=snapshot.sha256,
        validated_draft=normalized,
        checklist=checklist.model_copy(update={"issues": safe_issues(checklist.issues)}),
        can_save=can_save, mapping_summary=_summary(resolution, snapshot) if resolution else None,
        permission=permission or api.Permission(state="invalid"),
    )


def preview_edit(store, request):
    _check_target(request)
    stored, snapshot = _trusted_input(store, request)
    if request.expected_device_sha256 != snapshot.sha256:
        _conflicting_edit(store, request, stored, snapshot)
    try:
        edited = _normalized(request, stored)
    except TopologyError as exc:
        if any(entry.code in {"PATH_INVALID", "VERSION_UNSUPPORTED"} or
               entry.path in {"/document_type", "/model_id"} for entry in exc.issues):
            raise topology_error(exc) from exc
        return _validation(stored, snapshot, checklist=Checklist(
            issues=exc.issues, excluded=[], unassigned_keys=[],
        ))
    diagnostics = background_issues(store, edited)
    rejected = [entry for entry in diagnostics if entry.severity == "error"]
    if rejected:
        raise ApiError(422, rejected)
    directory = _safe_child(store.model_directory(stored.model_id), "backgrounds")
    checked = validate_model(edited, snapshot, operation="preview", original=stored,
                             background_root=directory)
    checklist = checked.checklist.model_copy(update={"issues": [*checked.issues, *diagnostics]})
    if checked.resolution is None:
        return _validation(stored, snapshot, checklist=checklist)
    if any(entry.code == "PATH_INVALID" for entry in checked.issues):
        raise ApiError(422, checked.issues)
    if any(entry.code == "BASELINE_MISSING" for entry in checked.issues):
        raise _baseline_conflict(request, stored, checked.issues, snapshot.sha256)
    assert isinstance(checked.model, Draft)
    return _validation(stored, snapshot, checklist=checklist, normalized=checked.model,
                       can_save=checked.can_save, resolution=checked.resolution, permission=_permission(checked))


def _permission(checked):
    state = "invalid"
    if checked.permitted_node_ids:
        state = "valid"
    elif checked.model.scope.purpose == "candidate" and not any(
        entry.code in {"SCOPE_OPEN", "BASELINE_CONFLICT", "BASELINE_MISSING", "PATH_INVALID", "CONFIG_CHANGED"}
        for entry in checked.issues
    ):
        state = "candidate"
    return api.Permission(
        state=state, node_ids=list(checked.permitted_node_ids),
        edge_ids=list(checked.permitted_edge_ids),
        exclusions=[api.EdgeExclusion(edge_id=eid, reason=reason)
                    for eid, reason in sorted((checked.edge_exclusions or {}).items())],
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
        saved = store.create_draft(request.model_id, request.name, context=request.context,
                                   as_of=request.as_of, expected_revision=0,
                                   expected_device_sha256=request.expected_device_sha256)
    except TopologyError as exc:
        if any(entry.object_type == "device" for entry in exc.issues):
            raise ApiError(503, exc.issues) from exc
        if any(entry.code == "CONFIG_CHANGED" for entry in exc.issues):
            raise _config_conflict(request.expected_device_sha256,
                                   exc.details["current_device_sha256"]) from exc
        raise topology_error(exc, model_id=request.model_id) from exc
    return _state(store, saved)


def save_model(store, request):
    _check_target(request)
    stored = _trusted(store, request)
    try:
        edited = _normalized(request, stored)
        diagnostics = background_issues(store, edited)
        rejected = [entry for entry in diagnostics if entry.severity == "error"]
        if rejected:
            raise ApiError(422, rejected)
        saved = store.save_draft(
            request.model_id, edited, expected_revision=request.expected_revision,
            expected_device_sha256=request.expected_device_sha256,
            confirm=request.confirm.model_dump(exclude_unset=True),
        )
    except TopologyError as exc:
        if any(entry.code == "CONFIG_CHANGED" for entry in exc.issues):
            _conflicting_edit(store, request)
        if any(entry.code == "BASELINE_MISSING" for entry in exc.issues):
            raise _baseline_conflict(request, stored, exc.issues,
                                     exc.details.get("current_device_sha256"),
                                     exc.details.get("comparison")) from exc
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
        return problem(409, "REVISION_CONFLICT", "/restore_token", "Recovery preview is no longer current",
                       "Preview recovery again")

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
            raise problem(409, "CONFIG_CHANGED", "/restore_token", "Configuration changed after preview",
                          "Preview recovery again")


def preview_recovery(store, model_id, tokens):
    try:
        preview = store.preview_recovery(model_id)
    except TopologyError as exc:
        raise resource_error(store, model_id, exc) from exc
    backup = _state(store, preview.backup, opening=True) if preview.backup else None
    rebuild = _state(store, preview.rebuild_preview) if preview.rebuild_preview else None
    token = None
    if backup is None or not any(entry.code == "BASELINE_MISSING" for entry in backup.issues):
        token = tokens.issue(preview)
    return api.RecoveryState(model_id=model_id, action=preview.action, backup=backup,
                             rebuild_preview=rebuild, issues=safe_issues(preview.issues), restore_token=token)


def apply_recovery(store, request, tokens):
    binding = tokens.verify_signature(request.restore_token, request.model_id)

    def verify(preview):
        tokens.verify(binding, preview)
        state = preview.backup or preview.rebuild_preview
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
        return _config_conflict(expected, current, model_id=request.model_id,
                                comparison=comparison, issues=comparison.issues)
    return resource_error(store, request.model_id, exc)


def preview_export(store, request):
    try:
        checked, device_sha256 = store.preview_publish(request.model_id, request.expected_revision,
                                                       expected_device_sha256=request.expected_device_sha256)
    except TopologyError as exc:
        raise _publication_error(store, request, exc) from exc
    draft = checked.model
    diagnostics = background_issues(store, draft)
    checklist = checked.checklist.model_copy(update={"issues": safe_issues([*checked.issues, *diagnostics])})
    return api.ExportPreview(model_id=draft.model_id, revision=draft.revision, device_sha256=device_sha256,
                             scope=draft.scope, checklist=checklist, permission=_permission(checked),
                             can_publish=checked.can_publish and not any(
                                 entry.severity == "error" for entry in diagnostics
                             ))


def export_model(store, request):
    try:
        release = store.publish(
            request.model_id, request.expected_revision, expected_device_sha256=request.expected_device_sha256,
            check_background=lambda draft: _require_safe_background(store, draft),
        )
    except TopologyError as exc:
        raise _publication_error(store, request, exc) from exc
    return api.ExportReceipt(model_id=release.model_id, revision=release.revision, scope=release.scope,
                             device_sha256=release.device_sha256, published_at=release.published_at,
                             checklist=safe_release_checklist(release))


def release_view(release):
    checked = validate_model(release, operation="replay")
    checklist = safe_release_checklist(release)
    return api.ReleaseState(release_view=release.model_copy(update={"checklist": checklist}),
                            permission=_permission(checked))
