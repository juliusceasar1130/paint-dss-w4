"""B2-A offline acceptance: effective_review_keys, Comparison keys, nested
diagnostic safe projection, and the dual-version contract generator."""

from copy import deepcopy
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

from psis.topology import (
    ModelStore,
    compute_release_v2_content_sha256,
    load_device_index,
    parse_document,
)
from psis.topology.model import Issue, issue
from psis.topology.model_v2 import (
    IssueV2,
    PermitDecision,
    PermitView,
    PlainObjectKey,
    PurposePermissionKey,
    ReviewResult,
    StorageExitStatus,
    VersionedObjectKey,
    object_key_order,
)
from psis.topology.review import reconcile_draft
from psis.topology.review_v2 import reconcile_draft_v2
from psis.topology.storage import DraftState as StorageDraftState
from psis.topology.validation_v2 import validate_model_v2
from psis.topology_editor import contracts as api, service
from psis.topology_editor.app import create_app
from psis.topology_editor.errors import _safe_pointer, safe_issues, safe_release_state

from test_topology_editor import _broken_model, running_editor
from topology_v2_helpers import V2Builder, demo_v2_dict, write_v2_model

FIXTURES = Path(__file__).parent / "fixtures" / "topology"
PSIS_ROOT = Path(__file__).resolve().parents[1]
SENSITIVE = "C:\\private\\source-file.json"


@pytest.fixture
def editor(tmp_path):
    root = tmp_path / "models"
    config = tmp_path / "devices.json"
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text('<script src="/assets/main.js"></script>', encoding="utf-8")
    (static / "assets" / "main.js").write_bytes(b'console.log("offline");')
    with running_editor(root, config, static) as client:
        client.load_device("demo")
        client.put_fixture("demo")
        yield client


def _key_order_json(key):
    return (key["type"], key["id"], key.get("purpose") or "", key.get("version") or 0)


# ---------------------------------------------------------------------------
# §8.2 item 1: effective_review_keys
# ---------------------------------------------------------------------------

def test_validate_model_v2_effective_keys_sorted_and_present():
    draft = parse_document(demo_v2_dict())
    snapshot = load_device_index((FIXTURES / "demo_device.json").read_bytes())
    checked = validate_model_v2(draft, snapshot, operation="preview")
    assert checked.effective_review_keys is not None
    assert isinstance(checked.effective_review_keys, tuple)
    assert list(checked.effective_review_keys) == sorted(
        checked.effective_review_keys, key=object_key_order)


def test_validate_model_v2_effective_keys_none_on_input_block():
    checked = validate_model_v2(
        {"schema_version": "2.0", "document_type": "draft", "model_id": "x"}, None)
    assert checked.model is None
    assert checked.effective_review_keys is None


def test_http_validate_2_0_returns_effective_review_keys(editor):
    status, state = editor.validate(editor.edit())
    assert status == 200, state
    assert "effective_review_keys" in state
    assert isinstance(state["effective_review_keys"], list)
    assert state["effective_review_keys"] == sorted(
        state["effective_review_keys"], key=_key_order_json)


def test_http_validate_1_0_effective_review_keys_is_null(editor):
    editor.put_fixture("demo", model_id="demo-v1", version="1.0")
    edit = editor.edit("demo-v1")
    status, state = editor.validate(edit)
    assert status == 200, state
    assert state["effective_review_keys"] is None


def test_http_release_state_effective_review_keys_and_permits(editor):
    edit = editor.edit()
    assert editor.save(edit)[1]["revision"] == 5
    assert editor.publish(editor.publish_request())[0] == 201
    status, viewed = editor.release(revision=5)
    assert status == 200, viewed
    assert isinstance(viewed["effective_review_keys"], list)
    assert viewed["effective_review_keys"] == sorted(
        viewed["effective_review_keys"], key=_key_order_json)
    assert viewed["permits"] == viewed["release_view"]["freeze"]["permits"]


# ---------------------------------------------------------------------------
# §8.2 item 8: Comparison complete keys
# ---------------------------------------------------------------------------

