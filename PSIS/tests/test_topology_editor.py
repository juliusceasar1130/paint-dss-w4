"""Offline HTTP acceptance at the same loopback boundary used by the editor."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
import json
import os
from pathlib import Path
import socket
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlencode

from PIL import Image
import pytest
import uvicorn

from psis.topology import ModelStore, parse_document
from psis.topology_editor.app import create_app


FIXTURES = Path(__file__).parent / "fixtures" / "topology"


class LocalEditor:
    def __init__(self, port, root, config):
        self.port = port
        self.root = root
        self.config = config
        self.host = f"127.0.0.1:{port}"
        self.origin = f"http://{self.host}"

    def http(self, method, path, body=None, *, headers=None, params=None):
        request_headers = {"Origin": self.origin, "X-PSIS-Editor": "1", **(headers or {})}
        if isinstance(body, dict):
            request_headers.setdefault("Content-Type", "application/json")
            body = json.dumps(body).encode("utf-8")
        if params:
            path += "?" + urlencode(params)
        conn = HTTPConnection("127.0.0.1", self.port, timeout=8)
        try:
            conn.request(method, path, body, headers=request_headers)
            response = conn.getresponse()
            data = response.read()
            if response.getheader("Content-Type", "").startswith("application/json"):
                data = json.loads(data)
                if path.startswith("/api"):
                    assert data["api_version"] == 1
                    assert response.getheader("Cache-Control") == "no-store"
            return response.status, data
        finally:
            conn.close()

    def put_fixture(self, case, *, model_id=None):
        data = json.loads((FIXTURES / f"{case}_draft.json").read_bytes())
        data["model_id"] = model_id or data["model_id"]
        path = ModelStore(self.root, self.config).model_directory(data["model_id"])
        path.mkdir(parents=True, exist_ok=True)
        (path / "draft.json").write_text(json.dumps(data), encoding="utf-8")
        (path / "revision.counter").write_text(str(data["revision"]), encoding="ascii")
        return path

    def load_device(self, case, transform=None):
        raw = (FIXTURES / f"{case}_device.json").read_bytes()
        if transform is not None:
            data = json.loads(raw)
            transform(data["config"]["DEMO"])
            raw = json.dumps(data).encode()
        self.config.write_bytes(raw)
        return sha256(raw).hexdigest()

    def open(self, model_id="demo"):
        status, saved = self.http("GET", "/api/model", params={"model_id": model_id})
        assert status == 200, saved
        return saved

    def edit(self, model_id="demo"):
        saved = self.open(model_id)
        return {
            "model_id": model_id, "working_copy": saved["working_copy"],
            "expected_revision": saved["revision"], "expected_device_sha256": saved["device_sha256"],
        }

    def validate(self, body):
        return self.http("POST", "/api/model/validate", body)

    def save(self, body):
        return self.http("PUT", "/api/model", body)


@pytest.fixture
def editor(tmp_path):
    root = tmp_path / "models"
    config = tmp_path / "devices.json"
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text('<script src="/assets/main.js"></script>', encoding="utf-8")
    (static / "assets" / "main.js").write_bytes(b'console.log("offline");')
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        app = create_app(root, config, port=port, static_root=static)
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", proxy_headers=False))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 5
            while not server.started and thread.is_alive() and monotonic() < deadline:
                sleep(0.01)
            assert server.started
            client = LocalEditor(port, root, config)
            client.load_device("demo")
            client.put_fixture("demo")
            yield client
        finally:
            server.should_exit = True
            thread.join(timeout=5)


def codes(payload):
    return {row["code"] for row in payload["issues"]}


def test_U01_static_security_and_openapi(editor):
    assert editor.http("GET", "/") == (200, b'<script src="/assets/main.js"></script>')
    assert editor.http("GET", "/assets/main.js") == (200, b'console.log("offline");')
    assert editor.http("GET", "/api/unknown")[0] == 404
    assert editor.http("GET", "/models/demo/draft.json")[0] == 404
    assert editor.http("GET", "/api/models", headers={"Host": "unrelated.invalid"})[0] == 403
    assert editor.http("POST", "/api/model", {}, headers={"Origin": "http://example.invalid"})[0] == 403
    assert editor.http("PUT", "/api/model", {}, headers={"X-PSIS-Editor": ""})[0] == 403
    assert editor.http("OPTIONS", "/api/model", headers={"Origin": "http://example.invalid"})[0] == 403
    status, schema = editor.http("GET", "/openapi.json")
    assert status == 200
    assert len(schema["paths"]) == 6
    shapes = schema["components"]["schemas"]
    assert shapes["SaveModel"]["properties"]["working_copy"]["$ref"].endswith("/Draft")
    assert "Confirm" in shapes and "Draft" in shapes


def test_U02_create_list_open_update_and_refuse_stale_revision(editor):
    editor.put_fixture("demo", model_id="../研发")
    damaged = editor.root / "damaged"
    damaged.mkdir()
    (damaged / "draft.json").write_bytes(b"{")
    status, result = editor.http("GET", "/api/models")
    assert status == 200
    assert [row["model_id"] for row in result["models"]] == ["../研发", "demo"]
    assert "FORMAT_INVALID" in codes(result)
    assert editor.open("../研发")["working_copy"]["model_id"] == "../研发"
    assert editor.http("GET", "/api/model", params={"model_id": "missing"})[0] == 404
    no_model = editor.edit() | {"model_id": "missing"}
    no_model["working_copy"]["model_id"] = "missing"
    assert editor.validate(no_model)[0] == editor.save(no_model)[0] == 409
    (editor.root / "missing").mkdir()
    assert editor.http("GET", "/api/model", params={"model_id": "missing"})[0] == 409
    assert editor.validate(no_model)[0] == editor.save(no_model)[0] == 409
    (editor.root / "missing" / "draft.json").write_bytes(b"{")
    assert editor.http("GET", "/api/model", params={"model_id": "missing"})[0] == 422
    assert editor.validate(no_model)[0] == editor.save(no_model)[0] == 422
    request = {"model_id": "new-model", "name": "脱敏面漆", "context": "demo", "as_of": "2026-12-12",
               "expected_device_sha256": editor.open()["device_sha256"]}
    status, created = editor.http("POST", "/api/model", request)
    assert status == 201 and created["revision"] == 1
    assert editor.http("POST", "/api/model", request)[0] == 409
    old = editor.edit()
    edit = deepcopy(old)
    edit["working_copy"]["name"] = "改名"
    status, saved = editor.save(edit)
    assert status == 200 and saved["revision"] == 5
    assert editor.open()["working_copy"] == saved["working_copy"]
    for field in ("nodes", "edges", "groups", "mappings"):
        assert saved["working_copy"][field] == old["working_copy"][field]
    status, rejected = editor.save(old)
    assert status == 409
    assert rejected["conflict"]["expected_revision"] == 4
    assert rejected["conflict"]["current_revision"] == 5
    old["expected_revision"] = 5
    assert editor.save(old)[0] == 409


def test_U03_exact_labels_filters_order_counts_and_device_errors(editor):
    def additional(rows):
        rows[0]["RBindex"] = "First"
        rows.append({**rows[0], "RBindex": "Later"})
        rows.append({"plc": "X", "tag": "C", "process_area": rows[0]["process_area"]})
        for number, count in enumerate((98, 99, 97), start=1):
            rows.extend({"tag": f"L{number}-{index:03}", "process_area": f"L{number} 后缓存"}
                        for index in range(count))
        rows.append({"tag": "hub", "process_area": "独立枢纽"})
    digest = editor.load_device("demo", additional)
    status, result = editor.http("GET", "/api/device-labels", params={"q": "  demo 缓存 ", "plc": "X"})
    assert status == 200
    assert result["items"] == [{"process_area": "DEMO 缓存区", "point_count": 3, "plc_counts": [
        {"plc": "DEMO", "point_count": 2}, {"plc": "X", "point_count": 1},
    ]}]
    assert "DUPLICATE_SOURCE_ROW" in codes(result)
    params = {"expected_device_sha256": digest, "process_area": "DEMO 缓存区"}
    endpoint = "/api/device-labels/points"
    assert editor.http("GET", endpoint, params=params | {"limit": 1})[1]["items"] == [
        {"plc": "DEMO", "tag": "A", "rb_index": "First"},
    ]
    assert editor.http("GET", endpoint, params=params | {"offset": 1, "limit": 1})[1]["items"][0]["tag"] == "B"
    assert editor.http("GET", endpoint, params=params | {"q": "FIRST"})[1]["total"] == 1
    assert editor.http("GET", endpoint, params=params | {"plc": "none"})[1]["total"] == 0
    assert editor.http("GET", endpoint, params=params | {"process_area": "DEMO缓存区"})[0] == 404
    assert editor.http("GET", endpoint, params=params | {"limit": 201})[0] == 422
    labels = editor.http("GET", "/api/device-labels")[1]["items"]
    assert {row["process_area"]: row["point_count"] for row in labels} == {
        "DEMO 缓存区": 3, "L1 后缓存": 98, "L2 后缓存": 99, "L3 后缓存": 97, "独立枢纽": 1,
    }
    editor.load_device("demo")
    status, drift = editor.http("GET", endpoint, params=params)
    assert status == 409
    assert set(drift["conflict"]) == {"expected_device_sha256", "current_device_sha256"}
    editor.load_device("demo", lambda rows: rows[0].update(tag=""))
    status, rejected = editor.http("GET", "/api/device-labels")
    assert status == 503
    assert rejected["issues"][0]["path"] == "/config/DEMO/0/tag"
    assert editor.open()["device_sha256"] is None
    editor.config.unlink()
    status, rejected = editor.http("GET", "/api/device-labels")
    assert status == 503 and str(editor.config.parent) not in json.dumps(rejected)


def test_U04_U05_edges_groups_and_layout_roundtrip(editor):
    edit = editor.edit()
    work = edit["working_copy"]
    e1, e2 = work["edges"]
    work["edges"].append(e2 | {"edge_id": "reverse", "from_id": "t", "to_id": "b",
                               "kind": "rework", "review_status": "draft"})
    new_edge = e1 | {"edge_id": "third", "kind": "sequencing", "review_status": "draft"}
    work["edges"].append(new_edge)
    work["layout"]["groups"]["b"]["x"] = 95
    work["groups"].append({"group_id": "inner", "parent_group_id": "b", "name": "inner"})
    work["layout"]["groups"]["inner"] = {"x": 115, "y": 60, "width": 120, "height": 120, "collapsed": True}
    work["nodes"][0]["group_id"] = "inner"
    work["layout"]["nodes"]["b"]["x"] = 140
    status, saved = editor.save(edit)
    assert status == 200
    reopened = editor.open()["working_copy"]
    assert reopened == saved["working_copy"]
    assert [(e["edge_id"], e["from_id"], e["to_id"]) for e in reopened["edges"]] == [
        ("e1", "b", "t"), ("e2", "b", "t"), ("reverse", "t", "b"), ("third", "b", "t"),
    ]
    assert reopened["layout"]["nodes"]["b"]["x"] == 140
    assert reopened["nodes"][0]["review_status"] == "confirmed"
    edit = editor.edit()
    edit["working_copy"]["groups"][0]["parent_group_id"] = "inner"
    status, result = editor.validate(edit)
    assert status == 200 and result["validated_draft"] is None and result["mapping_summary"] is None
    assert result["permission"]["state"] == "invalid" and not result["can_save"]
    assert "GROUP_CYCLE" in codes(result["checklist"])
    assert editor.save(edit)[0] == 422


@pytest.mark.parametrize("fault", ["cross", "spray3in", "buffer2hub"])
def test_U06_working_retirals_and_stored_static_baseline_faults(editor, fault):
    editor.load_device("topcoat")
    directory = editor.put_fixture("topcoat")
    model_id = json.loads((directory / "draft.json").read_bytes())["model_id"]
    working = editor.edit(model_id)
    status, valid = editor.validate(working)
    assert status == 200 and valid["permission"]["state"] == "valid"
    assert len(valid["validated_draft"]["nodes"]) == 16
    assert len(valid["validated_draft"]["edges"]) == 24
    assert len(valid["permission"]["edge_ids"]) == 13
    assert {"direct1", "direct2", "direct3"} <= set(valid["permission"]["edge_ids"])
    next(edge for edge in working["working_copy"]["edges"] if edge["edge_id"] == fault)["route_status"] = "allowed"
    result = editor.validate(working)[1]
    assert result["permission"]["state"] == "valid"
    assert fault not in result["permission"]["edge_ids"]
    (directory / "draft.json").write_text(json.dumps(working["working_copy"]), encoding="utf-8")
    status, blocked = editor.validate(editor.edit(model_id))
    assert status == 200 and blocked["permission"]["state"] == "invalid"
    assert blocked["permission"]["node_ids"] == [] and blocked["permission"]["edge_ids"] == []
    assert "BASELINE_CONFLICT" in codes(blocked["checklist"])
    assert len(blocked["validated_draft"]["edges"]) == 24


def test_U07_U12_topcoat_split_merge_is_a_roundtrip(editor):
    editor.load_device("topcoat", lambda rows: rows.append(
        {"tag": "buf-1-extra", "process_area": "synthetic-buffer-1"}
    ))
    directory = editor.put_fixture("topcoat")
    model_id = json.loads((directory / "draft.json").read_bytes())["model_id"]
    state = editor.open(model_id)
    assert state["needs_reconcile"]
    assert editor.save(editor.edit(model_id))[0] == 200
    edit = editor.edit(model_id)
    initial = editor.validate(edit)[1]["mapping_summary"]
    counts = lambda summary: {row["node_id"]: row["point_count"] for row in summary["nodes"]}
    assert (counts(initial)["buffer1"], counts(initial)["buffer2"]) == (2, 1)
    params = {"process_area": "synthetic-buffer-1", "limit": 1,
              "expected_device_sha256": edit["expected_device_sha256"]}
    keys = []
    for offset in range(2):
        status, page = editor.http("GET", "/api/device-labels/points", params=params | {"offset": offset})
        assert status == 200 and page["total"] == 2
        keys.append({field: page["items"][0][field] for field in ("plc", "tag")})
    work = edit["working_copy"]
    first = next(mapping for mapping in work["mappings"] if mapping["mapping_id"] == "m1")
    work["mappings"] = [obj for obj in work["mappings"] if obj["mapping_id"] != "m1"] + [
        first | {"mapping_id": f"split-{index}", "node_id": f"buffer{index}", "mode": "selected",
                 "selected_keys": [key], "review_status": "draft"}
        for index, key in enumerate(keys, start=1)
    ]
    config = editor.config.read_bytes()
    status, prepared = editor.validate(edit)
    assert status == 200
    assert (counts(prepared["mapping_summary"])["buffer1"], counts(prepared["mapping_summary"])["buffer2"]) == (1, 2)
    assert len(prepared["mapping_summary"]["owners"]) == 4
    status, saved = editor.save(edit)
    assert status == 200
    assert editor.config.read_bytes() == config
    reopened = editor.open(model_id)["working_copy"]
    assert parse_document(reopened) == parse_document(saved["working_copy"]) == parse_document(
        (directory / "draft.json").read_bytes()
    )
    invalid = editor.edit(model_id)
    invalid["working_copy"]["mappings"][-1]["selected_keys"] = [keys[0]]
    target = next(node for node in invalid["working_copy"]["nodes"] if node["node_id"] == "buffer3")
    target.update(binding_status="not_required", note="")
    target_mapping = next(mapping for mapping in invalid["working_copy"]["mappings"]
                          if mapping["node_id"] == "buffer3")
    target_mapping["process_area"] = "missing"
    diagnosis = editor.validate(invalid)[1]
    assert diagnosis["can_save"]
    assert {"KEY_OVERLAP", "LABEL_MISSING", "BINDING_INVALID"} <= codes(diagnosis["checklist"])
    assert counts(diagnosis["mapping_summary"])["buffer1"] is None


def _png(color):
    stream = BytesIO()
    Image.new("RGB", (8, 6), color).save(stream, format="PNG")
    return stream.getvalue()


def test_U09_per_model_rasters_legacy_paths_and_rejection(editor):
    other = editor.put_fixture("demo", model_id="backgrounds")
    demo = editor.root / "demo"
    image = _png("red")
    route = "/api/backgrounds"
    headers = {"Content-Type": "image/png"}
    status, uploaded = editor.http("POST", route, image, headers=headers, params={"model_id": "demo"})
    assert status == 201
    assert uploaded == {"api_version": 1, "width": 8, "height": 6,
                        "path": f"uploads/{sha256(image).hexdigest()}.png"}
    assert editor.http("POST", route, image, headers=headers, params={"model_id": "demo"})[1] == uploaded
    assert editor.open()["working_copy"]["layout"]["background"] is None
    for folder, color in ((demo, "red"), (other, "blue")):
        (folder / "backgrounds").mkdir(exist_ok=True)
        (folder / "backgrounds" / "same.png").write_bytes(_png(color))
        assert editor.http("GET", route, params={"model_id": folder.name, "path": "same.png"}) == (200, _png(color))
    edit = editor.edit()
    edit["working_copy"]["layout"]["background"] = {
        "path": uploaded["path"], "visible": False, "x": 4, "y": -3, "scale": 1.25,
    }
    assert editor.save(edit)[0] == 200
    assert editor.open()["working_copy"]["layout"]["background"] == edit["working_copy"]["layout"]["background"]
    assert editor.http("GET", route, params={"model_id": "backgrounds", "path": uploaded["path"]})[0] == 404
    base = {"model_id": "demo"}
    for unsafe in ("../draft.json", "C:/image.png", "/image.png", "https://remote/image.png"):
        assert editor.http("GET", route, params=base | {"path": unsafe})[0] == 422
    assert editor.http("POST", route, b"text", headers=headers, params=base)[0] == 415
    assert editor.http("POST", route, image, headers={"Content-Type": "image/jpeg"}, params=base)[0] == 415
    assert editor.http("POST", route, b"\0" * (20 * 1024 * 1024 + 1), headers=headers, params=base)[0] == 413
    stream = BytesIO()
    Image.new("1", (8000, 6000)).save(stream, format="PNG")
    assert editor.http("POST", route, stream.getvalue(), headers=headers, params=base)[0] == 413
    stream = BytesIO()
    Image.new("RGB", (4, 3)).save(stream, format="JPEG")
    status, jpeg = editor.http("POST", route, stream.getvalue(),
                              headers={"Content-Type": "image/jpeg"}, params=base)
    assert status == 201 and jpeg["path"].endswith(".jpg")
    assert editor.http("GET", route, params=base | {"path": jpeg["path"]}) == (200, stream.getvalue())
    os.link(editor.config, demo / "backgrounds" / "device-source.png")
    assert editor.http("GET", route, params=base | {"path": "device-source.png"})[0] == 422
    (demo / "backgrounds" / "invalid.png").write_bytes(b"file with invalid signature")
    for path, code, http_status in (("missing.png", "BACKGROUND_MISSING", 404),
                                    ("invalid.png", "BACKGROUND_UNSUPPORTED", 415)):
        edit = editor.edit()
        edit["working_copy"]["layout"]["background"]["path"] = path
        assert editor.http("GET", route, params=base | {"path": path})[0] == http_status
        status, saved = editor.save(edit)
        assert status == 200 and code in codes(saved)


def test_U10_strict_requests_and_confirmation_sequence(editor):
    edit = editor.edit()
    draft = editor.root / "demo" / "draft.json"
    original = draft.read_bytes()
    invalid_json = json.dumps(edit).replace('"model_id": "demo"', '"model_id": "leak", "model_id": "demo"', 1)
    status, rejected = editor.http("POST", "/api/model/validate", invalid_json.encode(),
                                   headers={"Content-Type": "application/json"})
    assert status == 422 and "leak" not in json.dumps(rejected)
    assert editor.validate(edit | {"expected_revision": "4"})[0] == 422
    assert editor.validate(edit | {"working_copy": edit["working_copy"] | {"schema_version": "9.9"}})[0] == 422
    release = json.loads((FIXTURES / "demo_release.json").read_bytes())
    assert editor.validate(edit | {"working_copy": release})[0] == 422
    editor.put_fixture("demo", model_id="other")
    assert editor.validate(edit | {"model_id": "other"})[0] == 422
    assert editor.validate(edit | {"model_id": "missing"})[0] == 422
    assert editor.save(edit | {"model_id": "other"})[0] == 422
    assert editor.save(edit | {"model_id": "missing"})[0] == 422
    forged = deepcopy(edit)
    created = deepcopy(forged["working_copy"]["edges"][0])
    created["edge_id"] = "untrusted-reviewed"
    forged["working_copy"]["edges"].append(created)
    forged["working_copy"]["device_index"] *= 2
    forged["working_copy"]["device_sha256"] = "0" * 64
    status, preview = editor.validate(forged)
    assert status == 200
    assert preview["validated_draft"]["device_index"] == edit["working_copy"]["device_index"]
    assert preview["validated_draft"]["edges"][-1]["review_status"] == "draft"
    assert draft.read_bytes() == original
    assert editor.save(edit | {"confirm": {"missing_kind": ["b"]}})[0] == 422
    assert editor.save(edit | {"confirm": {"mapping": ["absent"]}})[0] == 422

    edit["working_copy"]["mappings"][0]["review_status"] = "draft"
    status, revoked = editor.save(edit)
    assert status == 200 and revoked["revision"] == 5
    assert revoked["working_copy"]["scope"]["node_ids"] == ["t"]
    edit = editor.edit() | {"confirm": {"mapping": ["m"], "node": ["b"]}}
    status, reviewed = editor.save(edit)
    assert status == 200 and reviewed["revision"] == 6
    assert reviewed["working_copy"]["scope"]["node_ids"] == ["t"]
    edit = editor.edit()
    edit["working_copy"]["scope"].update(node_ids=["b", "t"], mapping_ids=["m"], edge_ids=["e1", "e2"])
    status, preview = editor.validate(edit)
    assert status == 200 and preview["permission"]["edge_ids"] == ["e1"]
    assert editor.save(edit)[0] == 200
    edit = editor.edit()
    edit["working_copy"]["scope"]["context"] = "other-context"
    status, result = editor.validate(edit)
    assert status == 200 and "CONTEXT_MISMATCH" in codes(result["checklist"])
    assert result["permission"]["edge_ids"] == []


@pytest.mark.parametrize("route_status", ["allowed", "conditional", "blocked", "unknown"])
def test_U06_permission_projection_four_route_states(editor, route_status):
    path = editor.root / "demo" / "draft.json"
    model = json.loads(path.read_bytes())
    model["edges"][0]["route_status"] = route_status
    path.write_text(json.dumps(model), encoding="utf-8")
    status, result = editor.validate(editor.edit())
    assert status == 200 and result["permission"]["state"] == "valid"
    assert result["permission"]["edge_ids"] == (["e1"] if route_status == "allowed" else [])
    if route_status != "allowed":
        assert result["permission"]["exclusions"][0] == {"edge_id": "e1", "reason": route_status}
    candidate = editor.edit()
    candidate["working_copy"]["scope"].update(
        purpose="candidate", node_ids=[], edge_ids=[], mapping_ids=[],
    )
    status, result = editor.validate(candidate)
    assert status == 200 and result["permission"]["state"] == "candidate"
    assert not result["permission"]["node_ids"]
    unreviewed = editor.edit()
    unreviewed["working_copy"]["nodes"][1]["review_status"] = "draft"
    status, result = editor.validate(unreviewed)
    assert status == 200 and not result["permission"]["edge_ids"]


def test_U11_concurrent_saves_and_damaged_counter(editor):
    first, second = editor.edit(), editor.edit()
    first["working_copy"]["name"] = "first"
    second["working_copy"]["name"] = "second"
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(editor.save, [first, second]))
    assert sorted(status for status, _ in outcomes) == [200, 409]
    saved = next(result for status, result in outcomes if status == 200)
    assert editor.open()["working_copy"] == saved["working_copy"]
    edit = editor.edit()
    path = editor.root / "demo"
    persisted = (path / "draft.json").read_bytes()
    (path / "revision.counter").write_bytes(b"broken")
    for operation in (editor.validate, editor.save):
        status, rejected = operation(edit)
        assert status == 409 and "BASELINE_MISSING" in codes(rejected)
        assert rejected["issues"][0]["path"] == "/revision"
        assert "working_copy" not in rejected["conflict"]
    assert (path / "draft.json").read_bytes() == persisted
    (path / "draft.json").rename(path / "missing-draft.json")
    assert editor.http("GET", "/api/model", params={"model_id": "demo"})[0] == 409
    assert editor.validate(edit)[0] == editor.save(edit)[0] == 409


def test_U11_read_and_commit_drift_resubmit_actual_revision(editor, monkeypatch):
    current = editor.edit()
    current["working_copy"]["name"] = "本地名称"
    current["working_copy"]["layout"]["nodes"]["b"]["x"] = 70
    expected = current["expected_device_sha256"]
    first = editor.load_device("demo", lambda rows: rows[0].update(RBindex="first"))
    status, changed = editor.validate(current)
    assert status == 409 and "CONFIG_CHANGED" in codes(changed)
    assert "permission" not in changed
    preview = changed["conflict"]
    assert (preview["expected_device_sha256"], preview["current_device_sha256"]) == (expected, first)
    assert preview["comparison"]["device_changes"][0]["kind"] == "display"
    assert preview["working_copy"]["revision"] == 4
    assert preview["working_copy"]["name"] == "本地名称"
    pending = {
        "model_id": "demo", "working_copy": preview["working_copy"],
        "expected_revision": 4, "expected_device_sha256": first,
    }
    assert editor.validate(pending)[1]["permission"]["edge_ids"] == ["e1"]
    assert editor.open()["needs_reconcile"]

    verify = ModelStore._verify_device

    def drifted_at_commit(store, snapshot, baseline=None, work=None):
        editor.load_device("demo", lambda rows: rows[0].update(RBindex="second"))
        verify(store, snapshot, baseline, work)

    monkeypatch.setattr(ModelStore, "_verify_device", drifted_at_commit)
    status, failed = editor.save(pending | {"confirm": {"mapping": ["m"]}})
    assert status == 409 and "CONFIG_CHANGED" in codes(failed)
    assert (editor.root / "demo" / "revision.counter").read_text().strip() == "5"
    conflict = failed["conflict"]
    resubmit = conflict["working_copy"]
    assert resubmit["revision"] == editor.open()["revision"] == 4
    assert resubmit["name"] == "本地名称" and resubmit["layout"]["nodes"]["b"]["x"] == 70
    assert resubmit["device_index"][0]["rb_index"] == "second"

    monkeypatch.setattr(ModelStore, "_verify_device", verify)
    pending.update(working_copy=resubmit, expected_device_sha256=conflict["current_device_sha256"])
    third = editor.load_device("demo", lambda rows: rows[0].update(RBindex="third"))
    status, failed = editor.save(pending)
    assert status == 409 and failed["conflict"]["current_device_sha256"] == third
    assert failed["conflict"]["working_copy"]["revision"] == 4
    pending.update(working_copy=failed["conflict"]["working_copy"], expected_device_sha256=third)
    status, saved = editor.save(pending)
    assert status == 200 and saved["revision"] == 6
    assert saved["working_copy"]["name"] == "本地名称"
    assert not editor.open()["needs_reconcile"]
    assert editor.validate(editor.edit())[1]["permission"]["edge_ids"] == ["e1"]


def test_U11_digest_only_sync_and_incomparable_baseline(editor):
    expected = editor.open()["device_sha256"]
    editor.config.write_bytes(editor.config.read_bytes() + b" ")
    current = editor.open()
    digest = current["device_sha256"]
    assert current["needs_reconcile"] and digest != expected
    assert current["comparison"]["device_changes"] == []
    assert not current["comparison"]["index_order_changed"]
    status, saved = editor.save(editor.edit())
    assert status == 200 and saved["revision"] == 5 and not saved["needs_reconcile"]

    path = editor.root / "demo" / "draft.json"
    data = json.loads(path.read_bytes())
    data["device_index"][0]["rb_index"] = "forged-saved-index"
    path.write_text(json.dumps(data), encoding="utf-8")
    read_only = editor.open()
    assert "BASELINE_MISSING" in codes(read_only)
    assert not read_only["needs_reconcile"]
    assert read_only["working_copy"]["scope"]["purpose"] == "candidate"
    read_only_edit = editor.edit()
    for operation in (editor.validate, editor.save):
        status, rejected = operation(read_only_edit)
        assert status == 409 and "BASELINE_MISSING" in codes(rejected)
        assert "working_copy" not in rejected["conflict"] and "permission" not in rejected
    status, rejected = editor.validate(read_only_edit | {"expected_device_sha256": expected})
    assert status == 409 and "BASELINE_MISSING" in codes(rejected)
    assert "working_copy" not in rejected["conflict"]


def test_U11_late_conflict_rebuild_drops_requested_confirmation(editor, monkeypatch):
    edit = editor.edit()
    edit["working_copy"]["mappings"][0]["review_status"] = "draft"
    assert editor.save(edit)[0] == 200
    edit = editor.edit()
    verify = ModelStore._verify_device

    def drift_after_confirmation(store, snapshot, baseline=None, work=None):
        assert work.mappings[0].review_status == "confirmed"
        editor.load_device("demo", lambda rows: rows[0].update(RBindex="changed"))
        verify(store, snapshot, baseline, work)

    monkeypatch.setattr(ModelStore, "_verify_device", drift_after_confirmation)
    status, rejected = editor.save(edit | {"confirm": {"mapping": ["m"]}})
    assert status == 409 and "CONFIG_CHANGED" in codes(rejected)
    safe_copy = rejected["conflict"]["working_copy"]
    assert safe_copy["revision"] == edit["expected_revision"]
    assert safe_copy["mappings"][0]["review_status"] == "draft"


@pytest.mark.parametrize("surrogate_as_key", [False, True])
def test_U03_U10_disk_and_http_json_reject_lone_surrogates(editor, surrogate_as_key):
    edit = editor.edit()
    file = editor.root / "demo" / "draft.json"
    original = file.read_bytes()
    config_bytes = editor.config.read_bytes()
    device_data = json.loads(config_bytes)
    if surrogate_as_key:
        device_data["config"]["\ud800"] = []
    else:
        device_data["config"]["DEMO"][0]["RBindex"] = "\ud800"
    editor.config.write_text(json.dumps(device_data), encoding="utf-8")

    status, rejected = editor.http("GET", "/api/device-labels")
    assert status == 503 and "FORMAT_INVALID" in codes(rejected)
    opened = editor.open()
    assert opened["device_sha256"] is None and opened["working_copy"]["scope"]["purpose"] == "candidate"
    for operation in (editor.validate, editor.save):
        status, rejected = operation(edit)
        assert status == 503 and "FORMAT_INVALID" in codes(rejected)
    assert file.read_bytes() == original
    editor.config.write_bytes(config_bytes)

    draft = json.loads(original)
    if surrogate_as_key:
        draft["nodes"][0]["\ud800"] = "invalid key"
    else:
        draft["nodes"][0]["name"] = "\ud800"
    file.write_text(json.dumps(draft), encoding="utf-8")
    status, rejected = editor.http("GET", "/api/model", params={"model_id": "demo"})
    assert status == 422 and "FORMAT_INVALID" in codes(rejected)
    assert "FORMAT_INVALID" in codes(editor.http("GET", "/api/models")[1])
    assert editor.validate(edit)[0] == editor.save(edit)[0] == 422

    file.write_bytes(original)
    status, rejected = editor.validate(edit | {"working_copy": draft})
    assert status == 422 and "JSON_INVALID" in codes(rejected)
    edit["working_copy"]["name"] = "补充平面 \U0001f680"
    assert editor.save(edit)[0] == 200
    assert editor.open()["working_copy"]["name"] == edit["working_copy"]["name"]


def test_U10_diagnostics_redact_windows_and_posix_paths_inside_pointer_segments(editor):
    edit = editor.edit()
    edit["working_copy"]["nodes"][0].update({
        r"C:\diagnostic\private.txt": None,
        "/diagnostic/private.txt": None,
        "ordinary/field": None,
    })
    status, preview = editor.validate(edit)
    assert status == 200 and not preview["can_save"]
    assert {entry["path"] for entry in preview["checklist"]["issues"]} == {
        "/nodes/0/[redacted]", "/nodes/0/ordinary~1field",
    }
    assert {entry["object_id"] for entry in preview["checklist"]["issues"]} == {"b"}
    status, rejected = editor.save(edit)
    assert status == 422 and "private.txt" not in json.dumps(rejected)

    config = json.loads(editor.config.read_bytes())
    rows = config["config"].pop("DEMO")
    for row in rows:
        row["plc"] = "DEMO"
    rows.append(rows[0].copy())
    config["config"]["C:/diagnostic/private.txt"] = rows
    editor.config.write_text(json.dumps(config), encoding="utf-8")
    status, labels = editor.http("GET", "/api/device-labels")
    assert status == 200 and "private.txt" not in json.dumps(labels)
    duplicate = next(entry for entry in labels["issues"] if entry["code"] == "DUPLICATE_SOURCE_ROW")
    assert duplicate["path"] == "/config/[redacted]/2"
    assert duplicate["source_paths"] == ["/config/[redacted]/0", "/config/[redacted]/2"]
    assert duplicate["keys"] == [{"plc": "DEMO", "tag": "A"}]
    assert duplicate in editor.open()["issues"]
    status, preview = editor.validate(editor.edit())
    assert status == 200 and "private.txt" not in json.dumps(preview)
    assert duplicate in preview["checklist"]["issues"]


def test_U09_retained_directory_and_mpo_references_are_warnings(editor):
    backgrounds = editor.root / "demo" / "backgrounds"
    (backgrounds / "directory.jpg").mkdir(parents=True)
    stream = BytesIO()
    Image.new("RGB", (4, 3)).save(stream, format="MPO", save_all=True,
                                  append_images=[Image.new("RGB", (4, 3), "white")])
    mpo = stream.getvalue()
    with Image.open(BytesIO(mpo)) as image:
        assert image.format == "MPO"
    (backgrounds / "actual-mpo.jpg").write_bytes(mpo)
    route = "/api/backgrounds"
    params = {"model_id": "demo"}
    status, rejected = editor.http("POST", route, mpo, headers={"Content-Type": "image/jpeg"}, params=params)
    assert status == 415 and "BACKGROUND_UNSUPPORTED" in codes(rejected)
    for path, code, expected_status in (("directory.jpg", "BACKGROUND_MISSING", 404),
                                        ("actual-mpo.jpg", "BACKGROUND_UNSUPPORTED", 415)):
        status, rejected = editor.http("GET", route, params=params | {"path": path})
        assert status == expected_status and code in codes(rejected)
        edit = editor.edit()
        edit["working_copy"]["layout"]["background"] = {
            "path": path, "visible": True, "x": 0, "y": 0, "scale": 1,
        }
        status, preview = editor.validate(edit)
        assert status == 200 and preview["can_save"] and code in codes(preview["checklist"])
        status, saved = editor.save(edit)
        assert status == 200 and code in codes(saved)
        reopened = editor.open()
        assert reopened["working_copy"]["layout"]["background"]["path"] == path
        assert code in codes(reopened)
