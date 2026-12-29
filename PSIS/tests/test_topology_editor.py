"""Offline HTTP acceptance at the same loopback boundary used by the editor."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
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

from psis.topology import (
    ModelStore, TopologyError, build_graph, compute_release_v2_content_sha256, parse_document,
)
from psis.topology import storage
from psis.topology_editor.app import create_app

from topology_v2_helpers import demo_v2_dict, dir_digest_map, topcoat_v2_dict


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
            if response.getheader("Content-Disposition") is not None:
                assert response.getheader("Content-Type") == "application/json"
                assert response.getheader("Cache-Control") == "no-store"
            elif response.getheader("Content-Type", "").startswith("application/json"):
                data = json.loads(data)
                if path.startswith("/api"):
                    assert data["api_version"] == 1
                    assert response.getheader("Cache-Control") == "no-store"
            return response.status, data
        finally:
            conn.close()

    def put_fixture(self, case, *, model_id=None, version="2.0"):
        if version == "1.0":
            data = json.loads((FIXTURES / f"{case}_draft.json").read_bytes())
            data["model_id"] = model_id or data["model_id"]
        elif case == "demo":
            data = demo_v2_dict(model_id=model_id or "demo")
        elif case == "topcoat":
            data = topcoat_v2_dict(model_id=model_id or "topcoat-demo")
        else:
            raise ValueError(f"Unknown fixture case {case!r}")
        path = ModelStore(self.root, self.config).model_directory(data["model_id"])
        path.mkdir(parents=True, exist_ok=True)
        (path / "draft.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        (path / "revision.counter").write_bytes(f"{data['revision']}\n".encode("ascii"))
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

    def publish_request(self, model_id="demo"):
        return {key: value for key, value in self.edit(model_id).items() if key != "working_copy"}

    def preview_export(self, request):
        return self.http("GET", "/api/model/export/preview", params=request)

    def publish(self, request):
        return self.http("POST", "/api/model/export", request)

    def release(self, model_id="demo", revision=4, *, download=False):
        return self.http("GET", "/api/model/release", params={
            "model_id": model_id, "revision": revision, "download": str(download).lower(),
        })

    def recovery(self, model_id="demo"):
        return self.http("GET", "/api/model/recovery", params={"model_id": model_id})

    def restore(self, token, model_id="demo"):
        return self.http("POST", "/api/model/recovery", {"model_id": model_id, "restore_token": token})


@contextmanager
def running_editor(root, config, static, *, plc_names=None):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        app = create_app(root, config, port=port, static_root=static, plc_names=plc_names)
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", proxy_headers=False))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 5
            while not server.started and thread.is_alive() and monotonic() < deadline:
                sleep(0.01)
            assert server.started
            yield LocalEditor(port, root, config)
        finally:
            server.should_exit = True
            thread.join(timeout=5)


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


def codes(payload):
    return {row["code"] for row in payload["issues"]}


def permit_edges(payload, view="transit"):
    return next(row for row in payload["permits"] if row["view"] == view)["edge_ids"]


def clear_scope(scope):
    scope["purpose"] = "candidate"
    for field, value in list(scope.items()):
        if isinstance(value, list):
            scope[field] = []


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
    assert set(schema["paths"]) == {
        "/api/models", "/api/model", "/api/model/validate", "/api/device-labels",
        "/api/device-labels/points", "/api/plc-names", "/api/backgrounds", "/api/model/recovery",
        "/api/model/export/preview", "/api/model/export", "/api/model/release",
        "/api/model/upgrade/preview", "/api/model/upgrade",
        "/api/model/catalogs/preview",
        "/api/model/rules/preview",
    }
    shapes = schema["components"]["schemas"]
    assert "Confirm" in shapes and "Draft" in shapes and "DraftV2" in shapes
    for name in ("EditModel", "SaveModel"):
        props = shapes[name]["properties"]
        wc = json.dumps(props["working_copy"])
        assert "#/components/schemas/DraftV2" in wc and "#/components/schemas/Draft\"" in wc
        for field in ("confirm_keys", "withdraw_keys"):
            text = json.dumps(props[field])
            assert "PlainObjectKey" in text and "PurposePermissionKey" in text and "VersionedObjectKey" in text
    assert "#/components/schemas/Confirm" in json.dumps(shapes["SaveModel"]["properties"]["confirm"])
    catalog = schema["paths"]["/api/model/catalogs/preview"]
    assert set(catalog) == {"post"}
    assert catalog["post"]["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/CatalogPreviewRequest",
    }
    assert catalog["post"]["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/CatalogPreviewResponse",
    }
    request = shapes["CatalogPreviewRequest"]["properties"]
    assert request["edit"]["$ref"] == "#/components/schemas/EditModel"
    assert request["input"]["discriminator"]["propertyName"] == "kind"
    assert len(request["input"]["oneOf"]) == 3
    response = shapes["CatalogPreviewResponse"]["properties"]
    assert set(response) == {"api_version", "candidate", "changes", "source", "collected_at", "validation"}
    assert response["candidate"]["$ref"] == "#/components/schemas/DraftV2"
    assert response["validation"]["$ref"] == "#/components/schemas/ValidationState"
    rule = schema["paths"]["/api/model/rules/preview"]
    assert set(rule) == {"post"}
    assert rule["post"]["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/RulePreviewRequest",
    }
    assert rule["post"]["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/RulePreviewResponse",
    }
    assert shapes["RulePreviewRequest"]["properties"]["edit"]["$ref"] == "#/components/schemas/EditModel"
    assert set(shapes["RulePreviewResponse"]["properties"]) == {
        "api_version", "model_id", "revision", "result", "conditions",
    }


def test_U01_v1_readonly_http_and_release_replay(editor):
    v1_dir = editor.put_fixture("demo", model_id="demo-v1", version="1.0")
    rel_bytes = (FIXTURES / "demo_release.json").read_bytes()
    rel_data = json.loads(rel_bytes)
    rel_data["model_id"] = "demo-v1"
    rel_raw = json.dumps(rel_data, ensure_ascii=False).encode("utf-8")
    (v1_dir / "releases").mkdir()
    (v1_dir / "releases" / "4.json").write_bytes(rel_raw)
    before = dir_digest_map(v1_dir)

    opened = editor.open("demo-v1")
    assert opened["read_only"] is True and opened["working_copy"]["schema_version"] == "1.0"
    assert editor.release("demo-v1", revision=4, download=True) == (200, rel_raw)
    status, viewed = editor.release("demo-v1", revision=4)
    assert status == 200 and viewed["permission"]["edge_ids"] == ["e1"]

    req = editor.edit("demo-v1")
    assert editor.save(req)[0] == 409 and "MODEL_READ_ONLY" in codes(editor.save(req)[1])
    assert editor.publish(editor.publish_request("demo-v1"))[0] == 409
    assert editor.http("POST", "/api/backgrounds", _png("red"), headers={"Content-Type": "image/png"},
                       params={"model_id": "demo-v1"})[0] == 409
    assert editor.save(req | {"confirm": {"bad": ["x"]}})[0] == 422
    assert editor.save(req | {"confirm_keys": None})[0] == 422
    assert dir_digest_map(v1_dir) == before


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
                               "kind": "rework", "review_status": "draft", "channel_identity": None})
    new_edge = e1 | {"edge_id": "third", "kind": "sequencing", "review_status": "draft", "channel_identity": None}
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
    assert len(permit_edges(valid, "production")) == 8
    assert len(permit_edges(valid, "transit")) == 6
    assert {"direct1", "direct2", "direct3"} <= set(permit_edges(valid, "transit"))
    next(edge for edge in working["working_copy"]["edges"] if edge["edge_id"] == fault)["route_status"] = "allowed"
    if fault == "cross":
        working["working_copy"]["production_relations"].append({
            "relation_id": "rel_cross", "production_section_id": "ps_tc", "edge_id": "cross",
            "kind": "forward", "rule_applicability_ids": [], "review_status": "confirmed",
            "owner": "测试核对人", "effective_from": "2026-12-01", "context": "demo",
            "evidence": [{"source": "离线合成工艺规范", "version_or_date": "v1", "locator": "rel:cross"}],
        })
        working["working_copy"]["scope"]["production_relation_ids"].append("rel_cross")
    result = editor.validate(working)[1]
    assert result["permission"]["state"] == "valid"
    for view in ("permitted", "production", "storage", "transit"):
        assert fault not in permit_edges(result, view)
    (directory / "draft.json").write_text(json.dumps(working["working_copy"], ensure_ascii=False), encoding="utf-8")
    status, blocked = editor.validate(editor.edit(model_id))
    assert status == 200 and blocked["permission"]["state"] == "invalid"
    for pv in blocked["permits"]:
        assert pv["node_ids"] == [] and pv["edge_ids"] == []
    assert "BASELINE_CONFLICT" in codes(blocked["checklist"])
    assert len(blocked["validated_draft"]["edges"]) == 24
    request = editor.publish_request(model_id)
    status, preview = editor.preview_export(request)
    assert status == 200 and not preview["can_publish"]
    for pv in preview["permits"]:
        assert pv["edge_ids"] == []
    assert "BASELINE_CONFLICT" in codes(preview["checklist"])
    assert editor.publish(request)[0] == 422
    assert not (directory / "releases").exists()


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


def test_A03_equivalent_topcoat_points_reconciled_against_current_config(editor):
    directory = editor.put_fixture("topcoat")
    model_id = directory.name

    def equivalent(rows, extra=0):
        for line, count in enumerate((98, 99, 97), start=1):
            rows.extend({"tag": f"line-{line}-{num}", "process_area": f"synthetic-buffer-{line}"}
                        for num in range(count - 1 + (extra if line == 2 else 0)))
        rows.append({"tag": "hub-only", "process_area": "synthetic-transfer"})

    editor.load_device("topcoat", equivalent)
    request = editor.edit(model_id)
    hub = next(node for node in request["working_copy"]["nodes"] if node["node_id"] == "hub")
    hub.update(binding_status="mapped", note="")
    example = request["working_copy"]["mappings"][0]
    request["working_copy"]["mappings"].append(example | {
        "mapping_id": "transfer-only", "node_id": "hub", "process_area": "synthetic-transfer",
        "review_status": "draft",
    })
    assert editor.save(request)[0] == 200

    def verify(count2):
        status, validation = editor.validate(editor.edit(model_id))
        assert status == 200
        summary = validation["mapping_summary"]
        by_id = {row["mapping_id"]: {(key["plc"], key["tag"]) for key in row["keys"]}
                 for row in summary["mappings"]}
        assert tuple(len(by_id[mid]) for mid in ("m1", "m2", "m3")) == (98, count2, 97)
        assert by_id["transfer-only"] == {("DEMO", "hub-only")}
        assert by_id["transfer-only"].isdisjoint(by_id["m1"] | by_id["m2"] | by_id["m3"])
        assert len(by_id["m1"] | by_id["m2"] | by_id["m3"]) == 98 + count2 + 97

    verify(99)
    editor.load_device("topcoat", lambda rows: equivalent(rows, extra=1))
    assert editor.open(model_id)["comparison"]["affected_ids"]["mapping"] == ["m2"]
    verify(100)


@pytest.mark.parametrize("same_node", [True, False])
def test_A04_binding_overlap_outside_scope_blocks_both_exports(editor, same_node):
    edit = editor.edit()
    work = edit["working_copy"]
    node = work["nodes"][0] if same_node else work["nodes"][1]
    node.update(binding_status="mapped", note="")
    work["mappings"].append(work["mappings"][0] | {
        "mapping_id": "overlap", "node_id": node["node_id"], "review_status": "draft",
    })
    # Retain independent confirmed objects while excluding the conflicting binding from the range.
    if not same_node:
        clear_scope(work["scope"])
        work["scope"].update(purpose="confirmed", node_ids=["b"], mapping_ids=["m"])
    assert editor.save(edit)[0] == 200
    edit = editor.edit()
    assert "overlap" not in edit["working_copy"]["scope"]["mapping_ids"]
    assert "KEY_OVERLAP" in codes(editor.validate(edit)[1]["checklist"])
    for purpose in ("confirmed", "candidate"):
        if edit["working_copy"]["scope"]["purpose"] != purpose:
            clear_scope(edit["working_copy"]["scope"])
            assert editor.save(edit)[0] == 200
            edit = editor.edit()
        request = editor.publish_request()
        status, blocked = editor.preview_export(request)
        assert status == 200 and not blocked["can_publish"]
        assert "KEY_OVERLAP" in codes(blocked["checklist"])
        assert editor.publish(request)[0] == 422
        assert editor.release(revision=request["expected_revision"])[0] == 404


def _broken_model(editor):
    original_request = editor.edit()
    assert editor.save(original_request)[0] == 200
    directory = editor.root / "demo"
    (directory / "draft.json").write_bytes(b"broken model bytes")
    return directory


def test_A07_recovery_reads_backup_and_preserves_original_bytes(editor):
    directory = _broken_model(editor)
    paths = [directory / name for name in ("draft.json", "previous.json", "revision.counter")]
    before = [path.read_bytes() for path in paths]
    status, preview = editor.recovery()
    assert status == 200 and preview["action"] == "restore_backup"
    assert preview["backup"]["revision"] == 4 and preview["rebuild_preview"] is None
    assert [path.read_bytes() for path in paths] == before
    assert not (directory / "damaged").exists()
    status, restored = editor.restore(preview["restore_token"])
    assert status == 200 and restored["revision"] == 6
    assert editor.open()["working_copy"] == restored["working_copy"]
    assert restored["working_copy"]["edges"] == preview["backup"]["working_copy"]["edges"]
    assert restored["working_copy"]["mappings"] == preview["backup"]["working_copy"]["mappings"]
    assert restored["working_copy"]["layout"] == preview["backup"]["working_copy"]["layout"]
    assert paths[1].read_bytes() == before[1]
    assert (directory / "damaged" / f"{sha256(before[0]).hexdigest()}.json").read_bytes() == before[0]
    assert editor.restore(preview["restore_token"])[0] == 409
    assert editor.recovery()[0] == 409


@pytest.mark.parametrize("change,code", [
    ("backup", "REVISION_CONFLICT"), ("draft", "REVISION_CONFLICT"),
    ("counter", "REVISION_CONFLICT"), ("device", "CONFIG_CHANGED"),
    ("model", "REVISION_CONFLICT"), ("restart", "REVISION_CONFLICT"),
])
def test_A07_recovery_token_invalidated_by_each_bound_input(editor, change, code):
    directory = _broken_model(editor)
    token = editor.recovery()[1]["restore_token"]
    if change == "restart":
        with running_editor(editor.root, editor.config, editor.root.parent / "static") as restarted:
            status, rejected = restarted.restore(token)
    elif change == "model":
        other = editor.put_fixture("demo", model_id="other")
        (other / "previous.json").write_bytes((other / "draft.json").read_bytes())
        (other / "draft.json").write_bytes((directory / "draft.json").read_bytes())
        status, rejected = editor.restore(token, "other")
    else:
        path = {
            "backup": directory / "previous.json", "draft": directory / "draft.json",
            "device": editor.config,
        }.get(change)
        if path is not None:
            path.write_bytes(path.read_bytes() + b" ")
        else:
            (directory / "revision.counter").write_bytes(b"6")
        status, rejected = editor.restore(token)
    assert status == 409 and code in codes(rejected)
    assert (directory / "draft.json").read_bytes().startswith(b"broken model")
    assert not (directory / "damaged").exists()


def test_A07_missing_unknown_or_invalid_recovery_inputs(editor):
    directory = _broken_model(editor)
    target = directory / "draft.json"
    previous = directory / "previous.json"
    backup = previous.read_bytes()
    target.write_bytes(b'{"schema_version":"4.0"}')
    status, unknown = editor.recovery()
    assert status == 422 and unknown["issues"][0]["path"] == "/draft.json/schema_version"
    target.write_bytes(b"bad")
    previous.write_bytes(b"bad")
    status, rejected = editor.recovery()
    assert status == 422
    assert {entry["path"] for entry in rejected["issues"]} == {"/draft.json", "/previous.json"}
    previous.write_bytes(backup)
    counter = directory / "revision.counter"
    counter.unlink()
    assert editor.recovery()[0] == 409
    counter.write_bytes(b"5")
    editor.config.unlink()
    assert editor.recovery()[0] == 503
    editor.load_device("demo")
    target.unlink()
    status, restored = editor.restore(editor.recovery()[1]["restore_token"])
    assert status == 200 and restored["revision"] == 6
    assert not (directory / "damaged").exists()


def test_A08_diagnostic_follows_same_original_through_role_change_and_restart(editor):
    request = editor.publish_request()
    assert editor.publish(request)[0] == 201
    release = editor.release(download=True)[1]
    directory = editor.root / "demo"
    target = directory / "draft.json"
    original = json.loads(target.read_bytes())
    original["device_index"][0]["rb_index"] = "different stored index"
    raw = json.dumps(original).encode()
    target.write_bytes(raw)
    assert "BASELINE_MISSING" in codes(editor.open())
    ledger = directory / storage._DIAGNOSTICS
    assert json.loads(ledger.read_bytes()) == {sha256(raw).hexdigest(): {
        "revision": 4, "file": "draft.json", "reason": "same_config_different_index",
    }}
    editor.config.write_bytes(editor.config.read_bytes() + b" ")
    with running_editor(editor.root, editor.config, editor.root.parent / "static") as restarted:
        assert "BASELINE_MISSING" in codes(restarted.open())
        working = restarted.edit()
        for attempt in (restarted.validate, restarted.save):
            status, blocked = attempt(working)
            assert status == 409 and "BASELINE_MISSING" in codes(blocked)
            assert "working_copy" not in blocked["conflict"]
        status, preflight = restarted.preview_export(restarted.publish_request())
        assert status == 200 and not preflight["can_publish"]
        assert preflight["device_sha256"] == sha256(editor.config.read_bytes()).hexdigest()
        assert preflight["permission"]["edge_ids"] == []
        assert restarted.publish(restarted.publish_request())[0] == 409
        status, rebuild = restarted.recovery()
        assert status == 200 and rebuild["action"] == "rebuild_baseline" and rebuild["backup"] is None
        status, rebuilt = restarted.restore(rebuild["restore_token"])
        assert status == 200 and rebuilt["revision"] == 5 and not rebuilt["needs_reconcile"]
        assert "BASELINE_MISSING" not in codes(rebuilt)
        assert "BASELINE_MISSING" in codes({"issues": rebuilt["resolved_issues"]})
        work = rebuilt["working_copy"]
        assert work["scope"]["purpose"] == "candidate"
        assert {item["review_status"] for field in ("nodes", "edges", "mappings") for item in work[field]} == {"draft"}
        assert {field: work[field] for field in ("name", "layout")} == {
            field: original[field] for field in ("name", "layout")
        }
        previous = directory / "previous.json"
        assert previous.read_bytes() == raw
        saved = restarted.edit()
        saved["working_copy"]["name"] = "After rebuild"
        assert restarted.save(saved)[1]["revision"] == 6
        # The exact old original can move to the backup role without losing its mark.
        previous.write_bytes(raw)
        target.write_bytes(b"broken newer draft")
        status, restore = restarted.recovery()
        assert status == 200 and restore["restore_token"] is None
        assert "BASELINE_MISSING" in codes(restore["backup"])
        assert restarted.release(download=True)[1] == release


def test_A08_backup_mark_discovered_during_preview(editor):
    directory = _broken_model(editor)
    backup = directory / "previous.json"
    data = json.loads(backup.read_bytes())
    data["device_index"][0]["rb_index"] = "different backup index"
    raw = json.dumps(data).encode()
    backup.write_bytes(raw)
    status, rejected = editor.recovery()
    assert status == 200 and rejected["restore_token"] is None
    ledger = json.loads((directory / storage._DIAGNOSTICS).read_bytes())
    assert ledger[sha256(raw).hexdigest()]["file"] == "previous.json"
    editor.config.write_bytes(editor.config.read_bytes() + b" ")
    with running_editor(editor.root, editor.config, editor.root.parent / "static") as restarted:
        status, rejected = restarted.recovery()
        assert status == 200 and rejected["restore_token"] is None
        assert "BASELINE_MISSING" in codes(rejected["backup"])
        (directory / "draft.json").write_bytes(raw)
        assert "BASELINE_MISSING" in codes(restarted.open())


@pytest.mark.parametrize("mode,change,kind,affected", [
    ("all", "display", "display", False),
    ("all", "order", None, False),
    ("all", "summary", None, False),
    ("all", "add", "added", True),
    ("selected", "add", "added", False),
    ("selected", "remove", "removed", True),
    ("selected", "move", "source_labels", True),
    ("selected", "alias", "source_labels", True),
    ("selected", "excluded_alias", "source_labels", False),
])
def test_A08_device_comparisons_retain_only_qualified_reviews(editor, mode, change, kind, affected):
    target = editor.root / "demo" / "draft.json"
    draft = json.loads(target.read_bytes())
    key = {"plc": "DEMO", "tag": "A"}
    if mode == "selected":
        draft["mappings"][0].update(mode="selected", selected_keys=[key])
    if change == "excluded_alias":
        draft["excluded_keys"] = [{"plc": "DEMO", "tag": "B", "reason": "Test exclusion"}]
    target.write_text(json.dumps(draft), encoding="utf-8")
    if change == "summary":
        editor.config.write_bytes(editor.config.read_bytes() + b" ")
    else:
        transforms = {
            "display": lambda rows: rows[0].update(RBindex="new display"),
            "order": lambda rows: rows.reverse(),
            "add": lambda rows: rows.append(rows[0] | {"tag": "C"}),
            "remove": lambda rows: rows.pop(0),
            "move": lambda rows: rows[0].update(process_area="different label"),
            "alias": lambda rows: rows.append(rows[0] | {"process_area": "another source"}),
            "excluded_alias": lambda rows: rows.append(rows[1] | {"process_area": "another source"}),
        }
        editor.load_device("demo", transforms[change])
    state = editor.open()
    diff = state["comparison"]
    assert state["needs_reconcile"] and diff["summary_only"] == (change == "summary")
    assert diff["previous_sha256"] != diff["current_sha256"]
    if change == "order":
        assert diff["index_order_changed"]
    assert [row["kind"] for row in diff["device_changes"]] == ([kind] if kind else [])
    assert diff["affected_ids"].get("mapping", []) == (["m"] if affected else [])
    assert diff["affected_ids"].get("node", []) == (["b"] if affected else [])
    assert diff["affected_ids"].get("edge", []) == (["e1", "e2"] if affected else [])
    assert diff["scope_changed"] == affected
    assert diff["affected_exclusions"] == ([{"plc": "DEMO", "tag": "B"}] if change == "excluded_alias" else [])
    work = state["working_copy"]
    assert {node["node_id"]: node["review_status"] for node in work["nodes"]} == {
        "b": "draft" if affected else "confirmed", "t": "confirmed",
    }
    assert work["mappings"][0]["review_status"] == ("draft" if affected else "confirmed")
    if mode == "selected":
        assert work["mappings"][0]["selected_keys"] == [key]
    status, verified = editor.validate(editor.edit())
    assert status == 200 and permit_edges(verified, "transit") == ([] if affected else ["e1"])
    if change == "add" and mode == "selected":
        assert {"plc": "DEMO", "tag": "C"} in verified["checklist"]["unassigned_keys"]
    if change in {"move", "remove"}:
        assert "KEY_OUTSIDE_LABEL" in codes(verified["checklist"])
    if change in {"alias", "excluded_alias"}:
        assert "SOURCE_ALIAS" in codes(verified["checklist"])
    status, saved = editor.save(editor.edit() | {"confirm_keys": [{"type": "mapping", "id": "m"}]})
    assert status == 200
    assert saved["revision"] == 5 and not saved["needs_reconcile"]
    assert not editor.open()["needs_reconcile"]
    if affected:
        assert saved["working_copy"]["mappings"][0]["review_status"] == "draft"


def test_A08_failed_diagnostic_write_remains_closed_until_persisted(editor, monkeypatch):
    assert editor.publish(editor.publish_request())[0] == 201
    released = editor.release(download=True)[1]
    directory = editor.root / "demo"
    target = directory / "draft.json"
    data = json.loads(target.read_bytes())
    data["device_index"][0]["rb_index"] = "different stored index"
    raw = json.dumps(data).encode()
    target.write_bytes(raw)
    write = storage._replace_bytes

    def deny_ledger(path, content):
        if path.name == storage._DIAGNOSTICS:
            raise OSError("diagnostic write fault")
        return write(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "_replace_bytes", deny_ledger)
        opened = editor.open()
        assert "IO_FAILED" in codes(opened) and not opened["needs_reconcile"]
        assert opened["working_copy"]["scope"]["node_ids"] == []
        editor.config.write_bytes(editor.config.read_bytes() + b" ")
        once = editor.edit()
        assert editor.validate(once)[0] == 503
        assert editor.save(once)[0] == 503
        assert editor.preview_export(editor.publish_request())[0] == 503
        assert editor.publish(editor.publish_request())[0] == 503
        assert editor.recovery()[0] == 503
        assert target.read_bytes() == raw
        assert editor.release(download=True)[1] == released
    assert "BASELINE_MISSING" in codes(editor.open())
    assert sha256(raw).hexdigest() in json.loads((directory / storage._DIAGNOSTICS).read_bytes())


def _markable_original(path):
    draft = json.loads(path.read_bytes())
    draft["device_index"][0]["rb_index"] = "different from the live index"
    raw = json.dumps(draft).encode()
    path.write_bytes(raw)
    return raw


@pytest.mark.parametrize("entry,fault", [
    ("open", "device"), ("open", "draft"), ("rebuild", "device"), ("backup", "device"),
])
def test_A08_discovery_lands_before_locked_reread_fault(editor, monkeypatch, entry, fault):
    directory = _broken_model(editor) if entry == "backup" else editor.root / "demo"
    draft = directory / "draft.json"
    original = directory / "previous.json" if entry == "backup" else draft
    raw = _markable_original(original)
    original_read = storage._regular_bytes
    device_read = storage.load_device_index
    reads = 0

    def fail_second_draft_read(path):
        nonlocal reads
        if path == original:
            reads += 1
            if reads == 2:
                raise OSError("locked draft read temporarily unavailable")
        return original_read(path)

    def fail_second_device_read(config):
        nonlocal reads
        reads += 1
        if reads == 2:
            raise storage.error("IO_FAILED", "", "Device temporarily unavailable", "Retry")
        return device_read(config)

    with monkeypatch.context() as patch:
        if fault == "device":
            patch.setattr(storage, "load_device_index", fail_second_device_read)
        else:
            patch.setattr(storage, "_regular_bytes", fail_second_draft_read)
        if entry == "open" and fault == "device":
            opened = editor.open()
            assert opened["device_sha256"] is None and "IO_FAILED" in codes(opened)
        else:
            status = editor.http("GET", "/api/model", params={"model_id": "demo"})[0] if entry == "open" else (
                editor.recovery()[0]
            )
            assert status == 503
    assert reads >= 2
    record = json.loads((directory / storage._DIAGNOSTICS).read_bytes())
    assert record[sha256(raw).hexdigest()]["file"] == original.name
    editor.config.write_bytes(editor.config.read_bytes() + b" ")
    with running_editor(editor.root, editor.config, editor.root.parent / "static") as restarted:
        if entry == "backup":
            status, preview = restarted.recovery()
            assert status == 200 and preview["restore_token"] is None
            assert "BASELINE_MISSING" in codes(preview["backup"])
            # Verify the same protected bytes when moved back into the current role.
            draft.write_bytes(raw)
        assert "BASELINE_MISSING" in codes(restarted.open())
        assert restarted.validate(restarted.edit())[0] == 409


def test_A08_observed_original_can_switch_roles_before_the_lock(editor, monkeypatch):
    directory = editor.root / "demo"
    current = directory / "draft.json"
    raw = _markable_original(current)
    locked = ModelStore._locked

    @contextmanager
    def switch_roles(store, model_id, *, create=False):
        with locked(store, model_id, create=create) as held:
            (directory / "previous.json").write_bytes(raw)
            current.write_bytes(b"new damage during discovery")
            editor.config.write_bytes(editor.config.read_bytes() + b" ")
            yield held

    with monkeypatch.context() as patch:
        patch.setattr(ModelStore, "_locked", switch_roles)
        assert editor.http("GET", "/api/model", params={"model_id": "demo"})[0] == 422
    with running_editor(editor.root, editor.config, editor.root.parent / "static") as restarted:
        status, preview = restarted.recovery()
        assert status == 200 and "BASELINE_MISSING" in codes(preview["backup"])
        assert preview["restore_token"] is None


def test_A07_marked_revision_remains_a_history_floor_after_current_damage(editor):
    assert editor.save(editor.edit())[1]["revision"] == 5
    stale = editor.edit()
    directory = editor.root / "demo"
    current = directory / "draft.json"
    _markable_original(current)
    assert "BASELINE_MISSING" in codes(editor.open())
    current.write_bytes(b"damaged revision five")
    counter = directory / "revision.counter"
    counter.write_bytes(b"4")
    status, rejected = editor.recovery()
    assert status == 409 and "BASELINE_MISSING" in codes(rejected)
    assert rejected["issues"][0]["path"] == "/revision"
    counter.write_bytes(b"5")
    status, restored = editor.restore(editor.recovery()[1]["restore_token"])
    assert status == 200 and restored["revision"] == 6
    assert editor.save(stale)[0] == 409


@pytest.mark.parametrize("defect", ["empty", "missing_reason"])
def test_A08_defective_baseline_ledger_blocks_authority(editor, defect):
    directory = editor.root / "demo"
    original = directory / "draft.json"
    raw = _markable_original(original)
    assert "BASELINE_MISSING" in codes(editor.open())
    diagnostic = directory / storage._DIAGNOSTICS
    ledger = json.loads(diagnostic.read_bytes())
    if defect == "empty":
        ledger.clear()
    else:
        del ledger[sha256(raw).hexdigest()]["reason"]
    diagnostic.write_text(json.dumps(ledger), encoding="utf-8")
    editor.config.write_bytes(editor.config.read_bytes() + b" ")
    opened = editor.open()
    assert "IO_FAILED" in codes(opened) and opened["working_copy"]["scope"]["edge_ids"] == []
    assert editor.validate(editor.edit())[0] == 503
    assert editor.save(editor.edit())[0] == 503
    assert editor.preview_export(editor.publish_request())[0] == 503
    assert editor.publish(editor.publish_request())[0] == 503
    assert editor.recovery()[0] == 503
    assert original.read_bytes() == raw


@pytest.mark.parametrize("fault", ["config", "draft-replace", "backup-replace"])
def test_A07_failed_rebuild_preserves_recoverable_backup(editor, monkeypatch, fault):
    assert editor.save(editor.edit())[1]["revision"] == 5
    directory = editor.root / "demo"
    current = directory / "draft.json"
    backup = directory / "previous.json"
    marked = _markable_original(current)
    original_backup = backup.read_bytes()
    token = editor.recovery()[1]["restore_token"]
    real_replace = storage.os.replace
    real_verify = ModelStore._verify_device

    def fail_replace(source, destination):
        failed_target = "draft.json" if fault == "draft-replace" else "previous.json"
        if destination.name == failed_target:
            raise OSError("final replacement failed")
        return real_replace(source, destination)

    def change_device(store, snapshot, baseline=None, work=None):
        editor.config.write_bytes(editor.config.read_bytes() + b" ")
        real_verify(store, snapshot, baseline, work)

    with monkeypatch.context() as patch:
        if fault == "config":
            patch.setattr(ModelStore, "_verify_device", change_device)
            assert editor.restore(token)[0] == 409
        else:
            patch.setattr(storage.os, "replace", fail_replace)
            assert editor.restore(token)[0] == 503
    assert current.read_bytes() == marked
    assert backup.read_bytes() == original_backup
    current.write_bytes(b"damaged after failed rebuild")
    status, restore = editor.recovery()
    assert status == 200 and restore["action"] == "restore_backup" and restore["backup"]["revision"] == 4
    status, saved = editor.restore(restore["restore_token"])
    assert status == 200 and saved["revision"] == 7


def test_A09_export_preview_blank_id_is_json_validation_error(editor):
    status, rejected = editor.preview_export(editor.publish_request() | {"model_id": " \t　"})
    assert status == 422 and "FORMAT_INVALID" in codes(rejected)
    assert rejected["issues"][0]["path"] == "/model_id"


def test_A09_frozen_external_warning_view_does_not_expose_untrusted_paths(editor):
    editor.load_device("demo", lambda rows: rows.insert(1, dict(rows[0])))
    edit = editor.edit()
    edit["working_copy"]["layout"]["background"] = {
        "path": "unavailable.png", "visible": True, "x": 0, "y": 0, "scale": 1,
    }
    assert editor.save(edit)[1]["revision"] == 5
    assert editor.publish(editor.publish_request())[0] == 201
    target = editor.root / "demo" / "releases" / "5.json"
    frozen = json.loads(target.read_bytes())
    sensitive = "C:\\private\\source-file.json"
    for entry in frozen["checklist"]["issues"]:
        if entry["code"] not in {"BACKGROUND_MISSING", "DUPLICATE_SOURCE_ROW"}:
            continue
        entry.update(message=sensitive, suggestion=sensitive, related_ids=[sensitive],
                     keys=[{"plc": sensitive, "tag": "untrusted-key"}])
        if entry["code"] == "BACKGROUND_MISSING":
            entry["source_paths"] = [sensitive]
        else:
            entry["source_paths"] = [sensitive, entry["path"]]
    frozen["freeze"]["content_sha256"] = compute_release_v2_content_sha256(frozen)
    original = json.dumps(frozen).encode()
    target.write_bytes(original)
    status, viewed = editor.release(revision=5)
    assert status == 200
    hints = [entry for entry in viewed["release_view"]["checklist"]["issues"]
             if entry["code"] in {"BACKGROUND_MISSING", "DUPLICATE_SOURCE_ROW"}]
    assert len(hints) == 2
    for hint in hints:
        assert all(not hint[field] for field in ("related_ids", "keys", "source_paths"))
        assert "source-file.json" not in json.dumps(hint)
    assert editor.release(revision=5, download=True) == (200, original)


def test_A09_confirmed_subset_and_candidate_keep_full_frozen_graph(editor):
    edit = editor.edit()
    edit["working_copy"]["scope"]["edge_ids"] = ["e1"]
    assert editor.save(edit)[1]["revision"] == 5
    request = editor.publish_request()
    status, preview = editor.preview_export(request)
    assert status == 200 and preview["can_publish"]
    assert permit_edges(preview, "transit") == ["e1"]
    status, receipt = editor.publish(request)
    assert status == 201 and receipt["revision"] == 5 and receipt["scope"] == preview["scope"]
    frozen = editor.release(revision=5, download=True)[1]
    viewed = editor.release(revision=5)[1]
    assert permit_edges(viewed, "transit") == ["e1"]
    view = viewed["release_view"]
    assert view["mappings"][0]["resolved_keys"] == [{"plc": "DEMO", "tag": tag} for tag in "AB"]
    assert view["mappings"][0]["owner"]
    assert {row["key"]["id"] for row in receipt["checklist"]["excluded"]} == {"e2"}
    assert len(view["edges"]) == 2 and view["edges"][0]["evidence"]
    assert not editor.preview_export(request)[1]["can_publish"]
    assert "RELEASE_EXISTS" in codes(editor.preview_export(request)[1]["checklist"])
    edit = editor.edit()
    clear_scope(edit["working_copy"]["scope"])
    assert editor.save(edit)[1]["revision"] == 6
    assert editor.publish(editor.publish_request())[0] == 201
    candidate = editor.release(revision=6)[1]
    assert len(candidate["release_view"]["edges"]) == 2 and candidate["permission"]["node_ids"] == []
    assert editor.release(revision=5, download=True)[1] == frozen
    assert editor.publish(request)[0] == 409


def test_A09_release_same_bytes_and_offline_replay_with_source_alias(editor, tmp_path, monkeypatch):
    editor.load_device("demo", lambda rows: rows.append(rows[0] | {"process_area": "other exact label"}))
    edit = editor.edit()
    clear_scope(edit["working_copy"]["scope"])
    edit["working_copy"]["layout"]["background"] = {
        "path": "retained.png", "visible": False, "x": 0, "y": 0, "scale": 1,
    }
    assert editor.save(edit)[1]["revision"] == 5
    assert editor.publish(editor.publish_request())[0] == 201
    target = editor.root / "demo" / "releases" / "5.json"
    original = target.read_bytes()
    editor.config.unlink()
    read = Path.read_bytes
    reads = []

    def count_reads(path):
        if path == target:
            reads.append(path)
        return read(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", count_reads)
        status, downloaded = editor.release(revision=5, download=True)
    assert reads == [target]
    assert status == 200 and downloaded == original
    projected = editor.release(revision=5)[1]["release_view"]
    release = parse_document(downloaded)
    assert {"SOURCE_ALIAS", "BACKGROUND_MISSING"} <= {entry.code for entry in release.checklist.issues}
    assert projected["checklist"] != release.checklist.model_dump()
    offline = ModelStore(tmp_path / "standalone", tmp_path / "no-device-input.json")
    destination = offline.model_directory("demo") / "releases" / "5.json"
    destination.parent.mkdir(parents=True)
    destination.write_bytes(downloaded)
    replayed = offline.load_release("demo", 5)
    physical = build_graph(replayed, "physical")
    assert {row.edge_id for row in physical.adjacent("b", "out").edges} == {"e1", "e2"}
    assert {row.edge_id for row in physical.adjacent("t", "in").edges} == {"e1", "e2"}
    assert not build_graph(replayed, "transit").graph.edges
    for field in ("frozen", "checklist"):
        invalid = json.loads(original)
        if field == "frozen":
            invalid["mappings"][0]["resolved_keys"].pop()
        else:
            invalid["checklist"]["issues"] = [entry for entry in invalid["checklist"]["issues"]
                                               if entry["code"] != "SOURCE_ALIAS"]
        target.write_text(json.dumps(invalid), encoding="utf-8")
        status, blocked = editor.release(revision=5, download=True)
        assert status == 422 and "RELEASE_INCONSISTENT" in codes(blocked)
    target.write_bytes(original)
    assert editor.release(revision=5, download=True) == (200, original)


def test_A09_publish_race_and_failed_commit_are_atomic(editor, monkeypatch):
    directory = editor.root / "demo"
    request = editor.publish_request()
    original = (directory / "draft.json").read_bytes()
    stages = storage.os.link

    def deny_release(source, destination):
        if destination.parent.name == "releases":
            raise OSError("release write fault")
        return stages(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "link", deny_release)
        assert editor.publish(request)[0] == 503
        assert editor.release()[0] == 404
    verify = ModelStore._verify_device

    def change_device(store, snapshot, baseline=None, work=None):
        editor.config.write_bytes(editor.config.read_bytes() + b" ")
        verify(store, snapshot, baseline, work)

    with monkeypatch.context() as patch:
        patch.setattr(ModelStore, "_verify_device", change_device)
        status, failed = editor.publish(request)
        assert status == 409 and "CONFIG_CHANGED" in codes(failed)
        assert failed["conflict"]["comparison"]["summary_only"]
        assert editor.release()[0] == 404
        assert (directory / "draft.json").read_bytes() == original
    assert editor.save(editor.edit())[1]["revision"] == 5
    valid = editor.publish_request()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(editor.publish, (valid, valid)))
    assert sorted(status for status, payload in results) == [201, 409]
    assert "RELEASE_EXISTS" in codes(next(payload for status, payload in results if status == 409))
    target = directory / "releases" / "5.json"
    assert editor.release(revision=5, download=True) == (200, target.read_bytes())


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
    created["channel_identity"] = None
    forged["working_copy"]["edges"].append(created)
    forged["working_copy"]["device_index"] *= 2
    forged["working_copy"]["device_sha256"] = "0" * 64
    status, preview = editor.validate(forged)
    assert status == 200
    assert preview["validated_draft"]["device_index"] == edit["working_copy"]["device_index"]
    assert preview["validated_draft"]["edges"][-1]["review_status"] == "draft"
    assert draft.read_bytes() == original
    assert editor.save(edit | {"confirm": {"missing_kind": ["b"]}})[0] == 422
    assert editor.save(edit | {"confirm_keys": [{"type": "mapping", "id": "absent"}]})[0] == 422

    edit["working_copy"]["mappings"][0]["review_status"] = "draft"
    status, revoked = editor.save(edit)
    assert status == 200 and revoked["revision"] == 5
    assert revoked["working_copy"]["scope"]["node_ids"] == ["t"]
    edit = editor.edit() | {"confirm_keys": [
        {"type": "mapping", "id": "m"},
        {"type": "node", "id": "b"},
        {"type": "edge", "id": "e1"},
        {"type": "edge", "id": "e2"},
        {"type": "purpose_permission", "id": "e1", "purpose": "transit"},
    ]}
    status, reviewed = editor.save(edit)
    assert status == 200 and reviewed["revision"] == 6
    assert reviewed["working_copy"]["scope"]["node_ids"] == ["t"]
    edit = editor.edit()
    edit["working_copy"]["scope"].update(
        node_ids=["b", "t"], mapping_ids=["m"], edge_ids=["e1", "e2"],
        purpose_keys=[{"edge_id": "e1", "purpose": "transit"}],
    )
    status, preview = editor.validate(edit)
    assert status == 200 and permit_edges(preview, "transit") == ["e1"]
    assert editor.save(edit)[0] == 200
    edit = editor.edit()
    edit["working_copy"]["scope"]["context"] = "other-context"
    status, result = editor.validate(edit)
    assert status == 200 and "CONTEXT_MISMATCH" in codes(result["checklist"])
    assert permit_edges(result, "transit") == []


@pytest.mark.parametrize("route_status", ["allowed", "conditional", "blocked", "unknown"])
def test_U06_permission_projection_four_route_states(editor, route_status):
    path = editor.root / "demo" / "draft.json"
    model = json.loads(path.read_bytes())
    if route_status != "allowed":
        model["edges"][0]["route_status"] = route_status
        model["scope"]["purpose_keys"] = []
    path.write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
    status, result = editor.validate(editor.edit())
    assert status == 200 and result["permission"]["state"] == "valid"
    assert permit_edges(result, "transit") == (["e1"] if route_status == "allowed" else [])
    if route_status != "allowed":
        dec = next(row for row in next(p for p in result["permits"] if p["view"] == "transit")["decisions"]
                   if row["key"]["id"] == "e1")
        assert dec["result"] == ("blocked" if route_status == "blocked" else "review_required")
    candidate = editor.edit()
    clear_scope(candidate["working_copy"]["scope"])
    status, result = editor.validate(candidate)
    assert status == 200 and result["permission"]["state"] == "candidate"
    assert not result["permission"]["node_ids"]
    unreviewed = editor.edit()
    unreviewed["working_copy"]["nodes"][1]["review_status"] = "draft"
    status, result = editor.validate(unreviewed)
    assert status == 200 and not permit_edges(result, "transit")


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
    assert permit_edges(editor.validate(pending)[1], "transit") == ["e1"]
    assert editor.open()["needs_reconcile"]

    verify = ModelStore._verify_device

    def drifted_at_commit(store, snapshot, baseline=None, work=None):
        editor.load_device("demo", lambda rows: rows[0].update(RBindex="second"))
        verify(store, snapshot, baseline, work)

    monkeypatch.setattr(ModelStore, "_verify_device", drifted_at_commit)
    status, failed = editor.save(pending | {"confirm_keys": [{"type": "mapping", "id": "m"}]})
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
    assert permit_edges(editor.validate(editor.edit())[1], "transit") == ["e1"]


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
    status, rejected = editor.save(edit | {"confirm_keys": [{"type": "mapping", "id": "m"}]})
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
    assert any(duplicate.items() <= entry.items() for entry in editor.open()["issues"])
    status, preview = editor.validate(editor.edit())
    assert status == 200 and "private.txt" not in json.dumps(preview)
    assert any(duplicate.items() <= entry.items() for entry in preview["checklist"]["issues"])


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


def test_P01_plc_names_artifact_endpoint(tmp_path):
    root = tmp_path / "models"
    config = tmp_path / "devices.json"
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html></html>", encoding="utf-8")
    good = tmp_path / "plc-names.json"
    good.write_text(json.dumps({"source": {"file": "plc.xlsx", "sheet": "对照表",
                                           "cross_check_sheet": "durr",
                                           "extracted_at": "2026-12-14", "row_count": 2},
                                "names": {"L3FCC2": "面漆2 + 面漆烘房2", "L3F30": "黑顶"}},
                               ensure_ascii=False), encoding="utf-8")
    with running_editor(root, config, static, plc_names=good) as client:
        status, body = client.http("GET", "/api/plc-names")
        assert status == 200
        assert body["names"] == {"L3FCC2": "面漆2 + 面漆烘房2", "L3F30": "黑顶"}
        assert body["source"]["sheet"] == "对照表"
    null_cross = tmp_path / "null-cross.json"
    null_cross.write_text(json.dumps({"source": {"file": "plc.xlsx", "sheet": "对照表",
                                                "cross_check_sheet": None,
                                                "extracted_at": "2026-12-14", "row_count": 2},
                                     "names": {"L3FCC2": "面漆2 + 面漆烘房2", "L3F30": "黑顶"}},
                                    ensure_ascii=False), encoding="utf-8")
    with running_editor(root, config, static, plc_names=null_cross) as client:
        status, body = client.http("GET", "/api/plc-names")
        assert status == 200 and body["source"]["cross_check_sheet"] is None
    mismatch = tmp_path / "mismatch.json"
    mismatch.write_text(json.dumps({"source": {"file": "plc.xlsx", "sheet": "对照表",
                                              "extracted_at": "2026-12-14", "row_count": 9},
                                   "names": {"L3FCC2": "面漆2 + 面漆烘房2", "L3F30": "黑顶"}},
                                  ensure_ascii=False), encoding="utf-8")
    with running_editor(root, config, static, plc_names=mismatch) as client:
        assert client.http("GET", "/api/plc-names")[0] == 503
    broken = tmp_path / "broken.json"
    broken.write_text('{"names": [], "source": {}}', encoding="utf-8")
    with running_editor(root, config, static, plc_names=broken) as client:
        assert client.http("GET", "/api/plc-names")[0] == 503
    with running_editor(root, config, static) as client:
        status, body = client.http("GET", "/api/plc-names")
        assert status == 404 and body["issues"][0]["code"] == "NOT_FOUND"