def test_reconcile_draft_v2_object_change_key_and_affected_keys():
    original = parse_document(demo_v2_dict())
    edited_doc = deepcopy(demo_v2_dict())
    for node in edited_doc["nodes"]:
        if node["node_id"] == "b":
            node["line"] = "9"
    edited = parse_document(edited_doc)
    snapshot = load_device_index((FIXTURES / "demo_device.json").read_bytes())
    comparison = reconcile_draft_v2(original, edited, snapshot)
    node_change = next(
        row for row in comparison.object_changes
        if row.object_type == "node" and row.object_id == "b")
    assert node_change.key == PlainObjectKey(type="node", id="b")
    assert PlainObjectKey(type="node", id="b") in comparison.affected_keys
    assert list(comparison.affected_keys) == sorted(
        comparison.affected_keys, key=object_key_order)


def test_http_open_comparison_carries_complete_keys(editor):
    editor.load_device("demo", lambda rows: rows.pop(0))
    state = editor.open("demo")
    comparison = state["comparison"]
    assert comparison is not None
    assert comparison["object_changes"], "expected non-empty object_changes"
    assert comparison["affected_keys"], "expected non-empty affected_keys"
    assert isinstance(comparison["affected_keys"], list)
    for row in comparison["object_changes"]:
        assert "key" in row
        if row["key"] is not None:
            assert row["key"]["type"] == row["object_type"]
            assert row["key"]["id"] == row["object_id"]


# ---------------------------------------------------------------------------
# §8.2 item 4: nested diagnostic safe projection
# ---------------------------------------------------------------------------

def test_safe_issues_cleans_suggestion_message_and_pointer():
    entry = IssueV2(
        severity="error", code="CUSTOM_LEAK", object_type="node", object_id="n1",
        path="/nodes/0/name", message=f"bad value {SENSITIVE} <script>alert(1)</script>",
        suggestion=f"open {SENSITIVE} token=abc", related_ids=["n1"],
        keys=[{"plc": "DEMO", "tag": "A"}], source_paths=[SENSITIVE, "/nodes/0/name"],
        purpose="production", version=2,
        related_objects=[PurposePermissionKey(type="purpose_permission", id="e1", purpose="storage")],
        witness_edge_ids=["e1", "e2"], reason="stopped_spray")
    cleaned = safe_issues([entry])[0]
    dumped = json.dumps(cleaned.model_dump(mode="json"))
    assert "source-file.json" not in dumped
    assert "<script>" not in dumped
    assert "token=abc" not in dumped
    assert cleaned.code == "CUSTOM_LEAK"
    assert cleaned.object_id == "n1"
    assert cleaned.purpose == "production"
    assert cleaned.version == 2
    assert cleaned.related_objects[0].id == "e1"
    assert cleaned.witness_edge_ids == ["e1", "e2"]
    assert cleaned.reason == "stopped_spray"
    assert cleaned.source_paths[0] == ""  # absolute filesystem path: not a safe pointer
    assert cleaned.source_paths[1] == "/nodes/0/name"


def test_safe_issues_public_code_replaces_message_and_suggestion():
    entry = issue("FORMAT_INVALID", "model", None, "/model_id", f"bad {SENSITIVE}", f"see {SENSITIVE}")
    cleaned = safe_issues([entry])[0]
    assert "source-file.json" not in json.dumps(cleaned.model_dump(mode="json"))
    assert cleaned.message != entry.message
    assert cleaned.suggestion != entry.suggestion


def test_safe_issues_keeps_legitimate_reason_codes_and_text():
    entry = issue("REVIEW_REQUIRED", "edge", "e1", "/edges/0",
                  "Required binding reviews are incomplete",
                  "Confirm device mappings, then nodes, then edge endpoints")
    cleaned = safe_issues([entry])[0]
    assert cleaned.message == "Required binding reviews are incomplete"
    assert cleaned.suggestion == "Confirm device mappings, then nodes, then edge endpoints"


def test_safe_release_state_projects_nested_permit_reasons(editor):
    # Frozen replay integrity forbids tampering with freeze.permits on disk, so
    # the nested projection is exercised on the display copy built by service.
    edit = editor.edit()
    assert editor.save(edit)[1]["revision"] == 5
    assert editor.publish(editor.publish_request())[0] == 201
    target = editor.root / "demo" / "releases" / "5.json"
    original = target.read_bytes()
    release = parse_document(original)
    leak = IssueV2(
        severity="error", code="CUSTOM_LEAK", object_type="edge", object_id="e1",
        path="/edges/0", message=f"leak {SENSITIVE}", suggestion=f"open {SENSITIVE}",
        source_paths=[SENSITIVE], witness_edge_ids=["e1"], reason="stopped_spray")
    first = release.freeze.permits[0]
    decision = first.decisions[0]
    tampered_view = first.model_copy(update={
        "decisions": [decision.model_copy(update={"reasons": [*decision.reasons, leak]})],
    })
    tampered_release = release.model_copy(update={
        "freeze": release.freeze.model_copy(update={
            "permits": [tampered_view, *release.freeze.permits[1:]]}),
    })
    projected = safe_release_state(api.ReleaseState(
        release_view=tampered_release,
        permission=api.Permission(state="invalid"),
        permits=list(tampered_release.freeze.permits)))
    dumped = json.dumps(projected.model_dump(mode="json"))
    assert "source-file.json" not in dumped
    assert projected.permits == projected.release_view.freeze.permits
    reasons = projected.release_view.freeze.permits[0].decisions[0].reasons
    assert any(r.reason == "stopped_spray" and r.witness_edge_ids == ["e1"] for r in reasons)
    # The frozen original bytes and download are untouched by the projection.
    assert target.read_bytes() == original
    assert editor.release(revision=5, download=True) == (200, original)


# ---------------------------------------------------------------------------
# §8.2 item 5: OpenAPI UpgradeBinding narrowing + dual-version generator
# ---------------------------------------------------------------------------

def test_openapi_binding_ref_and_release_schemas():
    app = create_app(PSIS_ROOT / "tests/fixtures/topology",
                     PSIS_ROOT / "tests/fixtures/topology/demo_device.json")
    schemas = app.openapi()["components"]["schemas"]
    assert schemas["UpgradeApplyRequest"]["properties"]["binding"] == {
        "$ref": "#/components/schemas/UpgradeBinding"}
    assert "UpgradeBinding" in schemas
    assert "Release" in schemas and "ReleaseV2" in schemas
    assert "DraftV2" in schemas and "ReleaseV2" in schemas


def test_upgrade_apply_request_runtime_binding_stays_open_dict():
    assert api.UpgradeApplyRequest.model_fields["binding"].annotation == dict[str, object] or \
        str(api.UpgradeApplyRequest.model_fields["binding"].annotation).startswith("dict")


def _load_check_contract():
    path = PSIS_ROOT / "ui/topology_editor/check_contract.py"
    spec = importlib.util.spec_from_file_location("check_contract", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_check_contract_generates_dual_version_types():
    module = _load_check_contract()
    generated = module.generate()
    for name in ("Draft", "DraftV2", "Release", "ReleaseV2", "Scope", "ScopeV2",
                 "ObjectKey", "Issue", "IssueV2", "PermitView", "ReviewResult",
                 "UpgradeBinding", "UpgradePreviewRequest", "UpgradePreviewResponse",
                 "UpgradeApplyRequest", "UpgradeApplyResponse", "Comparison",
                 "ObjectChange", "ValidationState", "ReleaseState"):
        assert f"export type {name} = " in generated, name
    assert "effective_review_keys" in generated
    assert "affected_keys" in generated
    names = [line.split()[2].split(" =")[0] for line in generated.splitlines()
             if line.startswith("export type ")]
    assert len(names) == len(set(names)), "duplicate type definitions"
    on_disk = (PSIS_ROOT / "ui/topology_editor/src/contracts.generated.ts").read_text(encoding="utf-8")
    assert on_disk == generated


def test_check_contract_readonly_exit_zero():
    result = subprocess.run(
        [sys.executable, "-B", "ui/topology_editor/check_contract.py"],
        cwd=PSIS_ROOT, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr

# ---------------------------------------------------------------------------
# Round 1 additions: trusted empty set, replay mismatch, dual-purpose /
# dual-version keys, HTTP-layer projection across all state envelopes.
# ---------------------------------------------------------------------------

_REVIEWED_COLLECTIONS = (
    "nodes", "edges", "mappings", "capabilities", "purpose_permissions",
    "production_sections", "baseline_roles", "production_relations",
    "pvc_oven_modes", "rule_applicability", "rules", "catalogs", "resources",
)


def test_effective_review_keys_trusted_empty_set():
    doc = demo_v2_dict()
    for name in _REVIEWED_COLLECTIONS:
        for obj in doc[name]:
            obj["review_status"] = "draft"
    draft = parse_document(doc)
    snapshot = load_device_index((FIXTURES / "demo_device.json").read_bytes())
    checked = validate_model_v2(draft, snapshot, operation="preview")
    assert checked.effective_review_keys == ()


def test_release_replay_mismatch_effective_review_keys_is_none(editor):
    # GET /api/model/release rejects a tampered frozen file at read time, so
    # the replay-mismatch branch is verified at the validation layer.
    edit = editor.edit()
    assert editor.save(edit)[1]["revision"] == 5
    assert editor.publish(editor.publish_request())[0] == 201
    frozen = json.loads((editor.root / "demo" / "releases" / "5.json").read_bytes())
    frozen["freeze"]["permits"][0]["node_ids"] = ["bogus-node"]
    frozen["freeze"]["content_sha256"] = compute_release_v2_content_sha256(frozen)
    checked = validate_model_v2(parse_document(frozen), operation="replay")
    assert checked.effective_review_keys is None


def _dual_key_draft():
    b = V2Builder("dual", (FIXTURES / "demo_device.json").read_bytes(),
                  context="demo", as_of="2026-12-12", revision=1)
    b.add_section("sec", "other", "区")
    b.add_node("a", kind="process", line="1", binding_status="not_required",
               process_section_id="sec")
    b.add_node("b", kind="process", line="1", binding_status="not_required",
               process_section_id="sec")
    b.add_edge("e3", "a", "b", kind="forward", route_status="purpose_restricted")
    b.add_purpose("e3", "storage", "allowed")
    b.add_purpose("e3", "transit", "allowed")
    b.add_resource("res1", 1, "equipment", [{"type": "edge", "id": "e3"}])
    b.add_resource("res1", 2, "equipment", [{"type": "edge", "id": "e3"}])
    b.select_all_confirmed()
    return b.build()


def test_dual_purpose_and_dual_version_keys_not_collapsed():
    original = _dual_key_draft()
    doc = json.loads(json.dumps(original.model_dump(mode="json")))
    for node in doc["nodes"]:
        if node["node_id"] == "a":
            node["line"] = "2"
    for resource in doc["resources"]:
        if resource["resource_id"] == "res1":
            resource["kind"] = "positions" if resource["version"] == 1 else "throughput"
    edited = parse_document(doc)
    snapshot = load_device_index((FIXTURES / "demo_device.json").read_bytes())
    comparison = reconcile_draft_v2(original, edited, snapshot)
    assert comparison.affected_keys, "expected non-empty affected_keys"
    assert comparison.object_changes, "expected non-empty object_changes"
    keys = set(comparison.affected_keys)
    assert PurposePermissionKey(type="purpose_permission", id="e3", purpose="storage") in keys
    assert PurposePermissionKey(type="purpose_permission", id="e3", purpose="transit") in keys
    assert VersionedObjectKey(type="resource", id="res1", version=1) in keys
    assert VersionedObjectKey(type="resource", id="res1", version=2) in keys
    by_key = {row.key: row for row in comparison.object_changes if row.key is not None}
    assert by_key[PurposePermissionKey(type="purpose_permission", id="e3", purpose="storage")].object_id == "e3"
    assert by_key[VersionedObjectKey(type="resource", id="res1", version=1)].object_id == "res1"
    assert by_key[VersionedObjectKey(type="resource", id="res1", version=2)].object_id == "res1"
    assert list(comparison.affected_keys) == sorted(
        comparison.affected_keys, key=object_key_order)


def test_1_0_comparison_uses_plain_object_keys():
    draft = parse_document(json.loads((FIXTURES / "demo_draft.json").read_bytes()))
    rows = json.loads((FIXTURES / "demo_device.json").read_bytes())["config"]["DEMO"]
    changed = json.dumps({"config": {"DEMO": rows[1:]}}).encode()
    snapshot = load_device_index(changed)
    comparison = reconcile_draft(draft, draft, snapshot)
    assert comparison.object_changes, "expected non-empty object_changes"
    assert comparison.affected_keys, "expected non-empty affected_keys"
    for row in comparison.object_changes:
        assert row.key == PlainObjectKey(type=row.object_type, id=row.object_id)
    projected = service._comparison(comparison)
    assert projected.affected_keys == list(comparison.affected_keys)
    for row in projected.object_changes:
        assert row.key == PlainObjectKey(type=row.object_type, id=row.object_id)
        assert row.model_dump(mode="json")["key"] == {"type": row.object_type, "id": row.object_id}


def _leak_issue():
    return IssueV2(
        severity="warning", code="CUSTOM_LEAK", object_type="node", object_id="n1",
        path="/home/alice/report.json", message=f"leak {SENSITIVE} token=abc",
        suggestion=f"open {SENSITIVE} <script>alert(1)</script>",
        source_paths=["/etc/passwd", "/opt/plant/config.json",
                      "\\\\server\\share\\a.json", "C:\\private\\a.json"],
        witness_edge_ids=["e1"], reason="stopped_spray")


def _assert_clean_and_preserved(payload, *, expect_reason=True):
    dumped = json.dumps(payload)
    assert "source-file.json" not in dumped
    assert "token=abc" not in dumped
    assert "<script>" not in dumped
    assert "/home/alice" not in dumped
    assert "/etc/passwd" not in dumped
    assert "/opt/plant" not in dumped
    assert "\\\\server" not in dumped
    assert "C:\\private" not in dumped
    if expect_reason:
        assert "stopped_spray" in dumped


def test_http_draft_state_projection(monkeypatch, editor):
    original = service.background_issues
    def _with_leak(store, draft):
        return [*original(store, draft), _leak_issue()]
    monkeypatch.setattr(service, "background_issues", _with_leak)
    state = editor.open("demo")
    _assert_clean_and_preserved(state)
    assert any(i["code"] == "CUSTOM_LEAK" for i in state["issues"])


def test_http_validation_state_projection(monkeypatch, editor):
    original = service.validate_model
    def _with_leak(*args, **kwargs):
        checked = original(*args, **kwargs)
        if checked.review_result is not None:
            rr = checked.review_result.model_copy(update={"issues": [*checked.review_result.issues, _leak_issue()]})
            return replace(checked, review_result=rr)
        return checked
    monkeypatch.setattr(service, "validate_model", _with_leak)
    status, state = editor.validate(editor.edit())
    assert status == 200, state
    _assert_clean_and_preserved(state)


def test_http_recovery_state_projection(monkeypatch, editor):
    _broken_model(editor)
    original = ModelStore.preview_recovery
    def _with_leak(self, model_id):
        preview = original(self, model_id)
        return replace(preview, issues=(*preview.issues, _leak_issue()))
    monkeypatch.setattr(ModelStore, "preview_recovery", _with_leak)
    status, state = editor.recovery("demo")
    assert status == 200, state
    _assert_clean_and_preserved(state)


def test_http_export_preview_projection(monkeypatch, editor):
    original = ModelStore.preview_publish
    def _with_leak(self, *args, **kwargs):
        checked, sha = original(self, *args, **kwargs)
        if getattr(checked, "permits", None) and checked.permits[0].decisions:
            view = checked.permits[0]
            decision = view.decisions[0]
            tampered = view.model_copy(update={"decisions": [decision.model_copy(
                update={"reasons": [*decision.reasons, _leak_issue()]})]})
            return replace(checked, permits=(tampered, *checked.permits[1:])), sha
        return checked, sha
    monkeypatch.setattr(ModelStore, "preview_publish", _with_leak)
    status, preview = editor.preview_export(editor.publish_request())
    assert status == 200, preview
    _assert_clean_and_preserved(preview)


def test_http_release_state_projection_and_download(editor):
    edit = editor.edit()
    assert editor.save(edit)[1]["revision"] == 5
    assert editor.publish(editor.publish_request())[0] == 201
    status, viewed = editor.release(revision=5)
    assert status == 200, viewed
    assert viewed["permits"] == viewed["release_view"]["freeze"]["permits"]
    assert editor.release(revision=5, download=True)[1] == \
        (editor.root / "demo" / "releases" / "5.json").read_bytes()


def test_http_error_conflict_comparison_projection(monkeypatch, editor):
    original = service.reconcile_draft_v2
    def _with_leak(*args, **kwargs):
        comparison = original(*args, **kwargs)
        return replace(comparison, issues=(*comparison.issues, _leak_issue()))
    monkeypatch.setattr(service, "reconcile_draft_v2", _with_leak)
    edit = editor.edit()
    editor.load_device("demo", lambda rows: rows.insert(1, dict(rows[0])))
    status, body = editor.save(edit)
    assert status == 409, body
    assert body["conflict"]["comparison"]["issues"], "expected non-empty conflict issues"
    _assert_clean_and_preserved(body)


def test_check_contract_equivalence_and_optionality():
    module = _load_check_contract()
    assert module.normalize_schema(
        {"title": "x", "$ref": "#/$defs/Foo"}) == {"$ref": "#/Foo"}
    module.assert_structurally_equivalent(
        "Foo", {"type": "object", "properties": {}}, {"type": "object", "properties": {}},
        source_a="e1", source_b="e2")
    try:
        module.assert_structurally_equivalent(
            "Foo", {"type": "object"}, {"type": "string"}, source_a="e1", source_b="e2")
    except ValueError:
        pass
    else:
        raise AssertionError("inequivalent definitions must not be silently merged")
    generated = module.generate()
    def block(name):
        start = generated.index(f"export type {name} = {{")
        return generated[start:generated.index("\n}\n", start)]
    # Response / envelope fields are always emitted: no `?`.
    assert "  read_only: boolean" in block("DraftState")
    assert "  permits: Array<PermitView> | null" in block("DraftState")
    assert "  permits: Array<PermitView> | null" in block("ExportPreview")
    assert "  permits: Array<PermitView> | null" in block("ReleaseState")
    assert "  read_only: boolean" in block("RecoveryState")
    assert "  issues: Array<IssueV2>" in block("UpgradePreviewResponse")
    assert "  issues: Array<IssueV2>" in block("UpgradeApplyResponse")
    assert "  read_only: boolean" in block("ValidationState")
    # Request entry models keep omittable fields.
    assert '  schema_version?: "1.0" | "2.0"' in block("CreateModel")
    assert "  working_copy?:" in block("EditModel")
    assert "  confirm_keys?:" in block("EditModel")
    assert "  confirm?:" in block("SaveModel")
    assert "  request_id?:" in block("UpgradePreviewRequest")


# ---------------------------------------------------------------------------
# Round 2 additions: nested HTTP injection and pointer / generator guards.
# ---------------------------------------------------------------------------

def _leak_permit_view(view="permitted"):
    return PermitView(
        view=view, node_ids=[], edge_ids=[],
        decisions=[PermitDecision(
            key=PlainObjectKey(type="edge", id="e1"), result="passed",
            reasons=[_leak_issue()])],
        storage_exits=[StorageExitStatus(
            owner_key={"type": "capability", "id": "cap1"},
            entry_key=None, storage_exit_status="review_required",
            witness_edge_ids=[], reasons=[_leak_issue()])])


def _leak_review_result():
    return ReviewResult(
        confirmed_keys=[], rejected_confirm_keys=[], demoted_keys=[],
        removed_scope_only_keys=[], permit_before=[_leak_permit_view()],
        permit_after=[_leak_permit_view()], issues=[_leak_issue()])


@pytest.mark.parametrize("blocked", [
    "/data/private.json", "/data/plant/private.csv", "/data/plant/private.json",
    "/C:/a.json", "/C:/Users/alice/secret", "/nodes/file://server/a",
    "/home/alice/<script>", "token=abc", "<script>", "\\private\\a.json",
    "/C:/private/a.json", "/nodes/C:/private/a.json",
    "/home/alice/report.json", "/etc/passwd", "/opt/plant/config.json",
    "\\\\server\\share\\a.json", "C:\\private\\a.json",
])
def test_safe_pointer_and_issue_projection_drop_unsafe_paths(blocked):
    assert _safe_pointer(blocked) == ""
    entry = issue(
        "CUSTOM_LEAK", "node", "n1", blocked,
        "Cannot read /data/plant/private.json",
        "Inspect /data/plant/private.json",
        source_paths=[blocked],
    )
    cleaned = safe_issues([entry])[0]
    assert cleaned.path == ""
    assert cleaned.source_paths == [""]
    assert cleaned.message == "The indicated value is invalid"
    assert cleaned.suggestion == "Review the indicated object and correct the value"


def test_safe_pointer_redacts_unsafe_segments_and_keeps_legitimate_pointers():
    assert _safe_pointer("/nodes/<script>") == "/nodes/[redacted]"
    assert _safe_pointer("/nodes/token=abc") == "/nodes/[redacted]"
    assert _safe_pointer("/nodes/~1data~1private.json/name") == "/nodes/[redacted]/name"
    assert _safe_pointer("/nodes/file:~1~1server~1a") == "/nodes/[redacted]"
    for kept in ("/restore_token", "/confirm_keys/0/purpose", "/nodes/0/name",
                 "/layout/background/path", "/device_index", "/draft.json"):
        assert _safe_pointer(kept) == kept, kept


def test_http_open_nested_permit_reasons_projection(monkeypatch, editor):
    original = ModelStore.open_draft
    def _with_leak(self, model_id):
        state = original(self, model_id)
        return replace(state, review_result=_leak_review_result())
    monkeypatch.setattr(ModelStore, "open_draft", _with_leak)
    state = editor.open("demo")
    assert "permits" in state and state["permits"], "expected non-empty permits"
    _assert_clean_and_preserved(state)


def test_http_validate_nested_permit_before_after_projection(monkeypatch, editor):
    original = service.validate_model
    def _with_leak(*args, **kwargs):
        checked = original(*args, **kwargs)
        if checked.review_result is not None:
            return replace(checked, review_result=_leak_review_result())
        return checked
    monkeypatch.setattr(service, "validate_model", _with_leak)
    status, state = editor.validate(editor.edit())
    assert status == 200, state
    assert state["review_result"]["permit_before"], "expected non-empty permit_before"
    assert state["review_result"]["permit_after"], "expected non-empty permit_after"
    _assert_clean_and_preserved(state)


def test_http_recovery_nested_backup_and_rebuild_projection(monkeypatch, editor):
    _broken_model(editor)
    original = ModelStore.preview_recovery
    def _with_leak(self, model_id):
        preview = original(self, model_id)
        def _tamper(state):
            if state is None:
                return state
            return replace(state, issues=(*state.issues, _leak_issue()),
                            review_result=_leak_review_result())
        rebuild = preview.rebuild_preview
        if rebuild is None:
            draft = parse_document(demo_v2_dict())
            rebuild = StorageDraftState(
                working_copy=draft, revision=1, device_sha256=draft.device_sha256,
                issues=(_leak_issue(),), review_result=_leak_review_result())
        return replace(preview, backup=_tamper(preview.backup),
                       rebuild_preview=_tamper(rebuild),
                       issues=(*preview.issues, _leak_issue()))
    monkeypatch.setattr(ModelStore, "preview_recovery", _with_leak)
    status, state = editor.recovery("demo")
    assert status == 200, state
    assert state["backup"] is not None and state["rebuild_preview"] is not None
    _assert_clean_and_preserved(state)


def test_http_release_nested_permit_reasons_projection(monkeypatch, editor):
    model_id = "storage-demo"
    device_bytes = editor.config.read_bytes()
    builder = V2Builder(model_id, device_bytes, context="demo", as_of="2026-12-12", revision=4)
    builder.add_section("sec", "other")
    builder.add_node("a", kind="transfer", process_section_id="sec")
    builder.add_node("b", kind="buffer", binding_status="mapped", note="", process_section_id="sec")
    builder.add_node("t", kind="transfer", process_section_id="sec")
    builder.add_mapping("m", "b", "DEMO 缓存区")
    builder.add_capability("cap_b_st", "b", "storage", exit_paths=[{
        "edge_ids": ["e1"], "purpose": "transit",
        "rule_applicability_ids": [], "existing_stock_evidence": None,
    }])
    builder.attach_fit_rules({"type": "capability", "id": "cap_b_st"})
    builder.add_capability("cap_t_tr", "t", "transport")
    builder.attach_fit_rules({"type": "capability", "id": "cap_t_tr"})
    builder.add_edge("e2", "a", "b", route_status="purpose_restricted")
    builder.add_purpose("e2", "storage", "allowed", capability_ids=["cap_b_st"])
    builder.add_edge("e1", "b", "t", route_status="purpose_restricted")
    builder.add_purpose("e1", "transit", "allowed", capability_ids=["cap_t_tr"])
    builder.select_all_confirmed()
    model_dir = write_v2_model(editor.root, editor.config, builder.build())
    status, published = editor.publish(editor.publish_request(model_id))
    assert status == 201, published
    target = model_dir / "releases" / "4.json"
    original_bytes = target.read_bytes()
    leak = _leak_issue().model_copy(update={
        "message": "Cannot read /data/plant/private.json",
        "suggestion": "Inspect /data/plant/private.json",
        "witness_edge_ids": ["e2", "e1"],
    })
    original = ModelStore.read_release

    def _with_leak(self, model_id, revision):
        model, data = original(self, model_id, revision)
        view = next(view for view in model.freeze.permits if view.view == "storage")
        assert view.decisions, "expected storage permit decisions in the frozen fixture"
        assert view.storage_exits, "expected storage exits in the frozen fixture"
        tampered = view.model_copy(update={
            "decisions": [decision.model_copy(
                update={"reasons": [*decision.reasons, leak]})
                for decision in view.decisions],
            "storage_exits": [exit_.model_copy(
                update={"reasons": [*exit_.reasons, leak]})
                for exit_ in view.storage_exits]})
        return model.model_copy(update={"freeze": model.freeze.model_copy(
            update={"permits": [tampered if row is view else row for row in model.freeze.permits]}
        )}), data

    monkeypatch.setattr(ModelStore, "read_release", _with_leak)
    status, viewed = editor.release(model_id, revision=4)
    assert status == 200, viewed
    assert viewed["permits"] == viewed["release_view"]["freeze"]["permits"]
    _assert_clean_and_preserved(viewed)
    assert "/data/plant/private.json" not in json.dumps(viewed)
    storage = next(view for view in viewed["permits"] if view["view"] == "storage")
    for field in ("decisions", "storage_exits"):
        assert storage[field], field
        for row in storage[field]:
            reason = next(reason for reason in row["reasons"] if reason["code"] == leak.code)
            assert reason["message"] == "The indicated value is invalid"
            assert reason["suggestion"] == "Review the indicated object and correct the value"
            assert reason["path"] == ""
            assert reason["source_paths"] == [""] * len(leak.source_paths)
            assert reason["reason"] == "stopped_spray"
            assert reason["witness_edge_ids"] == ["e2", "e1"]
    assert editor.release(model_id, revision=4, download=True) == (200, original_bytes)
    assert target.read_bytes() == original_bytes


def test_check_contract_normalize_preserves_business_property_names():
    module = _load_check_contract()
    first = {"type": "object", "properties": {
        "description": {"type": "string"}, "title": {"type": "integer"}}}
    second = {"type": "object", "properties": {
        "description": {"type": "string"}, "title": {"type": "string"}}}
    assert module.normalize_schema(first) != module.normalize_schema(second)
    try:
        module.assert_structurally_equivalent("X", first, second, source_a="e1", source_b="e2")
    except ValueError:
        pass
    else:
        raise AssertionError("property named title/description must not be dropped")


def test_check_contract_error_state_conflict_optional_and_doc_fields():
    module = _load_check_contract()
    generated = module.generate()
    def block(name):
        start = generated.index(f"export type {name} = {{")
        return generated[start:generated.index("\n}\n", start)]
    assert "  conflict?: Conflict | null" in block("ErrorState")
    assert "  model_id?: string | null" in block("Conflict")
    assert "  comparison?: Comparison | null" in block("Conflict")
    # Document types are produced from E1/E2 schemas (2.0-only fields).
    assert "  migration: Migration | null" in block("DraftV2")
    assert "migration" not in block("Draft")
    assert "  baseline_boundary: BaselineBoundary" in block("DraftV2")
    assert "baseline_boundary" not in block("Draft")
