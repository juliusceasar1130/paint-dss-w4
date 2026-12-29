"""P1 Batch 1 (Model Format 2.0, Isolated Upgrade & Static Protection) acceptance tests B1-01..B1-12."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPConnection
from importlib.resources import files
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import socket
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlencode

from PIL import Image
import pytest
import uvicorn

from psis.topology import (
    DraftV2,
    ModelStore,
    PlainObjectKey,
    PurposePermissionKey,
    Release,
    ReleaseV2,
    TopologyError,
    VersionedObjectKey,
    build_graph,
    canonical_json_str,
    canonical_sha256,
    compute_release_v2_content_sha256,
    convert_v2_release_to_v1,
    document_schema,
    encode_document,
    load_device_index,
    parse_document,
    parse_object_keys,
    validate_model,
)
from psis.topology import storage, upgrade
from psis.topology_editor.app import create_app

from topology_v2_helpers import (
    AS_OF,
    CTX,
    EFF,
    OWNER,
    V2Builder,
    assert_all_four_permits_empty,
    dir_digest_map,
    ev,
    make_device_config,
    rev_fields,
    write_v2_model,
)


FIXTURES = Path(__file__).parent / "fixtures" / "topology"


def codes(items) -> set[str]:
    return {it.code for it in items}


def _png_bytes(color: str = "blue") -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 6), color).save(buf, format="PNG")
    return buf.getvalue()


@contextmanager
def local_editor(root: Path, config: Path):
    static = root.parent / "_static"
    (static / "assets").mkdir(parents=True, exist_ok=True)
    (static / "index.html").write_text("<html></html>", encoding="utf-8")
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
            origin = f"http://127.0.0.1:{port}"

            def req(method: str, path: str, body=None, *, params=None):
                headers = {"Origin": origin, "X-PSIS-Editor": "1"}
                if isinstance(body, dict):
                    headers["Content-Type"] = "application/json"
                    body = json.dumps(body, ensure_ascii=False).encode("utf-8")
                if params:
                    path += "?" + urlencode(params)
                conn = HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    conn.request(method, path, body, headers=headers)
                    resp = conn.getresponse()
                    raw = resp.read()
                    if resp.getheader("Content-Disposition") is not None:
                        return resp.status, raw
                    if resp.getheader("Content-Type", "").startswith("application/json"):
                        return resp.status, json.loads(raw)
                    return resp.status, raw
                finally:
                    conn.close()

            yield req
        finally:
            server.should_exit = True
            thread.join(timeout=5)


# ---------------------------------------------------------------------------
# Canonical JSON golden fixture (Spec §5)
# ---------------------------------------------------------------------------

def test_canonical_json_golden_fixture():
    payload = {
        "中": 1e-5,
        "b": -0.0,
        "a": 1.0,
        "neg": -7,
        "tiny": 1e-7,
        "huge": 1e21,
        "pi": 3.141592653589793,
        "zero": 0,
        "arr": [True, False, None, "A\nB"],
        "🚀": 250.0,
    }
    encoded = canonical_json_str(payload)
    assert encoded == (
        '{"a":1,"arr":[true,false,null,"A\\nB"],"b":0,"huge":1e+21,'
        '"neg":-7,"pi":3.141592653589793,"tiny":1e-7,"zero":0,"中":0.00001,"🚀":250}'
    )
    assert canonical_sha256({"x": 10}) == canonical_sha256({"x": 10.0})
    assert canonical_sha256({"x": 0}) == canonical_sha256({"x": -0.0})
    with pytest.raises(ValueError):
        canonical_json_str({"bad": float("nan")})
    with pytest.raises(ValueError):
        canonical_json_str({"bad": float("inf")})
    with pytest.raises(UnicodeEncodeError):
        canonical_json_str({"bad": "\ud800"})


# ---------------------------------------------------------------------------
# B1-01: Legacy 1.0 contract, version dispatch & read-only enforcement
# ---------------------------------------------------------------------------

def test_B1_01_legacy_v1_contract_version_dispatch_and_readonly(tmp_path):
    root = tmp_path / "models"
    cfg = tmp_path / "demo_device.json"
    cfg.write_bytes((FIXTURES / "demo_device.json").read_bytes())

    demo_dir = root / "demo"
    demo_dir.mkdir(parents=True)
    demo_draft_bytes = (FIXTURES / "demo_draft.json").read_bytes()
    demo_rel_bytes = (FIXTURES / "demo_release.json").read_bytes()
    (demo_dir / "draft.json").write_bytes(demo_draft_bytes)
    (demo_dir / "previous.json").write_bytes(demo_draft_bytes)
    (demo_dir / "revision.counter").write_bytes(b"4\n")
    (demo_dir / "releases").mkdir()
    (demo_dir / "releases" / "4.json").write_bytes(demo_rel_bytes)

    topcoat_cfg = tmp_path / "topcoat_device.json"
    topcoat_cfg.write_bytes((FIXTURES / "topcoat_device.json").read_bytes())
    top_dir = root / "topcoat-demo"
    top_dir.mkdir(parents=True)
    (top_dir / "draft.json").write_bytes((FIXTURES / "topcoat_draft.json").read_bytes())
    (top_dir / "revision.counter").write_bytes(b"4\n")

    store = ModelStore(root, cfg)
    before_digests = dir_digest_map(demo_dir)

    # 1. Read-only open & 4-state graph projection of 1.0 demo + topcoat
    opened = store.open_draft("demo")
    assert opened.read_only is True
    assert opened.revision == 4
    assert build_graph(opened.working_copy, "permitted").adjacent("b", "out").node_ids == ("t",)

    top_store = ModelStore(root, topcoat_cfg)
    top_opened = top_store.open_draft("topcoat-demo")
    assert top_opened.read_only is True
    top_perm = build_graph(top_opened.working_copy, "permitted")
    assert [e.edge_id for e in top_perm.adjacent("buffer3", "out").edges] == ["direct3"]
    assert not top_perm.adjacent("spray3", "in").node_ids

    # 2. Record release replay BEFORE removing device config, then remove device config and replay again
    rel_before, raw_before = store.read_release("demo", 4)
    assert isinstance(rel_before, Release)
    assert raw_before == demo_rel_bytes
    g_before = build_graph(rel_before, "permitted")

    cfg.unlink()
    rel_after, raw_after = store.read_release("demo", 4)
    assert rel_after == rel_before
    assert raw_after == raw_before
    assert rel_after.mappings[0].resolved_keys == rel_before.mappings[0].resolved_keys
    assert rel_after.checklist == rel_before.checklist
    assert list(build_graph(rel_after, "permitted").graph.edges(keys=True)) == list(
        g_before.graph.edges(keys=True)
    )

    # Restore cfg for write-entry checks
    cfg.write_bytes((FIXTURES / "demo_device.json").read_bytes())
    demo_digest = load_device_index(cfg).sha256
    demo_data = json.loads(demo_draft_bytes)

    # 3. Version & format diagnostics BEFORE read-only on save_draft!
    # 3a. Valid 1.0 -> MODEL_READ_ONLY (save, confirm, recovery, publish)
    with pytest.raises(TopologyError) as e_save:
        store.save_draft("demo", demo_data, expected_revision=4, expected_device_sha256=demo_digest)
    assert codes(e_save.value.issues) == {"MODEL_READ_ONLY"}

    with pytest.raises(TopologyError) as e_conf:
        store.save_draft(
            "demo", demo_data, expected_revision=4, expected_device_sha256=demo_digest,
            confirm={"node": ["b"]},
        )
    assert codes(e_conf.value.issues) == {"MODEL_READ_ONLY"}

    with pytest.raises(TopologyError) as e_pub:
        store.publish("demo", 4, expected_device_sha256=demo_digest)
    assert codes(e_pub.value.issues) == {"MODEL_READ_ONLY"}

    with pytest.raises(TopologyError) as e_rec:
        store.apply_recovery("demo", lambda _p: None)
    assert codes(e_rec.value.issues) == {"MODEL_READ_ONLY"}

    rec_prev_v1 = store.preview_recovery("demo")
    assert rec_prev_v1.read_only is True
    assert "MODEL_READ_ONLY" in codes(rec_prev_v1.issues)

    # 3b. Injected 2.0 field, missing schema_version, numeric 1.0, null -> FORMAT_INVALID
    injected = deepcopy(demo_data)
    injected["process_sections"] = []
    missing_ver = deepcopy(demo_data)
    missing_ver.pop("schema_version")
    num_ver = deepcopy(demo_data)
    num_ver["schema_version"] = 1.0
    null_ver = deepcopy(demo_data)
    null_ver["schema_version"] = None
    unknown_ver = deepcopy(demo_data)
    unknown_ver["schema_version"] = "9.9"

    for bad_doc, expected_code in (
        (injected, "FORMAT_INVALID"),
        (missing_ver, "FORMAT_INVALID"),
        (num_ver, "FORMAT_INVALID"),
        (null_ver, "FORMAT_INVALID"),
        (unknown_ver, "VERSION_UNSUPPORTED"),
    ):
        with pytest.raises(TopologyError) as exc:
            store.save_draft("demo", bad_doc, expected_revision=4, expected_device_sha256=demo_digest)
        assert expected_code in codes(exc.value.issues)

    # HTTP write entries on valid 1.0 -> 409 MODEL_READ_ONLY, download -> exact bytes!
    with local_editor(root, cfg) as req:
        st, dl_bytes = req("GET", "/api/model/release", params={"model_id": "demo", "revision": 4, "download": "true"})
        assert st == 200 and dl_bytes == demo_rel_bytes

        st, body = req("PUT", "/api/model", {
            "model_id": "demo",
            "working_copy": demo_data,
            "expected_revision": 4,
            "expected_device_sha256": demo_digest,
        })
        assert st == 409 and "MODEL_READ_ONLY" in {i["code"] for i in body["issues"]}

        st, body = req("PUT", "/api/model", {
            "model_id": "demo",
            "working_copy": injected,
            "expected_revision": 4,
            "expected_device_sha256": demo_digest,
        })
        assert st == 422 and "FORMAT_INVALID" in {i["code"] for i in body["issues"]}

        st, body = req("POST", "/api/model/export", {
            "model_id": "demo",
            "expected_revision": 4,
            "expected_device_sha256": demo_digest,
        })
        assert st == 409 and "MODEL_READ_ONLY" in {i["code"] for i in body["issues"]}

        st, body = req("POST", "/api/model/recovery", {
            "model_id": "demo",
            "restore_token": "x" * 194,
        })
        assert st == 409 and "MODEL_READ_ONLY" in {i["code"] for i in body["issues"]}

    # Source 1.0 directory remained 100% untouched (zero new lock/counter/release files)
    assert dir_digest_map(demo_dir) == before_digests

    # 4. Tamper valid 1.0 release structure (resolved_keys, issues, issue order, excluded) -> RELEASE_INCONSISTENT
    base_rel = json.loads(demo_rel_bytes)
    t_keys = deepcopy(base_rel)
    t_keys["mappings"][0]["resolved_keys"].pop()
    t_issues = deepcopy(base_rel)
    t_issues["checklist"]["issues"].clear()
    t_order = deepcopy(base_rel)
    t_order["checklist"]["issues"].append({
        "severity": "warning",
        "code": "BACKGROUND_MISSING",
        "object_type": "layout",
        "object_id": None,
        "path": "/layout/background/path",
        "message": "m",
        "suggestion": "s",
        "related_ids": [],
        "keys": [],
        "source_paths": [],
    })
    t_order["checklist"]["issues"].reverse()  # warning before review -> invalid sort order!
    t_excl = deepcopy(base_rel)
    t_excl["checklist"]["excluded"].append({"object_type": "edge", "object_id": "e1", "reason": "outside_scope"})
    t_unass = deepcopy(base_rel)
    t_unass["checklist"]["unassigned_keys"].append({"plc": "SYN", "tag": "EXTRA"})

    for tampered in (t_keys, t_issues, t_order, t_excl, t_unass):
        checked = validate_model(tampered, operation="replay")
        assert not checked.can_publish
        assert "RELEASE_INCONSISTENT" in codes(checked.issues)


# ---------------------------------------------------------------------------
# B1-02: Explicit isolated 1.0 -> 2.0 upgrade (draft & release, diffs, backgrounds)
# ---------------------------------------------------------------------------

def test_B1_02_isolated_upgrade_draft_and_release_differences(tmp_path):
    root = tmp_path / "models"
    top_cfg = tmp_path / "topcoat_device.json"
    top_cfg.write_bytes((FIXTURES / "topcoat_device.json").read_bytes())
    dev_sha_before = sha256(top_cfg.read_bytes()).hexdigest()

    # Source 1: 1.0 topcoat draft with per-model background, parallel edges, reverse edge, 4 route states, stopped spray3
    top_dir = root / "topcoat-src"
    top_dir.mkdir(parents=True)
    top_doc = json.loads((FIXTURES / "topcoat_draft.json").read_bytes())
    top_doc["model_id"] = "topcoat-src"
    top_doc["layout"]["background"] = {"path": "shop/plan.png", "x": 0, "y": 0, "visible": True, "scale": 1}
    (top_dir / "draft.json").write_text(json.dumps(top_doc, ensure_ascii=False, indent=2), encoding="utf-8")
    (top_dir / "revision.counter").write_bytes(b"4\n")
    bg_bytes = _png_bytes("green")
    (top_dir / "backgrounds" / "shop").mkdir(parents=True)
    (top_dir / "backgrounds" / "shop" / "plan.png").write_bytes(bg_bytes)

    # Source 2: 1.0 demo release with shared background root (and missing background variant)
    demo_cfg = tmp_path / "demo_device.json"
    demo_cfg.write_bytes((FIXTURES / "demo_device.json").read_bytes())
    shared_bg_root = tmp_path / "shared_bgs"
    shared_bg_root.mkdir()
    # Source 2b: 1.0 draft actually referencing shared background_root image!
    shared_png_bytes = _png_bytes("red")
    (shared_bg_root / "shared.png").write_bytes(shared_png_bytes)
    shared_src_dir = root / "shared-bg-src"
    shared_src_dir.mkdir(parents=True)
    shared_doc = deepcopy(top_doc)
    shared_doc["model_id"] = "shared-bg-src"
    shared_doc["layout"]["background"] = {"path": "shared.png", "x": 0, "y": 0, "visible": True, "scale": 1}
    (shared_src_dir / "draft.json").write_text(json.dumps(shared_doc, ensure_ascii=False), encoding="utf-8")
    (shared_src_dir / "revision.counter").write_bytes(b"4\n")

    demo_dir = root / "demo-src"
    (demo_dir / "releases").mkdir(parents=True)
    demo_rel_bytes = (FIXTURES / "demo_release.json").read_bytes()
    demo_rel_data = json.loads(demo_rel_bytes)
    demo_rel_data["model_id"] = "demo-src"
    (demo_dir / "releases" / "4.json").write_text(json.dumps(demo_rel_data, ensure_ascii=False), encoding="utf-8")

    # Source 3: 1.0 draft with missing background (verify BACKGROUND_MISSING hint)
    miss_bg_dir = root / "miss-bg-src"
    miss_bg_dir.mkdir(parents=True)
    miss_doc = deepcopy(top_doc)
    miss_doc["model_id"] = "miss-bg-src"
    miss_doc["layout"]["background"] = {"path": "absent.png", "x": 0, "y": 0, "visible": True, "scale": 1}
    (miss_bg_dir / "draft.json").write_text(json.dumps(miss_doc, ensure_ascii=False), encoding="utf-8")
    (miss_bg_dir / "revision.counter").write_bytes(b"4\n")

    top_before = dir_digest_map(top_dir)
    demo_before = dir_digest_map(demo_dir)
    shared_bg_before = dir_digest_map(shared_bg_root)

    store = ModelStore(root, top_cfg)
    preview_draft = store.preview_upgrade(
        source_model_id="topcoat-src",
        source_kind="draft",
        source_revision=4,
        target_model_id="topcoat-v2",
    )
    assert preview_draft.can_apply
    assert preview_draft.binding.background_sha256 == sha256(bg_bytes).hexdigest()
    assert dir_digest_map(top_dir) == top_before  # preview created ZERO files in 1.0 dir

    res_draft = store.apply_upgrade(preview_draft.binding, preview_draft.preview_sha256)
    assert res_draft.target_model_id == "topcoat-v2"
    assert res_draft.initial_revision == 1
    assert res_draft.current_revision == 1

    # Reopen upgraded 2.0 draft & reconcile everything
    reopened = store.open_draft("topcoat-v2")
    v2 = reopened.working_copy
    assert isinstance(v2, DraftV2)
    assert v2.schema_version == "2.0" and v2.revision == 1
    assert v2.scope.purpose == "candidate"
    assert v2.baseline.pre_start_ids == []
    assert set(v2.baseline.spray_ids) == {"spray1", "spray2", "spray3"}
    assert {c.node_id for c in v2.capabilities if c.operation == "spray"} == set(v2.baseline.spray_ids)
    assert v2.baseline.stopped_spray_ids == ["spray3"]
    assert set(v2.baseline.conditional_edge_ids) == set(top_doc["baseline"]["conditional_edge_ids"])
    # Old allowed downgraded to unknown; old blocked preserved & in baseline_boundary
    edge_map = {e.edge_id: e for e in v2.edges}
    assert edge_map["direct3"].route_status == "unknown"
    assert edge_map["spray3in"].route_status == "blocked"
    assert edge_map["buffer3hub"].route_status == "conditional"
    assert edge_map["return"].to_id == "buffer3"
    # Parallel edges preserved without channel_identity & flagged review_required
    assert edge_map["buffer3hub"].channel_identity is None
    assert edge_map["conditional-parallel"].channel_identity is None
    assert any(
        d.category == "review_required" and d.reason == "parallel_edge_missing_channel_identity"
        for d in v2.migration.differences
    )
    # Historical pre_start_ids preserved in migration differences
    assert any(
        d.source_path == "/baseline/pre_start_ids" and d.before is not None and "prep1" in d.before
        for d in v2.migration.differences
    )
    # Blocked edge & stopped_spray recorded in baseline_boundary
    b_kinds = {(e.limit.kind, e.subject.id) for e in v2.baseline_boundary.entries}
    assert ("stopped_spray", "spray3") in b_kinds
    assert ("route", "spray3in") in b_kinds
    # Scope and all 4 permit views empty
    val = validate_model(v2)
    assert_all_four_permits_empty(val)
    # Independent per-model background copy (not samefile/hardlink to source!)
    target_bg = root / "topcoat-v2" / "backgrounds" / "shop" / "plan.png"
    assert target_bg.read_bytes() == bg_bytes
    assert not target_bg.samefile(top_dir / "backgrounds" / "shop" / "plan.png")

    # Upgrade 1.0 release with shared background_root (and works even if live device config absent!)
    rel_store = ModelStore(root, tmp_path / "absent_device.json", background_root=shared_bg_root)
    preview_rel = rel_store.preview_upgrade(
        source_model_id="demo-src",
        source_kind="release",
        source_revision=4,
        target_model_id="demo-v2",
    )
    assert preview_rel.can_apply
    assert preview_rel.binding.observed_device_sha256 is None
    res_rel = rel_store.apply_upgrade(preview_rel.binding, preview_rel.preview_sha256)
    assert res_rel.initial_revision == 1
    demo_v2 = ModelStore(root, demo_cfg).open_draft("demo-v2").working_copy
    assert isinstance(demo_v2, DraftV2)
    assert demo_v2.migration.source_kind == "release"
    assert demo_v2.migration.source_revision == 4

    # Upgrade 1.0 draft referencing shared background_root -> retains controlled relative ref, no copy, sha matches!
    shared_store = ModelStore(root, top_cfg, background_root=shared_bg_root)
    shared_prev = shared_store.preview_upgrade(
        source_model_id="shared-bg-src",
        source_kind="draft",
        source_revision=4,
        target_model_id="shared-bg-v2",
    )
    assert shared_prev.can_apply
    assert shared_prev.binding.background_sha256 == sha256(shared_png_bytes).hexdigest()
    shared_applied = shared_store.apply_upgrade(shared_prev.binding, shared_prev.preview_sha256)
    assert shared_applied.initial_revision == 1
    shared_v2 = shared_store.open_draft("shared-bg-v2").working_copy
    assert shared_v2.layout.background.path == "shared.png"
    assert not (root / "shared-bg-v2" / "backgrounds" / "shared.png").exists()

    # Missing background hint
    miss_prev = store.preview_upgrade(
        source_model_id="miss-bg-src",
        source_kind="draft",
        source_revision=4,
        target_model_id="miss-bg-v2",
    )
    assert miss_prev.binding.background_sha256 is None
    assert "BACKGROUND_MISSING" in codes(miss_prev.issues)
    assert any(d.reason == "BACKGROUND_MISSING" for d in miss_prev.differences)

    # Negative preflight 1: incomparable 1.0 draft -> BASELINE_MISSING, NO new files in 1.0 dir!
    inc_dir = root / "incomp-src"
    inc_dir.mkdir(parents=True)
    inc_doc = deepcopy(top_doc)
    inc_doc["model_id"] = "incomp-src"
    inc_doc["device_index"][0]["rb_index"] = "tampered-rb"
    (inc_dir / "draft.json").write_text(json.dumps(inc_doc, ensure_ascii=False), encoding="utf-8")
    (inc_dir / "revision.counter").write_bytes(b"4\n")
    inc_before = dir_digest_map(inc_dir)
    with pytest.raises(TopologyError) as exc_inc:
        store.preview_upgrade(
            source_model_id="incomp-src", source_kind="draft", source_revision=4, target_model_id="incomp-v2"
        )
    assert "BASELINE_MISSING" in codes(exc_inc.value.issues)
    assert dir_digest_map(inc_dir) == inc_before  # ZERO locks, counters or diagnostics written!
    assert not (root / "incomp-v2").exists()

    # Negative preflight 2: tampered unreplayable 1.0 release -> RELEASE_INCONSISTENT, source untouched!
    bad_rel_dir = root / "bad-rel-src"
    (bad_rel_dir / "releases").mkdir(parents=True)
    bad_rel = deepcopy(demo_rel_data)
    bad_rel["model_id"] = "bad-rel-src"
    bad_rel["mappings"][0]["resolved_keys"].pop()
    (bad_rel_dir / "releases" / "4.json").write_text(json.dumps(bad_rel, ensure_ascii=False), encoding="utf-8")
    bad_rel_before = dir_digest_map(bad_rel_dir)
    with pytest.raises(TopologyError) as exc_bad_rel:
        ModelStore(root, demo_cfg).preview_upgrade(
            source_model_id="bad-rel-src", source_kind="release", source_revision=4, target_model_id="bad-rel-v2"
        )
    assert "RELEASE_INCONSISTENT" in codes(exc_bad_rel.value.issues)
    assert dir_digest_map(bad_rel_dir) == bad_rel_before
    assert not (root / "bad-rel-v2").exists()

    # All original source directories, device configs, and shared backgrounds are byte-identical!
    assert dir_digest_map(top_dir) == top_before
    assert dir_digest_map(demo_dir) == demo_before
    assert dir_digest_map(shared_bg_root) == shared_bg_before
    assert sha256(top_cfg.read_bytes()).hexdigest() == dev_sha_before


# ---------------------------------------------------------------------------
# B1-03: Upgrade concurrency, staging faults, idempotent retry & failure modes
# ---------------------------------------------------------------------------

def test_B1_03_upgrade_concurrency_retry_and_failures(tmp_path, monkeypatch):
    root = tmp_path / "models"
    cfg = tmp_path / "demo_device.json"
    cfg.write_bytes((FIXTURES / "demo_device.json").read_bytes())
    cfg_sha = sha256(cfg.read_bytes()).hexdigest()

    src_dir = root / "src1"
    src_dir.mkdir(parents=True)
    src_doc = json.loads((FIXTURES / "demo_draft.json").read_bytes())
    src_doc["model_id"] = "src1"
    src_doc["layout"]["background"] = {"path": "bg.png", "x": 0, "y": 0, "visible": True, "scale": 1}
    (src_dir / "draft.json").write_text(json.dumps(src_doc, ensure_ascii=False), encoding="utf-8")
    (src_dir / "revision.counter").write_bytes(b"4\n")
    (src_dir / "backgrounds").mkdir()
    (src_dir / "backgrounds" / "bg.png").write_bytes(_png_bytes("yellow"))
    src_before = dir_digest_map(src_dir)

    store = ModelStore(root, cfg)

    # 1. Concurrent different upgrades + ordinary create_draft competing for same target_model_id
    p1 = store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="race-target")
    p2 = store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="race-target")

    def run_upgrade(prev):
        try:
            r = ModelStore(root, cfg).apply_upgrade(prev.binding, prev.preview_sha256)
            return ("upgrade_ok", r.initial_revision)
        except TopologyError as exc:
            return ("err", exc.issues[0].code)

    def run_create():
        try:
            r = ModelStore(root, cfg).create_draft(
                "race-target", "普通新建", context=CTX, as_of=AS_OF, expected_device_sha256=cfg_sha
            )
            return ("create_ok", r.revision)
        except TopologyError as exc:
            return ("err", exc.issues[0].code)

    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(run_upgrade, p1), pool.submit(run_upgrade, p2), pool.submit(run_create)]
        outcomes = [f.result() for f in futs]

    winners = [o for o in outcomes if o[0].endswith("_ok")]
    losers = [o for o in outcomes if o[0] == "err"]
    assert len(winners) == 1
    assert len(losers) == 2
    assert all(code in {"TARGET_EXISTS", "REVISION_CONFLICT"} for _, code in losers)

    # 2. Staging failure before atomic commit -> IO_FAILED, zero target dir, retry with SAME preview succeeds!
    p_retry = store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="retry-target")
    real_write = upgrade._write_verified_file
    calls = {"n": 0}

    def fail_on_receipt(path: Path, data: bytes):
        calls["n"] += 1
        if path.name == upgrade.UPGRADE_RECEIPT_FILE:
            raise OSError("simulated staging disk fault")
        return real_write(path, data)

    with monkeypatch.context() as mp:
        mp.setattr(upgrade, "_write_verified_file", fail_on_receipt)
        with pytest.raises(TopologyError) as exc_io:
            store.apply_upgrade(p_retry.binding, p_retry.preview_sha256)
        assert "IO_FAILED" in codes(exc_io.value.issues)
    assert not (root / "retry-target").exists()
    assert not list(root.glob(".upgrade-stage-*"))

    # Retry with exact same preview after process restart (fresh ModelStore!)
    fresh_store = ModelStore(root, cfg)
    applied = fresh_store.apply_upgrade(p_retry.binding, p_retry.preview_sha256)
    assert applied.target_model_id == "retry-target"
    assert applied.initial_revision == 1
    assert applied.current_revision == 1

    # Simulate lost receipt after commit: resend exact same request -> idempotent return!
    resent = ModelStore(root, cfg).apply_upgrade(p_retry.binding, p_retry.preview_sha256)
    assert resent == applied

    # Different request on occupied target -> TARGET_EXISTS
    p_diff = fresh_store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="retry-target")
    assert not p_diff.can_apply
    with pytest.raises(TopologyError) as exc_exists:
        fresh_store.apply_upgrade(p_diff.binding, p_diff.preview_sha256)
    assert "TARGET_EXISTS" in codes(exc_exists.value.issues)

    # 3. Advance target to revision 3, REMOVE source completely, then resend exact same request!
    for rev in (1, 2):
        st = fresh_store.open_draft("retry-target")
        d = st.working_copy
        d.name = f"saved-rev-{rev + 1}"
        saved = fresh_store.save_draft("retry-target", d, expected_revision=rev, expected_device_sha256=cfg_sha)
        assert saved.revision == rev + 1

    # Remove source directory completely!
    shutil.rmtree(src_dir)
    assert not src_dir.exists()

    resent_after_rm = ModelStore(root, cfg).apply_upgrade(p_retry.binding, p_retry.preview_sha256)
    assert resent_after_rm.target_model_id == "retry-target"
    assert resent_after_rm.initial_revision == 1
    assert resent_after_rm.initial_draft_sha256 == applied.initial_draft_sha256
    assert resent_after_rm.current_revision == 3
    assert resent_after_rm.issues == []

    # 4. Now corrupt target draft.json -> resend exact same request returns current_revision=None + TARGET_DRAFT_INVALID!
    (root / "retry-target" / "draft.json").write_bytes(b"{corrupt")
    resent_damaged = ModelStore(root, cfg).apply_upgrade(p_retry.binding, p_retry.preview_sha256)
    assert resent_damaged.target_model_id == "retry-target"
    assert resent_damaged.initial_revision == 1
    assert resent_damaged.initial_draft_sha256 == applied.initial_draft_sha256
    assert resent_damaged.current_revision is None
    assert "TARGET_DRAFT_INVALID" in codes(resent_damaged.issues)

    # 4b. Corrupt upgrade-receipt.json -> TARGET_EXISTS; I/O failure reading receipt -> IO_FAILED!
    receipt_path = root / "retry-target" / upgrade.UPGRADE_RECEIPT_FILE
    orig_receipt_bytes = receipt_path.read_bytes()
    receipt_path.write_bytes(b"{broken-receipt")
    with pytest.raises(TopologyError) as exc_bad_rcpt:
        ModelStore(root, cfg).apply_upgrade(p_retry.binding, p_retry.preview_sha256)
    assert "TARGET_EXISTS" in codes(exc_bad_rcpt.value.issues)
    receipt_path.write_bytes(orig_receipt_bytes)

    real_read_bytes = Path.read_bytes

    def fail_receipt_io(self_path: Path):
        if self_path.name == upgrade.UPGRADE_RECEIPT_FILE:
            raise OSError("simulated receipt read failure")
        return real_read_bytes(self_path)

    with monkeypatch.context() as mp:
        mp.setattr(Path, "read_bytes", fail_receipt_io)
        with pytest.raises(TopologyError) as exc_rcpt_io:
            ModelStore(root, cfg).apply_upgrade(p_retry.binding, p_retry.preview_sha256)
        assert "IO_FAILED" in codes(exc_rcpt_io.value.issues)

    # 5. Recreate source to test source/background/device mutations, same ID, escaping/aliased paths
    src_dir.mkdir(parents=True)
    (src_dir / "draft.json").write_text(json.dumps(src_doc, ensure_ascii=False), encoding="utf-8")
    (src_dir / "revision.counter").write_bytes(b"4\n")
    (src_dir / "backgrounds").mkdir()
    (src_dir / "backgrounds" / "bg.png").write_bytes(_png_bytes("yellow"))

    # Same ID -> FORMAT_INVALID
    with pytest.raises(TopologyError) as exc_same:
        store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="src1")
    assert "FORMAT_INVALID" in codes(exc_same.value.issues)

    # Preview -> mutate source bytes -> REVISION_CONFLICT
    p_src_mut = store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="mut-src-v2")
    (src_dir / "draft.json").write_bytes((src_dir / "draft.json").read_bytes() + b" ")
    with pytest.raises(TopologyError) as exc_rev:
        store.apply_upgrade(p_src_mut.binding, p_src_mut.preview_sha256)
    assert "REVISION_CONFLICT" in codes(exc_rev.value.issues)

    # Preview -> mutate background bytes -> REVISION_CONFLICT
    p_bg_mut = store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="mut-bg-v2")
    (src_dir / "backgrounds" / "bg.png").write_bytes(_png_bytes("purple"))
    with pytest.raises(TopologyError) as exc_bg:
        store.apply_upgrade(p_bg_mut.binding, p_bg_mut.preview_sha256)
    assert "REVISION_CONFLICT" in codes(exc_bg.value.issues)

    # Preview -> mutate device bytes -> CONFIG_CHANGED
    p_dev_mut = store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="mut-dev-v2")
    cfg.write_bytes(cfg.read_bytes() + b" ")
    with pytest.raises(TopologyError) as exc_dev:
        store.apply_upgrade(p_dev_mut.binding, p_dev_mut.preview_sha256)
    assert "CONFIG_CHANGED" in codes(exc_dev.value.issues)

    # Tampered preview_sha256 -> FORMAT_INVALID
    with pytest.raises(TopologyError) as exc_sha:
        store.apply_upgrade(p_dev_mut.binding, "0" * 64)
    assert "FORMAT_INVALID" in codes(exc_sha.value.issues)

    # Aliased device path overlapping target upgrade-receipt.json -> PATH_INVALID
    aliased_dev = root / "alias-target" / upgrade.UPGRADE_RECEIPT_FILE
    aliased_dev.parent.mkdir(parents=True, exist_ok=True)
    aliased_dev.write_bytes(cfg.read_bytes())
    aliased_store = ModelStore(root, aliased_dev)
    with pytest.raises(TopologyError) as exc_alias:
        aliased_store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="alias-target")
    assert "PATH_INVALID" in codes(exc_alias.value.issues)

    # Escaping background path in 1.0 source -> PATH_INVALID
    esc_dir = root / "esc-src"
    esc_dir.mkdir(parents=True)
    esc_doc = deepcopy(src_doc)
    esc_doc["model_id"] = "esc-src"
    esc_doc["layout"]["background"]["path"] = "../draft.json"
    (esc_dir / "draft.json").write_text(json.dumps(esc_doc, ensure_ascii=False), encoding="utf-8")
    (esc_dir / "revision.counter").write_bytes(b"4\n")
    with pytest.raises(TopologyError) as exc_esc:
        store.preview_upgrade(source_model_id="esc-src", source_kind="draft", source_revision=4, target_model_id="esc-v2")
    assert "PATH_INVALID" in codes(exc_esc.value.issues)


# ---------------------------------------------------------------------------
# B1-04: Schema, evidence, bidirectional refs, contradictions, delivery & exit rules
# ---------------------------------------------------------------------------

def test_B1_04_schema_evidence_dependencies_delivery_and_exit_rules(tmp_path):
    # 1. Checked-in 2.0 schema equals document_schema("2.0") & minimal 2.0 JSON validates cleanly
    schema_v2 = json.loads(files("psis.topology").joinpath("process_model_v2.schema.json").read_text("utf-8"))
    assert schema_v2 == document_schema("2.0")
    assert schema_v2["discriminator"]["propertyName"] == "document_type"

    minimal = {
        "schema_version": "2.0", "document_type": "draft", "model_id": "minimal",
        "name": "最小候选", "revision": 1, "updated_at": "2026-12-22T00:00:00Z",
        "device_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "device_index": [], "nodes": [], "edges": [], "groups": [], "mappings": [],
        "excluded_keys": [], "process_sections": [], "capabilities": [], "purpose_permissions": [],
        "production_sections": [], "baseline_roles": [], "production_relations": [],
        "pvc_oven_modes": [], "rule_applicability": [], "rules": [], "catalogs": [], "resources": [],
        "scope": {
            "purpose": "candidate", "context": "offline", "as_of": "2026-12-22",
            "node_ids": [], "edge_ids": [], "mapping_ids": [], "purpose_keys": [],
            "capability_ids": [], "production_section_ids": [], "baseline_role_ids": [],
            "production_relation_ids": [], "pvc_oven_node_ids": [], "rule_applicability_ids": [],
            "rule_refs": [], "catalog_refs": [], "resource_refs": [],
        },
        "baseline": {
            "pre_start_ids": [], "spray_ids": [], "stopped_spray_ids": [],
            "conditional_edge_ids": [], "conditional_purposes": [],
        },
        "layout": {"nodes": {}, "groups": {}, "viewport": {"x": 0, "y": 0, "zoom": 1}, "background": None},
        "migration": None,
        "baseline_boundary": {
            "context": "offline", "as_of": "2026-12-22", "source_revision": None,
            "verification": "verified", "entries": [],
        },
    }
    parsed_min = parse_document(minimal)
    assert isinstance(parsed_min, DraftV2)
    assert validate_model(parsed_min).can_publish

    # 2. Unknown nested field & draft injecting freeze/published_at/checklist -> FORMAT_INVALID
    bad_nested = deepcopy(minimal)
    bad_nested["scope"]["unknown_key"] = []
    with pytest.raises(TopologyError) as e1:
        parse_document(bad_nested)
    assert "FORMAT_INVALID" in codes(e1.value.issues)

    for forbidden in ("freeze", "published_at", "checklist"):
        bad_inj = deepcopy(minimal)
        bad_inj[forbidden] = {}
        with pytest.raises(TopologyError) as exc:
            parse_document(bad_inj)
        assert "FORMAT_INVALID" in codes(exc.value.issues)

    # 3. Build rich valid 2.0 model with storage, two exit paths with distinct rules, unselected purpose rule, & delivery roles
    dev_bytes = make_device_config([
        {"tag": "BUF-1", "process_area": "AREA-BUF"},
        {"tag": "DEL-1", "process_area": "AREA-DEL"},
    ])
    b = (
        V2Builder("b104", dev_bytes)
        .add_section("sec-other", "other")
        .add_node("src", kind="transfer", process_section_id="sec-other")
        .add_node("buf", kind="buffer", binding_status="mapped", note="", process_section_id="sec-other")
        .add_node("dst_a", kind="transfer", process_section_id="sec-other")
        .add_node("dst_b", kind="transfer", process_section_id="sec-other")
        .add_node("del_mapped", kind="boundary", binding_status="mapped", note="", process_section_id="sec-other")
        .add_node("del_rfid", kind="boundary", binding_status="not_required", note="正式下线口", process_section_id="sec-other")
        .add_mapping("m_buf", "buf", "AREA-BUF")
        .add_mapping("m_del", "del_mapped", "AREA-DEL")
        .add_capability("cap_buf_stor", "buf", "storage", exit_paths=[
            {"edge_ids": ["e_exit_a"], "purpose": "transit", "rule_applicability_ids": [], "existing_stock_evidence": None},
            {"edge_ids": ["e_exit_b"], "purpose": "transit", "rule_applicability_ids": [], "existing_stock_evidence": None},
        ])
        .add_capability("cap_buf_tr", "buf", "transport")
        .add_capability("cap_dst_a_tr", "dst_a", "transport")
        .add_capability("cap_dst_b_tr", "dst_b", "transport")
        .add_edge("e_in", "src", "buf", route_status="purpose_restricted")
        .add_purpose("e_in", "storage", "allowed", capability_ids=["cap_buf_stor"])
        .add_purpose("e_in", "transit", "unknown", capability_ids=[], confirmed=False)  # unselected exclusive rule!
        .add_edge("e_exit_a", "buf", "dst_a", route_status="purpose_restricted")
        .add_purpose("e_exit_a", "transit", "allowed", capability_ids=["cap_dst_a_tr"])
        .add_edge("e_exit_b", "buf", "dst_b", route_status="purpose_restricted")
        .add_purpose("e_exit_b", "transit", "allowed", capability_ids=["cap_dst_b_tr"])
        .add_role("r_del_mapped", "delivery_point", "del_mapped", mapping_ids=["m_del"])
        .add_role(
            "r_del_rfid",
            "delivery_point",
            "del_rfid",
            mapping_ids=[],
            evidence_list=[ev("K1IS135 正式下线口 RFID delivery_point 事件", source="E3站点目录")],
        )
        .add_set_rule("r-exit-a", 1, "body_type", "allow_list", codes=["SUV-A"])
        .add_set_rule("r-exit-b", 1, "body_type", "deny_list", codes=["SUV-A"])  # different rule on exit B!
        .add_set_rule("r-unselected", 1, "carrier_type", "allow_list", codes=["SKID-9"], confirmed=False)
    )
    b.attach_fit_rules({"type": "capability", "id": "cap_buf_stor"})
    b.attach_fit_rules({"type": "capability", "id": "cap_dst_a_tr"})
    b.attach_fit_rules({"type": "capability", "id": "cap_dst_b_tr"})
    # Attach distinct rules to exit_path 0 and exit_path 1 (same capability target, MUST NOT contradict body or each other!)
    ra_exit_a = b.attach_ra(
        {"type": "capability", "id": "cap_buf_stor"},
        "body_type",
        status="applicable",
        rule_ref={"id": "r-exit-a", "version": 1},
        exit_path_index=0,
    )
    ra_exit_b = b.attach_ra(
        {"type": "capability", "id": "cap_buf_stor"},
        "body_type",
        status="applicable",
        rule_ref={"id": "r-exit-b", "version": 1},
        exit_path_index=1,
    )
    # Attach unconfirmed rule ONLY to unselected transit purpose (must NOT block confirmed storage!)
    b.attach_ra(
        {"type": "purpose_permission", "id": "e_in", "purpose": "transit"},
        "carrier_type",
        status="applicable",
        rule_ref={"id": "r-unselected", "version": 1},
        confirmed=False,
    )
    b.select_all_confirmed()
    valid_draft = b.build()

    val_ok = validate_model(valid_draft)
    assert val_ok.can_publish, val_ok.issues
    assert "e_in" in val_ok.permit_view("storage").edge_ids
    # Both exit-path rules live on cap_buf_stor without contradicting body or each other!
    assert ra_exit_a in valid_draft.scope.rule_applicability_ids
    assert ra_exit_b in valid_draft.scope.rule_applicability_ids
    assert val_ok.permit_view("storage").storage_exits[0].storage_exit_status == "confirmed"

    # 4. Bidirectional mismatch & misattached target -> FORMAT_INVALID locating BOTH sides
    bad_rev = deepcopy(b.doc)
    bad_rev["capabilities"][0]["rule_applicability_ids"].pop()  # missing reverse ref!
    val_rev = validate_model(bad_rev)
    assert not val_rev.can_save
    assert "FORMAT_INVALID" in codes(val_rev.issues)
    assert {"capability", "rule_applicability"} <= {i.object_type for i in val_rev.issues}

    bad_target = deepcopy(b.doc)
    bad_target["rule_applicability"][0]["target"] = {"type": "node", "id": "buf"}
    with pytest.raises(TopologyError) as exc_bt:
        parse_document(bad_target)
    assert "FORMAT_INVALID" in codes(exc_bt.value.issues)

    # 5. Missing exact rule version (v2 when only v1 exists) -> REF_MISSING
    bad_ver = deepcopy(b.doc)
    bad_ver["rule_applicability"][0]["rule_ref"]["version"] = 2
    val_ver = validate_model(bad_ver)
    assert "REF_MISSING" in codes(val_ver.issues)

    # 6. Missing owner/evidence, future effective_from, wrong context, omitted dependency, required condition missing, contradictory details
    bad_ev = deepcopy(b.doc)
    bad_ev["nodes"][0]["owner"] = None
    v_ev = validate_model(bad_ev)
    assert "EVIDENCE_MISSING" in codes(v_ev.issues)
    assert_all_four_permits_empty(v_ev)

    bad_date = deepcopy(b.doc)
    bad_date["nodes"][0]["effective_from"] = "2026-12-25"  # > as_of 2026-12-22
    v_date = validate_model(bad_date)
    assert "CONTEXT_MISMATCH" in codes(v_date.issues)
    assert_all_four_permits_empty(v_date)

    bad_ctx = deepcopy(b.doc)
    bad_ctx["nodes"][0]["context"] = "other-ctx"
    v_ctx = validate_model(bad_ctx)
    assert "CONTEXT_MISMATCH" in codes(v_ctx.issues)
    assert_all_four_permits_empty(v_ctx)

    bad_scope = deepcopy(b.doc)
    bad_scope["scope"]["mapping_ids"].remove("m_buf")
    v_scope = validate_model(bad_scope)
    assert "SCOPE_OPEN" in codes(v_scope.issues)
    assert_all_four_permits_empty(v_scope)

    # Missing required physical fit condition on storage -> REVIEW_REQUIRED
    bad_cond = deepcopy(b.doc)
    removed_ra = bad_cond["capabilities"][0]["rule_applicability_ids"].pop(0)
    bad_cond["rule_applicability"] = [r for r in bad_cond["rule_applicability"] if r["applicability_id"] != removed_ra]
    bad_cond["scope"]["rule_applicability_ids"].remove(removed_ra)
    v_cond = validate_model(bad_cond)
    assert "REVIEW_REQUIRED" in codes(v_cond.issues)
    assert_all_four_permits_empty(v_cond)

    # Contradictory rule details on same (target, step, condition_key) -> BASELINE_CONFLICT
    bad_contra = deepcopy(b.doc)
    bad_contra["rules"].append({
        "rule_id": "r-deny-suv", "version": 1, "source_kind": "local",
        "source": ev("deny"), "kind": "set",
        "definition": {
            "dimension": "body_type", "declaration": "deny_list",
            "codes": ["SUV-A"], "complete": False, "unlisted_denied": False, "coverage": None,
        },
        **rev_fields(confirmed=True, context=CTX),
    })
    bad_contra["rule_applicability"].append({
        "applicability_id": "ra-contra",
        "target": {"type": "capability", "id": "cap_buf_stor"},
        "process_section_id": None, "production_section_id": None, "operation": None, "step_codes": [],
        "condition_key": "body_type", "status": "applicable",
        "rule_ref": {"id": "r-deny-suv", "version": 1},
        **rev_fields(confirmed=True, context=CTX),
    })
    bad_contra["capabilities"][0]["rule_applicability_ids"].append("ra-contra")
    bad_contra["scope"]["rule_applicability_ids"].append("ra-contra")
    bad_contra["scope"]["rule_refs"].append({"id": "r-deny-suv", "version": 1})
    v_contra = validate_model(bad_contra)
    assert "BASELINE_CONFLICT" in codes(v_contra.issues)
    assert_all_four_permits_empty(v_contra)

    # 7. Physical storage on pending / not_required node -> rejected!
    for bad_bind in ("pending", "not_required"):
        b_stor = (
            V2Builder("bad-stor", dev_bytes)
            .add_section("sec", "other")
            .add_node("n_stor", kind="buffer", binding_status=bad_bind, note="无设备绑定", process_section_id="sec", confirmed=(bad_bind == "not_required"))
            .add_capability("cap_s", "n_stor", "storage", confirmed=True)
        )
        b_stor.attach_fit_rules({"type": "capability", "id": "cap_s"})
        b_stor.select_all_confirmed()
        v_stor = validate_model(b_stor.build())
        assert "REVIEW_REQUIRED" in codes(v_stor.issues)
        assert not v_stor.can_publish

    # 8. Delivery point 3rd branch: boundary + not_required with ONLY exemption/GA handover text -> REVIEW_REQUIRED!
    bad_del = deepcopy(b.doc)
    role_rfid = next(r for r in bad_del["baseline_roles"] if r["role_id"] == "r_del_rfid")
    role_rfid["evidence"] = [ev("not_required 仅免绑 总装交接", source="免绑说明")]
    v_del = validate_model(bad_del)
    assert "REVIEW_REQUIRED" in codes(v_del.issues)
    assert_all_four_permits_empty(v_del)

    # 9. Recovery after fixing failed evidence, re-confirming and re-selecting scope via ModelStore!
    b104_root = tmp_path / "b104_models"
    b104_cfg = tmp_path / "b104_dev.json"
    b104_cfg.write_bytes(dev_bytes)
    b104_sha = load_device_index(b104_cfg).sha256
    b104_store = ModelStore(b104_root, b104_cfg)
    write_v2_model(b104_root, b104_cfg, bad_del)
    assert_all_four_permits_empty(validate_model(b104_store.open_draft("b104").working_copy))
    ed_fix = b104_store.open_draft("b104").working_copy
    next(r for r in ed_fix.baseline_roles if r.role_id == "r_del_rfid").evidence = [
        parse_document(b.doc).baseline_roles[1].evidence[0]
    ]
    st_saved_fix = b104_store.save_draft("b104", ed_fix, expected_revision=1, expected_device_sha256=b104_sha)
    st_conf_fix = b104_store.save_draft(
        "b104", None, expected_revision=st_saved_fix.revision, expected_device_sha256=b104_sha,
        confirm_keys=[PlainObjectKey(type="baseline_role", id="r_del_rfid")],
    )
    ed_resel = st_conf_fix.working_copy
    ed_resel.scope.baseline_role_ids.append("r_del_rfid")
    st_resel = b104_store.save_draft("b104", ed_resel, expected_revision=st_conf_fix.revision, expected_device_sha256=b104_sha)
    v_recovered = validate_model(st_resel.working_copy)
    assert v_recovered.can_publish and "e_in" in v_recovered.permit_view("storage").edge_ids


# ---------------------------------------------------------------------------
# B1-05: Stopped Line 3 storage-only, exit paths, inventory & unselected blocked
# ---------------------------------------------------------------------------

def test_B1_05_stopped_spray3_storage_only_and_inventory(tmp_path):
    dev_bytes = make_device_config([
        {"tag": "SP3-1", "process_area": "L3-SPRAY"},
        {"tag": "BUF-X", "process_area": "BUF-X"},
    ])

    def build_l3(exit_paths: list[dict], *, select_prod_blocked: bool = False, transit_mode: str = "unselected"):
        b = (
            V2Builder("l3-stor", dev_bytes)
            .add_section("sec-tc", "topcoat_main")
            .add_section("sec-other", "other")
            .add_node("sort3", kind="transfer", line="3", process_section_id="sec-tc")
            .add_node("spray3", kind="process", line="3", binding_status="mapped", note="", process_section_id="sec-tc")
            .add_node("out3", kind="transfer", line="3", process_section_id="sec-tc")
            .add_node("far", kind="transfer", line="3", process_section_id="sec-tc")
            .add_node("nonstop_src", kind="transfer", process_section_id="sec-other")
            .add_node("nonstop_dst", kind="buffer", binding_status="mapped", note="", process_section_id="sec-other")
            .add_mapping("m_sp3", "spray3", "L3-SPRAY")
            .add_mapping("m_ns", "nonstop_dst", "BUF-X")
            .add_capability("cap_sp3_op", "spray3", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_sp3_stor", "spray3", "storage", exit_paths=exit_paths)
            .add_capability("cap_out3_tr", "out3", "transport")
            .add_capability("cap_far_tr", "far", "transport")
            .add_capability("cap_ns_stor", "nonstop_dst", "storage")
            .add_edge("spray3in", "sort3", "spray3", route_status="purpose_restricted")
            .add_purpose("spray3in", "storage", "allowed", capability_ids=["cap_sp3_stor"])
            .add_purpose("spray3in", "production", "blocked")
            .add_edge("spray3out", "spray3", "out3", route_status="purpose_restricted")
            .add_purpose("spray3out", "transit", "allowed", capability_ids=["cap_out3_tr"])
            .add_edge("spray3rev", "out3", "spray3", route_status="purpose_restricted")
            .add_purpose("spray3rev", "transit", "allowed", capability_ids=["cap_sp3_stor"])
            .add_edge("disconnected_e", "out3", "far", route_status="purpose_restricted")
            .add_purpose("disconnected_e", "transit", "allowed", capability_ids=["cap_far_tr"])
            # Non-stopped restricted edge with confirmed production=blocked sub-item (unselected vs selected)
            .add_edge("e_ns", "nonstop_src", "nonstop_dst", route_status="purpose_restricted")
            .add_purpose("e_ns", "storage", "allowed", capability_ids=["cap_ns_stor"])
            .add_purpose("e_ns", "production", "blocked")
        )
        if transit_mode == "unselected":
            b.add_purpose("spray3in", "transit", "conditional", confirmed=True)
        elif transit_mode == "force_unconfirmed":
            b.add_purpose("spray3in", "transit", "allowed", capability_ids=[], confirmed=False)
        # If transit_mode == "unconfigured", no transit purpose_permission is added at all.

        b.attach_fit_rules({"type": "capability", "id": "cap_sp3_stor"})
        b.attach_fit_rules({"type": "capability", "id": "cap_out3_tr"})
        b.attach_fit_rules({"type": "capability", "id": "cap_far_tr"})
        b.attach_fit_rules({"type": "capability", "id": "cap_ns_stor"})
        b.doc["baseline"]["spray_ids"] = ["spray3"]
        b.doc["baseline"]["stopped_spray_ids"] = ["spray3"]
        b.select_all_confirmed()
        # Keep spray3rev unselected (only used as reversed exit path test)
        b.doc["scope"]["purpose_keys"] = [
            pk for pk in b.doc["scope"]["purpose_keys"]
            if pk["edge_id"] != "spray3rev"
        ]
        if not select_prod_blocked:
            b.doc["scope"]["purpose_keys"] = [
                pk for pk in b.doc["scope"]["purpose_keys"]
                if not (pk["purpose"] == "production" and pk["edge_id"] in ("spray3in", "e_ns"))
            ]
        if transit_mode == "unselected":
            b.doc["scope"]["purpose_keys"] = [
                pk for pk in b.doc["scope"]["purpose_keys"]
                if not (pk["edge_id"] == "spray3in" and pk["purpose"] == "transit")
            ]
        elif transit_mode == "force_unconfirmed":
            b.doc["scope"]["purpose_keys"].append({"edge_id": "spray3in", "purpose": "transit"})
        return b

    # 1. Confirmed exit path -> publishable, storage_exit_status="confirmed", universal excludes spray3in!
    root = tmp_path / "models"
    cfg = tmp_path / "dev.json"
    cfg.write_bytes(dev_bytes)
    dev_sha = load_device_index(cfg).sha256
    store = ModelStore(root, cfg)

    b_conf_exit = build_l3([
        {"edge_ids": ["spray3out"], "purpose": "transit", "rule_applicability_ids": [], "existing_stock_evidence": None}
    ])
    write_v2_model(root, cfg, b_conf_exit.build())
    rel = store.publish("l3-stor", 1, expected_device_sha256=dev_sha)
    replayed = store.load_release("l3-stor", 1)
    assert replayed == rel

    pviews = {pv.view: pv for pv in replayed.freeze.permits}
    assert "spray3in" in pviews["storage"].edge_ids
    assert "spray3in" not in pviews["permitted"].edge_ids
    assert "spray3in" not in pviews["production"].edge_ids
    assert "spray3in" not in pviews["transit"].edge_ids

    prod_dec = next(d for d in pviews["production"].decisions if d.key.id == "spray3in")
    assert prod_dec.result == "blocked"  # stopped spray even though production=blocked was unselected!
    tr_dec = next(d for d in pviews["transit"].decisions if d.key.id == "spray3in")
    assert tr_dec.result == "review_required"

    # Non-stopped edge e_ns: unselected production=blocked -> review_required!
    ns_prod_unselected = next(d for d in pviews["production"].decisions if d.key.id == "e_ns")
    assert ns_prod_unselected.result == "review_required"

    sp3_exit = next(se for se in pviews["storage"].storage_exits if se.owner_key.id == "cap_sp3_stor")
    assert sp3_exit.storage_exit_status == "confirmed"
    assert sp3_exit.witness_edge_ids == ["spray3out"]

    # When e_ns production=blocked IS selected -> blocked!
    v_sel_blk = validate_model(build_l3([], select_prod_blocked=True).build())
    assert v_sel_blk.can_publish
    ns_prod_sel = next(d for d in v_sel_blk.permit_view("production").decisions if d.key.id == "e_ns")
    assert ns_prod_sel.result == "blocked"

    # 2. Unconfigured transit -> still review_required, storage passes
    v_unconf = validate_model(build_l3([], transit_mode="unconfigured").build())
    assert v_unconf.can_publish
    assert next(d for d in v_unconf.permit_view("transit").decisions if d.key.id == "spray3in").result == "review_required"

    # 3. Forcibly selected unconfirmed transit -> REVIEW_REQUIRED, 4 views empty!
    v_force = validate_model(build_l3([], transit_mode="force_unconfirmed").build())
    assert not v_force.can_publish
    assert "REVIEW_REQUIRED" in codes(v_force.issues)
    assert_all_four_permits_empty(v_force)

    # 4. No exit path / reversed exit path / disconnected exit path -> ALL publishable for inventory!
    #    storage_exit_status="review_required", NO SCOPE_OPEN!
    for label, exits, expected_reason in (
        ("none", [], "storage_exit_missing"),
        ("reversed", [{"edge_ids": ["spray3rev"], "purpose": "transit", "rule_applicability_ids": [], "existing_stock_evidence": None}], "exit_path_reversed_or_disconnected"),
        ("disconnected", [{"edge_ids": ["disconnected_e"], "purpose": "transit", "rule_applicability_ids": [], "existing_stock_evidence": None}], "exit_path_reversed_or_disconnected"),
        ("broken_chain", [{"edge_ids": ["spray3out", "spray3out"], "purpose": "transit", "rule_applicability_ids": [], "existing_stock_evidence": None}], None),
    ):
        if label == "broken_chain":
            # Use two distinct non-continuous edges: spray3out (spray3->out3) then spray3in (sort3->spray3)
            exits = [{"edge_ids": ["spray3out", "spray3in"], "purpose": "transit", "rule_applicability_ids": [], "existing_stock_evidence": None}]
            expected_reason = "exit_path_disconnected"
        v_inv = validate_model(build_l3(exits).build())
        assert v_inv.can_publish, f"{label} should publish for inventory: {v_inv.issues}"
        assert "SCOPE_OPEN" not in codes(v_inv.issues)
        se = next(s for s in v_inv.permit_view("storage").storage_exits if s.owner_key.id == "cap_sp3_stor")
        assert se.storage_exit_status == "review_required"
        assert expected_reason in {r.reason for r in se.reasons}

    # 5. Candidate scope empty permits; non-empty candidate scope -> SCOPE_OPEN!
    cand_doc = deepcopy(b_conf_exit.doc)
    cand_doc["scope"]["purpose"] = "candidate"
    v_cand_bad = validate_model(cand_doc)
    assert not v_cand_bad.can_publish
    assert "SCOPE_OPEN" in codes(v_cand_bad.issues)
    assert_all_four_permits_empty(v_cand_bad)

    for field in (
        "node_ids", "edge_ids", "mapping_ids", "purpose_keys", "capability_ids",
        "production_section_ids", "baseline_role_ids", "production_relation_ids",
        "pvc_oven_node_ids", "rule_applicability_ids", "rule_refs", "catalog_refs", "resource_refs",
    ):
        cand_doc["scope"][field] = []
    v_cand_ok = validate_model(cand_doc)
    assert v_cand_ok.can_publish
    assert_all_four_permits_empty(v_cand_ok)


# ---------------------------------------------------------------------------
# B1-06: Whole-edge precedence, independent pending, unconfirmed sub-item & parallel diagnostics
# ---------------------------------------------------------------------------

def test_B1_06_whole_edge_independent_pending_and_parallel_diagnostics(tmp_path):
    dev_bytes = make_device_config([
        {"tag": "SP3-1", "process_area": "L3-SP"},
        {"tag": "OK-1", "process_area": "OK-BUF"},
    ])

    def base_model():
        b = (
            V2Builder("b106", dev_bytes)
            .add_section("sec-tc", "topcoat_main")
            .add_section("sec-other", "other")
            .add_node("sand1", kind="process", line="1", process_section_id="sec-tc")
            .add_node("spray1", kind="process", line="1", process_section_id="sec-tc")
            .add_node("sand3", kind="process", line="3", process_section_id="sec-tc")
            .add_node("spray3", kind="process", line="3", binding_status="mapped", note="", process_section_id="sec-tc")
            .add_node("tr_only", kind="transfer", process_section_id="sec-other")
            .add_node("ok_src", kind="transfer", process_section_id="sec-other")
            .add_node("ok_buf", kind="buffer", binding_status="mapped", note="", process_section_id="sec-other")
            .add_mapping("m_sp3", "spray3", "L3-SP")
            .add_mapping("m_ok", "ok_buf", "OK-BUF")
            .add_capability("cap_sp1", "spray1", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_sp3", "spray3", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_sp3_stor", "spray3", "storage")
            .add_capability("cap_tr_only", "tr_only", "transport")
            .add_capability("cap_ok_stor", "ok_buf", "storage")
            .add_production_section("ps_tc", "sec-tc", "spray", ["main_color"], line_policy="same_line")
            .add_role("r_start1", "production_start", "sand1", production_section_id="ps_tc")
            .add_role("r_start3", "production_start", "sand3", production_section_id="ps_tc")
            .add_edge("e_sp1", "sand1", "spray1", route_status="purpose_restricted")
            .add_purpose("e_sp1", "production", "allowed", capability_ids=["cap_sp1"])
            .add_role("r_entry1", "spray_production_entry", "spray1", production_section_id="ps_tc", edge_id="e_sp1")
            .add_relation("rel_sp1", "ps_tc", "e_sp1", "forward")
            .add_edge("e_sp3", "sand3", "spray3", route_status="purpose_restricted")
            .add_purpose("e_sp3", "storage", "allowed", capability_ids=["cap_sp3_stor"])
            # Unrelated valid edge that MUST become empty on any global static failure!
            .add_edge("unrelated_ok", "ok_src", "ok_buf", route_status="purpose_restricted")
            .add_purpose("unrelated_ok", "storage", "allowed", capability_ids=["cap_ok_stor"])
        )
        b.attach_fit_rules({"type": "capability", "id": "cap_sp1"}, dims=("body_type", "color", "body_type_color"))
        b.attach_fit_rules({"type": "capability", "id": "cap_sp3"}, dims=("body_type", "color", "body_type_color"))
        b.attach_fit_rules({"type": "capability", "id": "cap_sp3_stor"})
        b.attach_fit_rules({"type": "capability", "id": "cap_tr_only"})
        b.attach_fit_rules({"type": "capability", "id": "cap_ok_stor"})
        b.doc["baseline"]["pre_start_ids"] = ["sand1", "sand3"]
        b.doc["baseline"]["spray_ids"] = ["spray1", "spray3"]
        b.doc["baseline"]["stopped_spray_ids"] = ["spray3"]
        b.select_all_confirmed()
        return b

    # Sanity check baseline passes, unrelated_ok IS in storage view, and unproposed e_sp3 production is blocked by stopped_spray
    v0 = validate_model(base_model().build())
    assert v0.can_publish, v0.issues
    assert "unrelated_ok" in v0.permit_view("storage").edge_ids
    sp3_unproposed = next(d for d in v0.permit_view("production").decisions if d.key.id == "e_sp3")
    assert sp3_unproposed.result == "blocked"
    assert "stopped_spray" in {r.reason for r in sp3_unproposed.reasons}

    # 1. Parent edge outside scope / blocked / unknown / conditional retaining historical allowed sub-item
    for mode, expected_res in (("outside", "excluded"), ("blocked", "blocked"), ("unknown", "review_required"), ("conditional", "review_required")):
        b = base_model()
        b.add_edge("e_hist", "tr_only", "ok_buf", route_status="blocked" if mode == "outside" else mode)
        b.add_purpose("e_hist", "storage", "allowed", capability_ids=["cap_ok_stor"])
        b.select_all_confirmed()
        if mode == "outside":
            b.doc["scope"]["edge_ids"].remove("e_hist")
        v = validate_model(b.build())
        assert v.can_publish, f"{mode}: {v.issues}"
        dec = next(d for d in v.permit_view("storage").decisions if d.key.id == "e_hist")
        assert dec.result == expected_res

    # 2. Explicit blocked + conditional_edge_ids -> blocked preserving BOTH reasons!
    b_both = base_model()
    b_both.add_edge("e_blk_cond", "tr_only", "ok_buf", route_status="blocked")
    b_both.doc["baseline"]["conditional_edge_ids"].append("e_blk_cond")
    b_both.select_all_confirmed()
    v_both = validate_model(b_both.build())
    assert v_both.can_publish
    dec_bc = next(d for d in v_both.permit_view("storage").decisions if d.key.id == "e_blk_cond")
    assert dec_bc.result == "blocked"
    assert {"edge_blocked", "conditional_edge"} <= {r.reason for r in dec_bc.reasons}

    # 3. Storage proposed hitting conditional_edge_ids -> BASELINE_CONFLICT, 4 views empty
    b_ce = base_model()
    b_ce.doc["baseline"]["conditional_edge_ids"].append("e_sp3")
    v_ce = validate_model(b_ce.build())
    assert not v_ce.can_publish and "BASELINE_CONFLICT" in codes(v_ce.issues)
    assert_all_four_permits_empty(v_ce)

    # 4. Universal allowed hitting conditional_purposes -> BASELINE_CONFLICT, 4 views empty
    b_cp = base_model()
    b_cp.add_capability("cap_ok_tr", "ok_buf", "transport")
    b_cp.add_capability("cap_ok_op", "ok_buf", "operation", operation="electrocoat", step_codes=["electrocoat"])
    b_cp.add_edge("e_uni", "tr_only", "ok_buf", route_status="allowed", prod_caps=["cap_ok_op"], stor_caps=["cap_ok_stor"], trans_caps=["cap_ok_tr"])
    b_cp.doc["baseline"]["conditional_purposes"].append({"edge_id": "e_uni", "purpose": "transit"})
    b_cp.select_all_confirmed()
    v_cp = validate_model(b_cp.build())
    assert not v_cp.can_publish and "BASELINE_CONFLICT" in codes(v_cp.issues)
    assert_all_four_permits_empty(v_cp)

    # 5. Missing upstream scope AND hitting stopped spray simultaneously -> BOTH SCOPE_OPEN + BASELINE_CONFLICT!
    b_dual = base_model()
    b_dual.add_purpose("e_sp3", "production", "allowed", capability_ids=["cap_sp3"])
    b_dual.add_role("r_entry3", "spray_production_entry", "spray3", production_section_id="ps_tc", edge_id="e_sp3")
    b_dual.add_relation("rel_sp3", "ps_tc", "e_sp3", "forward")
    b_dual.select_all_confirmed()
    b_dual.doc["scope"]["node_ids"].remove("sand1")  # omit upstream dependency!
    v_dual = validate_model(b_dual.build())
    assert not v_dual.can_publish
    assert {"SCOPE_OPEN", "BASELINE_CONFLICT"} <= codes(v_dual.issues)
    assert_all_four_permits_empty(v_dual)

    # 6. Forcibly select unconfirmed universal allowed parent edge into stopped spray -> BOTH REVIEW_REQUIRED + BASELINE_CONFLICT!
    b_unrev_uni = base_model()
    b_unrev_uni.add_edge("e_uni_sp3", "sand3", "spray3", route_status="allowed", confirmed=False)
    b_unrev_uni.select_all_confirmed()
    b_unrev_uni.doc["scope"]["edge_ids"].append("e_uni_sp3")
    v_unrev_uni = validate_model(b_unrev_uni.build())
    assert not v_unrev_uni.can_publish
    assert {"REVIEW_REQUIRED", "BASELINE_CONFLICT"} <= codes(v_unrev_uni.issues)
    assert_all_four_permits_empty(v_unrev_uni)

    # 7. Normal spray booth missing spray_production_entry -> BASELINE_CONFLICT!
    b_no_ent = base_model()
    b_no_ent.doc["baseline_roles"] = [r for r in b_no_ent.doc["baseline_roles"] if r["role_id"] != "r_entry1"]
    b_no_ent.doc["scope"]["baseline_role_ids"].remove("r_entry1")
    v_no_ent = validate_model(b_no_ent.build())
    assert not v_no_ent.can_publish and "BASELINE_CONFLICT" in codes(v_no_ent.issues)
    assert_all_four_permits_empty(v_no_ent)

    # 8. CRITICAL §3.2 RULE: Forcibly select UNCONFIRMED production=allowed sub-item on stopped spray3:
    #    8a. Alone -> ONLY REVIEW_REQUIRED (NO proposed-auth BASELINE_CONFLICT!), stopped-spray witness preserved!
    b_unrev_pp = base_model()
    b_unrev_pp.add_purpose("e_sp3", "production", "allowed", capability_ids=["cap_sp3"], confirmed=False)
    b_unrev_pp.select_all_confirmed()
    b_unrev_pp.doc["scope"]["purpose_keys"].append({"edge_id": "e_sp3", "purpose": "production"})
    v_unrev_pp = validate_model(b_unrev_pp.build())
    assert not v_unrev_pp.can_publish
    assert "REVIEW_REQUIRED" in codes(v_unrev_pp.issues)
    assert "BASELINE_CONFLICT" not in codes(v_unrev_pp.issues)
    sp3_prod_dec = next(d for d in v_unrev_pp.permit_view("production").decisions if d.key.id == "e_sp3")
    assert sp3_prod_dec.result == "blocked"
    assert "stopped_spray" in {r.reason for r in sp3_prod_dec.reasons}
    assert_all_four_permits_empty(v_unrev_pp)
    # Physical graph still readable & publish creates NO release file!
    phys = build_graph(b_unrev_pp.build(), "physical")
    assert "e_sp3" in {eid for _, _, eid in phys.graph.edges(keys=True)}
    root = tmp_path / "models_b106"
    cfg = tmp_path / "dev_b106.json"
    cfg.write_bytes(dev_bytes)
    write_v2_model(root, cfg, b_unrev_pp.build())
    with pytest.raises(TopologyError):
        ModelStore(root, cfg).publish("b106", 1, expected_device_sha256=load_device_index(cfg).sha256)
    assert not (root / "b106" / "releases" / "1.json").exists()

    #    8b. Same unconfirmed production=allowed sub-item PLUS independent cross-line relation -> BOTH REVIEW_REQUIRED + BASELINE_CONFLICT!
    b_unrev_pp.add_edge("e_cross_ind", "sand1", "spray3", route_status="unknown")
    b_unrev_pp.add_relation("rel_cross_ind", "ps_tc", "e_cross_ind", "forward")
    b_unrev_pp.doc["scope"]["edge_ids"].append("e_cross_ind")
    b_unrev_pp.doc["scope"]["production_relation_ids"].append("rel_cross_ind")
    v_both_diag = validate_model(b_unrev_pp.build())
    assert {"REVIEW_REQUIRED", "BASELINE_CONFLICT"} <= codes(v_both_diag.issues)
    assert_all_four_permits_empty(v_both_diag)

    # 9. Transport-only node given universal allowed -> REVIEW_REQUIRED, NO storage permit!
    b_tr_uni = base_model()
    b_tr_uni.add_edge("e_tr_uni", "ok_src", "tr_only", route_status="allowed", trans_caps=["cap_tr_only"])
    b_tr_uni.select_all_confirmed()
    v_tr_uni = validate_model(b_tr_uni.build())
    assert not v_tr_uni.can_publish
    assert "REVIEW_REQUIRED" in codes(v_tr_uni.issues)
    assert_all_four_permits_empty(v_tr_uni)


# ---------------------------------------------------------------------------
# B1-07: Start closure, sequencing cycles, line=null, same-line & stopped tail
# ---------------------------------------------------------------------------

def test_B1_07_start_closure_and_same_line():
    dev_bytes = make_device_config([{"tag": "OK-1", "process_area": "OK-BUF"}])

    def build_shop():
        b = (
            V2Builder("b107", dev_bytes)
            .add_section("sec-tc", "topcoat_main")
            .add_section("sec-other", "other")
            # Line 1: two required starts (sand1a, sand1b) -> sort1 (with loop!) -> mid_null (line=None) -> spray1
            .add_node("sand1a", kind="process", line="1", process_section_id="sec-tc")
            .add_node("sand1b", kind="process", line="1", process_section_id="sec-tc")
            .add_node("sort1", kind="transfer", line="1", process_section_id="sec-tc")
            .add_node("sort1_loop", kind="transfer", line="1", process_section_id="sec-tc")
            .add_node("mid_null", kind="transfer", line=None, process_section_id="sec-tc")
            .add_node("spray1", kind="process", line="1", process_section_id="sec-tc")
            # Line 2: spray2
            .add_node("sand2", kind="process", line="2", process_section_id="sec-tc")
            .add_node("spray2", kind="process", line="2", process_section_id="sec-tc")
            # Line 3: sand3 -> sort3 -> spray3 (stopped!)
            .add_node("sand3", kind="process", line="3", process_section_id="sec-tc")
            .add_node("sort3", kind="transfer", line="3", process_section_id="sec-tc")
            .add_node("spray3", kind="process", line="3", process_section_id="sec-tc")
            # Unrelated valid edge
            .add_node("ok_s", kind="transfer", process_section_id="sec-other")
            .add_node("ok_b", kind="buffer", binding_status="mapped", note="", process_section_id="sec-other")
            .add_mapping("m_ok", "ok_b", "OK-BUF")
            .add_capability("cap_sort1", "sort1", "transport")
            .add_capability("cap_sort1l", "sort1_loop", "transport")
            .add_capability("cap_mid", "mid_null", "transport")
            .add_capability("cap_sp1", "spray1", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_sp2", "spray2", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_sort3", "sort3", "transport")
            .add_capability("cap_sp3", "spray3", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_ok", "ok_b", "storage")
            .add_production_section("ps_tc", "sec-tc", "spray", ["main_color"], line_policy="same_line")
            .add_role("r_st1a", "production_start", "sand1a", production_section_id="ps_tc")
            .add_role("r_st1b", "production_start", "sand1b", production_section_id="ps_tc")
            .add_role("r_st2", "production_start", "sand2", production_section_id="ps_tc")
            .add_role("r_st3", "production_start", "sand3", production_section_id="ps_tc")
            .add_edge("e1a", "sand1a", "sort1", route_status="purpose_restricted")
            .add_purpose("e1a", "production", "allowed", capability_ids=["cap_sort1"])
            .add_edge("e1b", "sand1b", "sort1", route_status="purpose_restricted")
            .add_purpose("e1b", "production", "allowed", capability_ids=["cap_sort1"])
            .add_edge("e1_loop_out", "sort1", "sort1_loop", kind="sequencing", route_status="purpose_restricted")
            .add_purpose("e1_loop_out", "production", "allowed", capability_ids=["cap_sort1l"])
            .add_edge("e1_loop_back", "sort1_loop", "sort1", kind="sequencing", route_status="purpose_restricted")
            .add_purpose("e1_loop_back", "production", "allowed", capability_ids=["cap_sort1"])
            .add_edge("e1_mid", "sort1", "mid_null", route_status="purpose_restricted")
            .add_purpose("e1_mid", "production", "allowed", capability_ids=["cap_mid"])
            .add_edge("e1_sp", "mid_null", "spray1", route_status="purpose_restricted")
            .add_purpose("e1_sp", "production", "allowed", capability_ids=["cap_sp1"])
            .add_role("r_ent1", "spray_production_entry", "spray1", production_section_id="ps_tc", edge_id="e1_sp")
            .add_relation("rel_1a", "ps_tc", "e1a", "forward")
            .add_relation("rel_1b", "ps_tc", "e1b", "forward")
            .add_relation("rel_lo", "ps_tc", "e1_loop_out", "sequencing")
            .add_relation("rel_lb", "ps_tc", "e1_loop_back", "sequencing")
            .add_relation("rel_mid", "ps_tc", "e1_mid", "forward")
            .add_relation("rel_sp1", "ps_tc", "e1_sp", "forward")
            # Line 3 upstream sequencing + stopped tail!
            .add_edge("e3_sort", "sand3", "sort3", route_status="purpose_restricted")
            .add_purpose("e3_sort", "production", "allowed", capability_ids=["cap_sort3"])
            .add_edge("e3_sp", "sort3", "spray3", route_status="purpose_restricted")
            .add_purpose("e3_sp", "production", "blocked")
            .add_relation("rel_3s", "ps_tc", "e3_sort", "sequencing")
            .add_relation("rel_3sp", "ps_tc", "e3_sp", "forward")
            # Historical blocked cross-line edge left in physical graph (NOT selected!)
            .add_edge("e_hist_cross", "sort1", "spray2", kind="cross_line", route_status="blocked")
            .add_relation("rel_hist_cross", "ps_tc", "e_hist_cross", "forward")
            .add_edge("e_ok", "ok_s", "ok_b", route_status="purpose_restricted")
            .add_purpose("e_ok", "storage", "allowed", capability_ids=["cap_ok"])
        )
        for cid in ("cap_sort1", "cap_sort1l", "cap_mid", "cap_sort3", "cap_ok"):
            b.attach_fit_rules({"type": "capability", "id": cid})
        for cid in ("cap_sp1", "cap_sp2", "cap_sp3"):
            b.attach_fit_rules({"type": "capability", "id": cid}, dims=("body_type", "color", "body_type_color"))
        b.doc["baseline"]["pre_start_ids"] = ["sand1a", "sand1b", "sand2", "sand3"]
        b.doc["baseline"]["spray_ids"] = ["spray1", "spray2", "spray3"]
        b.doc["baseline"]["stopped_spray_ids"] = ["spray3"]
        b.select_all_confirmed()
        # Keep historical blocked cross-line edge & its relation unselected!
        b.doc["scope"]["edge_ids"].remove("e_hist_cross")
        b.doc["scope"]["production_relation_ids"].remove("rel_hist_cross")
        b.doc["scope"]["production_relation_ids"].remove("rel_3sp")
        return b

    # 1. Valid path with 2 starts, cycle, line=null, L3 upstream sequencing & historical blocked cross-line -> PASS!
    v_ok = validate_model(build_shop().build())
    assert v_ok.can_publish, v_ok.issues
    prod_edges = set(v_ok.permit_view("production").edge_ids)
    assert {"e1a", "e1b", "e1_loop_out", "e1_loop_back", "e1_mid", "e1_sp", "e3_sort"} <= prod_edges
    assert "e3_sp" not in prod_edges
    assert "e_hist_cross" not in prod_edges
    assert next(d for d in v_ok.permit_view("production").decisions if d.key.id == "e3_sp").result == "blocked"

    # 2. Omit second required start sand1b from scope -> SCOPE_OPEN, 4 views empty!
    b_omit_start = build_shop()
    b_omit_start.doc["scope"]["node_ids"].remove("sand1b")
    b_omit_start.doc["scope"]["edge_ids"].remove("e1b")
    b_omit_start.doc["scope"]["purpose_keys"] = [pk for pk in b_omit_start.doc["scope"]["purpose_keys"] if pk["edge_id"] != "e1b"]
    b_omit_start.doc["scope"]["baseline_role_ids"].remove("r_st1b")
    b_omit_start.doc["scope"]["production_relation_ids"].remove("rel_1b")
    v_os = validate_model(b_omit_start.build())
    assert not v_os.can_publish and "SCOPE_OPEN" in codes(v_os.issues)
    assert_all_four_permits_empty(v_os)

    # 3. Truncate selected path (omit e1_mid) -> SCOPE_OPEN, 4 views empty!
    b_trunc = build_shop()
    b_trunc.doc["scope"]["edge_ids"].remove("e1_mid")
    b_trunc.doc["scope"]["purpose_keys"] = [pk for pk in b_trunc.doc["scope"]["purpose_keys"] if pk["edge_id"] != "e1_mid"]
    b_trunc.doc["scope"]["production_relation_ids"].remove("rel_mid")
    v_tr = validate_model(b_trunc.build())
    assert not v_tr.can_publish and "SCOPE_OPEN" in codes(v_tr.issues)
    assert_all_four_permits_empty(v_tr)

    # 4. Direct cross-line edge -> BASELINE_CONFLICT with [edge_id] witness, 4 views empty!
    b_dir_cross = build_shop()
    b_dir_cross.add_edge("e_cross_dir", "sort1", "spray2", kind="cross_line", route_status="purpose_restricted")
    b_dir_cross.add_purpose("e_cross_dir", "production", "allowed", capability_ids=["cap_sp2"])
    b_dir_cross.add_role("r_ent_c", "spray_production_entry", "spray2", production_section_id="ps_tc", edge_id="e_cross_dir")
    b_dir_cross.add_relation("rel_cross_dir", "ps_tc", "e_cross_dir", "forward")
    b_dir_cross.select_all_confirmed()
    b_dir_cross.doc["scope"]["edge_ids"].remove("e_hist_cross")
    b_dir_cross.doc["scope"]["production_relation_ids"].remove("rel_hist_cross")
    v_dc = validate_model(b_dir_cross.build())
    assert not v_dc.can_publish
    conflicts = [i for i in v_dc.issues if i.code == "BASELINE_CONFLICT"]
    assert any("e_cross_dir" in i.witness_edge_ids for i in conflicts)
    assert_all_four_permits_empty(v_dc)

    # 5. Cross-line through line=None intermediate node -> BASELINE_CONFLICT with ordered witness!
    b_null_cross = build_shop()
    b_null_cross.add_edge("e_mid_sp2", "mid_null", "spray2", kind="cross_line", route_status="purpose_restricted")
    b_null_cross.add_purpose("e_mid_sp2", "production", "allowed", capability_ids=["cap_sp2"])
    b_null_cross.add_role("r_ent_nc", "spray_production_entry", "spray2", production_section_id="ps_tc", edge_id="e_mid_sp2")
    b_null_cross.add_relation("rel_mid_sp2", "ps_tc", "e_mid_sp2", "forward")
    b_null_cross.select_all_confirmed()
    b_null_cross.doc["scope"]["edge_ids"].remove("e_hist_cross")
    b_null_cross.doc["scope"]["production_relation_ids"].remove("rel_hist_cross")
    v_nc = validate_model(b_null_cross.build())
    assert not v_nc.can_publish
    path_conflicts = [i for i in v_nc.issues if i.code == "BASELINE_CONFLICT" and "e_mid_sp2" in i.witness_edge_ids]
    assert path_conflicts
    assert path_conflicts[0].witness_edge_ids[-2:] == ["e1_mid", "e_mid_sp2"]
    assert_all_four_permits_empty(v_nc)

    # 6. Omitted scope AND cross-line simultaneously -> BOTH SCOPE_OPEN + BASELINE_CONFLICT!
    b_null_cross.doc["scope"]["node_ids"].remove("sand1b")
    b_null_cross.doc["scope"]["edge_ids"].remove("e1b")
    b_null_cross.doc["scope"]["purpose_keys"] = [pk for pk in b_null_cross.doc["scope"]["purpose_keys"] if pk["edge_id"] != "e1b"]
    b_null_cross.doc["scope"]["baseline_role_ids"].remove("r_st1b")
    b_null_cross.doc["scope"]["production_relation_ids"].remove("rel_1b")
    v_both = validate_model(b_null_cross.build())
    assert {"SCOPE_OPEN", "BASELINE_CONFLICT"} <= codes(v_both.issues)
    assert_all_four_permits_empty(v_both)


# ---------------------------------------------------------------------------
# B1-08: Segmented same_round, Bypass 41, full-graph coverage & PVC seal
# ---------------------------------------------------------------------------

def test_B1_08_segmented_bypass41_and_full_graph_coverage():
    dev_bytes = make_device_config([{"tag": "OK-1", "process_area": "OK-BUF"}])

    def build_valid_full():
        b = (
            V2Builder("b108", dev_bytes)
            .add_section("sec-tc", "topcoat_main")
            .add_section("sec-bp41", "topcoat_bypass_41")
            .add_section("sec-pvc", "pvc")
            .add_section("sec-other", "other")
            # Main topcoat same_round segment: sand1 -> sp1_base -> flash(line=None) -> sp1_clear
            .add_node("sand1", kind="process", line="1", process_section_id="sec-tc")
            .add_node("sp1_base", kind="process", line="1", process_section_id="sec-tc")
            .add_node("flash", kind="transfer", line=None, process_section_id="sec-tc")
            .add_node("sp1_clear", kind="process", line="1", process_section_id="sec-tc")
            .add_node("sp2_clear", kind="process", line="2", process_section_id="sec-tc")
            # Bypass 41 isolated line "41"
            .add_node("bp41_start", kind="transfer", line="41", process_section_id="sec-bp41")
            .add_node("bp41_spray", kind="process", line="41", process_section_id="sec-bp41")
            # PVC seal sharing spray capability with local policy + confirmed not_applicable topcoat color rule!
            .add_node("pvc_start", kind="transfer", line=None, process_section_id="sec-pvc")
            .add_node("pvc_seal", kind="process", line=None, process_section_id="sec-pvc")
            # Unrelated valid edge
            .add_node("ok_s", kind="transfer", process_section_id="sec-other")
            .add_node("ok_b", kind="buffer", binding_status="mapped", note="", process_section_id="sec-other")
            .add_mapping("m_ok", "ok_b", "OK-BUF")
            .add_capability("cap_sp1b", "sp1_base", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_flash", "flash", "transport")
            .add_capability("cap_sp1c", "sp1_clear", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_sp2c", "sp2_clear", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_bp41", "bp41_spray", "operation", operation="spray", step_codes=["blacktop"])
            .add_capability("cap_pvc", "pvc_seal", "operation", operation="spray", step_codes=["pvc_seal"])
            .add_capability("cap_ok", "ok_b", "storage")
            .add_production_section("ps_tc", "sec-tc", "spray", ["main_color"], line_policy="same_line")
            .add_production_section("ps_bp41", "sec-bp41", "spray", ["blacktop"], line_policy="same_line")
            .add_production_section("ps_pvc", "sec-pvc", "spray", ["pvc_seal"], line_policy="local")
            .add_role("r_st1", "production_start", "sand1", production_section_id="ps_tc")
            .add_role("r_st41", "production_start", "bp41_start", production_section_id="ps_bp41")
            .add_role("r_stpvc", "production_start", "pvc_start", production_section_id="ps_pvc")
            .add_edge("e_1b", "sand1", "sp1_base", route_status="purpose_restricted")
            .add_purpose("e_1b", "production", "allowed", capability_ids=["cap_sp1b"])
            .add_role("r_ent1b", "spray_production_entry", "sp1_base", production_section_id="ps_tc", edge_id="e_1b")
            .add_relation("rel_1b", "ps_tc", "e_1b", "forward")
            .add_edge("e_fl", "sp1_base", "flash", route_status="purpose_restricted")
            .add_purpose("e_fl", "production", "allowed", capability_ids=["cap_flash"])
            .add_relation("rel_fl", "ps_tc", "e_fl", "same_round")
            .add_edge("e_1c", "flash", "sp1_clear", route_status="purpose_restricted")
            .add_purpose("e_1c", "production", "allowed", capability_ids=["cap_sp1c"])
            .add_role("r_ent1c", "spray_production_entry", "sp1_clear", production_section_id="ps_tc", edge_id="e_1c")
            .add_relation("rel_1c", "ps_tc", "e_1c", "same_round")
            .add_edge("e_41", "bp41_start", "bp41_spray", route_status="purpose_restricted")
            .add_purpose("e_41", "production", "allowed", capability_ids=["cap_bp41"])
            .add_role("r_ent41", "spray_production_entry", "bp41_spray", production_section_id="ps_bp41", edge_id="e_41")
            .add_relation("rel_41", "ps_bp41", "e_41", "forward")
            .add_edge("e_pvc", "pvc_start", "pvc_seal", route_status="purpose_restricted")
            .add_purpose("e_pvc", "production", "allowed", capability_ids=["cap_pvc"])
            .add_role("r_entpvc", "spray_production_entry", "pvc_seal", production_section_id="ps_pvc", edge_id="e_pvc")
            .add_relation("rel_pvc", "ps_pvc", "e_pvc", "forward")
            .add_edge("e_ok", "ok_s", "ok_b", route_status="purpose_restricted")
            .add_purpose("e_ok", "storage", "allowed", capability_ids=["cap_ok"])
        )
        for cid in ("cap_sp1b", "cap_sp1c", "cap_sp2c", "cap_bp41"):
            b.attach_fit_rules({"type": "capability", "id": cid}, dims=("body_type", "color", "body_type_color"))
        b.attach_fit_rules({"type": "capability", "id": "cap_flash"})
        b.attach_fit_rules({"type": "capability", "id": "cap_ok"})
        # PVC seal marks topcoat color rule explicitly not_applicable!
        b.attach_ra({"type": "capability", "id": "cap_pvc"}, "color", status="not_applicable", rule_ref=None)
        b.doc["baseline"]["pre_start_ids"] = ["sand1", "bp41_start", "pvc_start"]
        b.doc["baseline"]["spray_ids"] = ["sp1_base", "sp1_clear", "sp2_clear", "bp41_spray", "pvc_seal"]
        b.select_all_confirmed()
        return b

    # 1. Valid segmented topcoat + isolated Bypass 41 + local PVC seal -> PASS!
    v_ok = validate_model(build_valid_full().build())
    assert v_ok.can_publish, v_ok.issues
    assert {"e_1b", "e_fl", "e_1c", "e_41", "e_pvc"} <= set(v_ok.permit_view("production").edge_ids)

    # 2. Delete trusted spray capability + spray_ids simultaneously (caught via baseline_boundary!) -> BASELINE_CONFLICT
    b_del_fac = build_valid_full()
    sp2_cap = next(c for c in b_del_fac.doc["capabilities"] if c["capability_id"] == "cap_sp2c")
    b_del_fac.doc["baseline_boundary"]["entries"].append({
        "subject": {"type": "capability", "id": "cap_sp2c"},
        "identity": {"node_id": "sp2_clear", "device_keys": [], "from_id": None, "to_id": None, "from_device_keys": [], "to_device_keys": [], "channel_identity": None},
        "limit": {"kind": "capability", "context": CTX, "as_of": AS_OF, "value": deepcopy(sp2_cap)},
        "evidence": [ev("sp2")], "successor_keys": [], "replacements": [],
    })
    # Remove cap_sp2c, its rule_applicability, and sp2_clear from baseline.spray_ids
    removed_ras = set(sp2_cap["rule_applicability_ids"])
    b_del_fac.doc["capabilities"] = [c for c in b_del_fac.doc["capabilities"] if c["capability_id"] != "cap_sp2c"]
    b_del_fac.doc["rule_applicability"] = [r for r in b_del_fac.doc["rule_applicability"] if r["applicability_id"] not in removed_ras]
    b_del_fac.doc["baseline"]["spray_ids"].remove("sp2_clear")
    b_del_fac.select_all_confirmed()
    v_df = validate_model(b_del_fac.build())
    assert not v_df.can_publish and "BASELINE_CONFLICT" in codes(v_df.issues)
    assert_all_four_permits_empty(v_df)

    # 3. Omit out-of-scope spray booth from spray_ids -> BASELINE_CONFLICT
    b_omit_sp = build_valid_full()
    b_omit_sp.doc["baseline"]["spray_ids"].remove("sp2_clear")
    v_osp = validate_model(b_omit_sp.build())
    assert "BASELINE_CONFLICT" in codes(v_osp.issues) and not v_osp.can_publish
    assert_all_four_permits_empty(v_osp)

    # 4. Add non-spray node to spray_ids -> BASELINE_CONFLICT
    b_extra_sp = build_valid_full()
    b_extra_sp.doc["baseline"]["spray_ids"].append("ok_s")
    assert "BASELINE_CONFLICT" in codes(validate_model(b_extra_sp.build()).issues)

    # 5. stopped_spray_ids not subset of spray_ids -> BASELINE_CONFLICT
    b_bad_stop = build_valid_full()
    b_bad_stop.doc["baseline"]["stopped_spray_ids"].append("ok_s")
    assert "BASELINE_CONFLICT" in codes(validate_model(b_bad_stop.build()).issues)

    # 6. pre_start_ids overlapping spray_ids -> BASELINE_CONFLICT
    b_ov = build_valid_full()
    b_ov.doc["baseline"]["pre_start_ids"].append("sp1_base")
    assert "BASELINE_CONFLICT" in codes(validate_model(b_ov.build()).issues)

    # 7. Bypass 41 reusing main line "1" / missing line -> BASELINE_CONFLICT
    for bad_line in ("1", None):
        b_bp = build_valid_full()
        next(n for n in b_bp.doc["nodes"] if n["node_id"] == "bp41_spray")["line"] = bad_line
        v_bp = validate_model(b_bp.build())
        assert "BASELINE_CONFLICT" in codes(v_bp.issues) and not v_bp.can_publish
        assert_all_four_permits_empty(v_bp)

    # 7b. Bypass 41 missing local start anchor -> BASELINE_CONFLICT; omitting registered entry role from scope -> SCOPE_OPEN
    b_bp_nostart = build_valid_full()
    b_bp_nostart.doc["baseline"]["pre_start_ids"].remove("bp41_start")
    b_bp_nostart.doc["baseline_roles"] = [r for r in b_bp_nostart.doc["baseline_roles"] if r["role_id"] != "r_st41"]
    b_bp_nostart.select_all_confirmed()
    assert "BASELINE_CONFLICT" in codes(validate_model(b_bp_nostart.build()).issues)

    b_bp_omit = build_valid_full()
    b_bp_omit.doc["scope"]["baseline_role_ids"].remove("r_ent41")
    v_bp_omit = validate_model(b_bp_omit.build())
    assert not v_bp_omit.can_publish and "SCOPE_OPEN" in codes(v_bp_omit.issues)
    assert_all_four_permits_empty(v_bp_omit)

    # 8. Cross-building supply: direct (sand1 -> bp41_spray) AND via intermediate node (flash -> bp41_spray)
    b_xb_dir = build_valid_full()
    b_xb_dir.add_edge("e_xb_dir", "sand1", "bp41_spray", kind="cross_line", route_status="purpose_restricted")
    b_xb_dir.add_relation("rel_xb_dir", "ps_tc", "e_xb_dir", "forward")
    b_xb_dir.select_all_confirmed()
    v_xbd = validate_model(b_xb_dir.build())
    assert "BASELINE_CONFLICT" in codes(v_xbd.issues)
    assert any(i.reason == "cross_building_supply" and i.witness_edge_ids == ["e_xb_dir"] for i in v_xbd.issues)
    assert_all_four_permits_empty(v_xbd)

    b_xb_mid = build_valid_full()
    b_xb_mid.add_edge("e_xb_mid", "flash", "bp41_spray", kind="cross_line", route_status="purpose_restricted")
    b_xb_mid.add_relation("rel_xb_mid", "ps_tc", "e_xb_mid", "same_round")
    b_xb_mid.select_all_confirmed()
    v_xbm = validate_model(b_xb_mid.build())
    assert "BASELINE_CONFLICT" in codes(v_xbm.issues)
    assert any("e_xb_mid" in i.witness_edge_ids for i in v_xbm.issues if i.code == "BASELINE_CONFLICT")
    assert_all_four_permits_empty(v_xbm)

    # 9. No upstream start (pre_start_ids=[]), local same_round from sp1_base -> flash(line=None) -> sp2_clear (line 2)!
    b_nostart = build_valid_full()
    b_nostart.doc["baseline"]["pre_start_ids"] = []
    b_nostart.doc["baseline_roles"] = [r for r in b_nostart.doc["baseline_roles"] if r["kind"] != "production_start"]
    b_nostart.add_edge("e_bad_seg", "flash", "sp2_clear", route_status="purpose_restricted")
    b_nostart.add_relation("rel_bad_seg", "ps_tc", "e_bad_seg", "same_round")
    b_nostart.select_all_confirmed()
    v_ns = validate_model(b_nostart.build())
    seg_conflicts = [i for i in v_ns.issues if i.code == "BASELINE_CONFLICT" and i.witness_edge_ids == ["e_fl", "e_bad_seg"]]
    assert seg_conflicts
    assert PlainObjectKey(type="node", id="sp1_base") in seg_conflicts[0].related_objects
    assert_all_four_permits_empty(v_ns)

    # 10. PVC seal missing local start or entry -> BASELINE_CONFLICT!
    b_pvc_nostart = build_valid_full()
    b_pvc_nostart.doc["baseline"]["pre_start_ids"].remove("pvc_start")
    b_pvc_nostart.doc["baseline_roles"] = [r for r in b_pvc_nostart.doc["baseline_roles"] if r["role_id"] != "r_stpvc"]
    b_pvc_nostart.select_all_confirmed()
    assert "BASELINE_CONFLICT" in codes(validate_model(b_pvc_nostart.build()).issues)

    b_pvc_noent = build_valid_full()
    b_pvc_noent.doc["baseline_roles"] = [r for r in b_pvc_noent.doc["baseline_roles"] if r["role_id"] != "r_entpvc"]
    b_pvc_noent.select_all_confirmed()
    assert "BASELINE_CONFLICT" in codes(validate_model(b_pvc_noent.build()).issues)


# ---------------------------------------------------------------------------
# B1-09: Normal save, multi-hop demotion, resource sharing, batch confirm & payload errors
# ---------------------------------------------------------------------------

def test_B1_09_normal_save_demotion_and_batch_confirm(tmp_path):
    dev_bytes = make_device_config([{"tag": "E3-1", "process_area": "L3-BUF"}])
    cfg = tmp_path / "dev.json"
    cfg.write_bytes(dev_bytes)
    dev_sha = load_device_index(cfg).sha256
    root = tmp_path / "models"

    def make_two_line_model():
        b = (
            V2Builder("b109", dev_bytes)
            .add_section("sec-tc", "topcoat_main")
            .add_section("sec-other", "other")
            # Line 1: sand1 -> sort1 -> sp1 (multi-hop!)
            .add_node("sand1", kind="process", line="1", process_section_id="sec-tc")
            .add_node("sort1", kind="transfer", line="1", process_section_id="sec-tc")
            .add_node("sp1", kind="process", line="1", process_section_id="sec-tc")
            # Line 2: sand2 -> sp2 (independent!)
            .add_node("sand2", kind="process", line="2", process_section_id="sec-tc")
            .add_node("sp2", kind="process", line="2", process_section_id="sec-tc")
            # Shared-resource edge e3 (storage + transit sharing res1)
            .add_node("hub3", kind="transfer", process_section_id="sec-other")
            .add_node("buf3", kind="buffer", binding_status="mapped", note="", process_section_id="sec-other")
            .add_mapping("m_buf3", "buf3", "L3-BUF")
            .add_capability("cap_sort1", "sort1", "transport")
            .add_capability("cap_sp1", "sp1", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_sp2", "sp2", "operation", operation="spray", step_codes=["main_color"])
            .add_capability("cap_b3_stor", "buf3", "storage")
            .add_capability("cap_b3_tr", "buf3", "transport")
            .add_production_section("ps_tc", "sec-tc", "spray", ["main_color"], line_policy="same_line")
            .add_role("r_st1", "production_start", "sand1", production_section_id="ps_tc")
            .add_role("r_st2", "production_start", "sand2", production_section_id="ps_tc")
            .add_edge("e1_sort", "sand1", "sort1", route_status="purpose_restricted")
            .add_purpose("e1_sort", "production", "allowed", capability_ids=["cap_sort1"])
            .add_edge("e1_sp", "sort1", "sp1", route_status="purpose_restricted")
            .add_purpose("e1_sp", "production", "allowed", capability_ids=["cap_sp1"])
            .add_role("r_ent1", "spray_production_entry", "sp1", production_section_id="ps_tc", edge_id="e1_sp")
            .add_relation("rel_1s", "ps_tc", "e1_sort", "sequencing")
            .add_relation("rel_1sp", "ps_tc", "e1_sp", "forward")
            .add_edge("e2_sp", "sand2", "sp2", route_status="purpose_restricted")
            .add_purpose("e2_sp", "production", "allowed", capability_ids=["cap_sp2"])
            .add_role("r_ent2", "spray_production_entry", "sp2", production_section_id="ps_tc", edge_id="e2_sp")
            .add_relation("rel_2sp", "ps_tc", "e2_sp", "forward")
            .add_edge("e3", "hub3", "buf3", route_status="purpose_restricted")
            .add_purpose("e3", "storage", "allowed", capability_ids=["cap_b3_stor"])
            .add_purpose("e3", "transit", "allowed", capability_ids=["cap_b3_tr"])
            .add_resource(
                "res1",
                1,
                "throughput",
                targets=[
                    {"type": "purpose_permission", "id": "e3", "purpose": "storage"},
                    {"type": "purpose_permission", "id": "e3", "purpose": "transit"},
                ],
                metering={"kind": "node", "node_id": "hub3", "edge_ids": []},
            )
        )
        for cid in ("cap_sort1", "cap_b3_stor", "cap_b3_tr"):
            b.attach_fit_rules({"type": "capability", "id": cid})
        for cid in ("cap_sp1", "cap_sp2"):
            b.attach_fit_rules({"type": "capability", "id": cid}, dims=("body_type", "color", "body_type_color"))
        b.doc["baseline"]["pre_start_ids"] = ["sand1", "sand2"]
        b.doc["baseline"]["spray_ids"] = ["sp1", "sp2"]
        b.select_all_confirmed()
        return b

    store = ModelStore(root, cfg)

    # 1a. Withdraw Line 1 sand1 node -> multi-hop demotes e1_sp (non-directly connected!), Line 2 preserved!
    write_v2_model(root, cfg, make_two_line_model().build())
    st1 = store.save_draft(
        "b109",
        None,
        expected_revision=1,
        expected_device_sha256=dev_sha,
        withdraw_keys=[PlainObjectKey(type="node", id="sand1")],
    )
    assert st1.revision == 2
    rr1 = st1.review_result
    assert PurposePermissionKey(type="purpose_permission", id="e1_sp", purpose="production") in rr1.demoted_keys
    assert "e1_sp" not in next(pv for pv in rr1.permit_after if pv.view == "production").edge_ids
    assert "e2_sp" in next(pv for pv in rr1.permit_after if pv.view == "production").edge_ids

    # 1b. Withdraw Line 1 production_start role (baseline.pre_start_ids UNCHANGED!) -> Line 1 demoted, Line 2 preserved!
    write_v2_model(root, cfg, make_two_line_model().build())
    st_role = store.save_draft(
        "b109",
        None,
        expected_revision=1,
        expected_device_sha256=dev_sha,
        withdraw_keys=[PlainObjectKey(type="baseline_role", id="r_st1")],
    )
    assert PurposePermissionKey(type="purpose_permission", id="e1_sp", purpose="production") in st_role.review_result.demoted_keys
    assert "e2_sp" in next(pv for pv in st_role.review_result.permit_after if pv.view == "production").edge_ids

    # 1c. Modify Line 1 upstream production_relation -> Line 1 downstream demoted, Line 2 preserved!
    write_v2_model(root, cfg, make_two_line_model().build())
    ed_rel = store.open_draft("b109").working_copy
    next(r for r in ed_rel.production_relations if r.relation_id == "rel_1s").kind = "forward"
    st_rel = store.save_draft("b109", ed_rel, expected_revision=1, expected_device_sha256=dev_sha)
    assert PurposePermissionKey(type="purpose_permission", id="e1_sp", purpose="production") in st_rel.review_result.demoted_keys
    assert "e2_sp" in next(pv for pv in st_rel.review_result.permit_after if pv.view == "production").edge_ids

    # 2. Same edge e3: edit transit evidence ONLY -> storage preserved! Re-order targets -> ZERO demotions!
    #    Then modify res1.targets / metering -> propagates to storage!
    write_v2_model(root, cfg, make_two_line_model().build())
    ed_tr = store.open_draft("b109").working_copy
    next(p for p in ed_tr.purpose_permissions if p.edge_id == "e3" and p.purpose == "transit").evidence[0].locator = "new-tr-ev"
    st_tr = store.save_draft("b109", ed_tr, expected_revision=1, expected_device_sha256=dev_sha)
    assert PurposePermissionKey(type="purpose_permission", id="e3", purpose="transit") in st_tr.review_result.demoted_keys
    assert PurposePermissionKey(type="purpose_permission", id="e3", purpose="storage") not in st_tr.review_result.demoted_keys
    assert "e3" in next(pv for pv in st_tr.review_result.permit_after if pv.view == "storage").edge_ids

    # Pure index re-ordering of res1.targets -> ZERO demotions!
    write_v2_model(root, cfg, make_two_line_model().build())
    ed_reord = store.open_draft("b109").working_copy
    ed_reord.resources[0].targets.reverse()
    ed_reord.baseline.pre_start_ids.reverse()
    st_reord = store.save_draft("b109", ed_reord, expected_revision=1, expected_device_sha256=dev_sha)
    assert st_reord.review_result.demoted_keys == []
    assert "e3" in next(pv for pv in st_reord.review_result.permit_after if pv.view == "storage").edge_ids

    # Real change to res1.targets (remove transit from res1) -> propagates to storage!
    ed_res = store.open_draft("b109").working_copy
    ed_res.resources[0].version = 2
    ed_res.resources[0].targets = [t for t in ed_res.resources[0].targets if t.purpose != "transit"]
    next(p for p in ed_res.purpose_permissions if p.edge_id == "e3" and p.purpose == "transit").resource_refs.clear()
    storage = next(p for p in ed_res.purpose_permissions if p.edge_id == "e3" and p.purpose == "storage")
    storage.resource_refs = [ref.model_copy(update={"version": 2}) for ref in storage.resource_refs]
    ed_res.scope.resource_refs.clear()
    st_res = store.save_draft("b109", ed_res, expected_revision=2, expected_device_sha256=dev_sha)
    assert PurposePermissionKey(type="purpose_permission", id="e3", purpose="storage") in st_res.review_result.demoted_keys

    # Real change to res1.metering -> propagates to both storage and transit!
    write_v2_model(root, cfg, make_two_line_model().build())
    ed_met = store.open_draft("b109").working_copy
    ed_met.resources[0].version = 2
    ed_met.resources[0].metering.node_id = "buf3"
    for purpose in ed_met.purpose_permissions:
        purpose.resource_refs = [ref.model_copy(update={"version": 2}) for ref in purpose.resource_refs]
    ed_met.scope.resource_refs.clear()
    st_met = store.save_draft("b109", ed_met, expected_revision=1, expected_device_sha256=dev_sha)
    assert PurposePermissionKey(type="purpose_permission", id="e3", purpose="storage") in st_met.review_result.demoted_keys
    assert PurposePermissionKey(type="purpose_permission", id="e3", purpose="transit") in st_met.review_result.demoted_keys

    # 3. Real change to top-level baseline registration sets clears ENTIRE confirmed scope!
    write_v2_model(root, cfg, make_two_line_model().build())
    ed_bl = store.open_draft("b109").working_copy
    ed_bl.baseline.conditional_purposes.append({"edge_id": "e3", "purpose": "transit"})
    st_bl = store.save_draft("b109", ed_bl, expected_revision=1, expected_device_sha256=dev_sha)
    assert st_bl.working_copy.scope.purpose == "candidate"
    assert st_bl.working_copy.scope.node_ids == []

    # 4. Remove object ONLY from scope -> stays confirmed & reported in removed_scope_only_keys!
    write_v2_model(root, cfg, make_two_line_model().build())
    ed_sc = store.open_draft("b109").working_copy
    ed_sc.scope.purpose_keys = [pk for pk in ed_sc.scope.purpose_keys if not (pk.edge_id == "e3" and pk.purpose == "transit")]
    st_sc = store.save_draft("b109", ed_sc, expected_revision=1, expected_device_sha256=dev_sha)
    tr_key = PurposePermissionKey(type="purpose_permission", id="e3", purpose="transit")
    assert tr_key in st_sc.review_result.removed_scope_only_keys
    assert tr_key not in st_sc.review_result.demoted_keys
    assert next(p for p in st_sc.working_copy.purpose_permissions if p.edge_id == "e3" and p.purpose == "transit").review_status == "confirmed"

    # 5. Pure confirmation: same-batch closure, partial success, zero success (no rev bump!), blocked sub-item without entry,
    #    forged review_status ignored, and ordinary edit confirming its own modified target rejected!
    b_conf = make_two_line_model()
    b_conf.add_purpose("e3", "production", "blocked", confirmed=False)
    for col in ("nodes", "edges", "capabilities", "baseline_roles", "production_relations", "purpose_permissions"):
        for item in b_conf.doc[col]:
            if item.get("node_id") == "sp2" or item.get("edge_id") == "e2_sp" or item.get("role_id") == "r_ent2" or item.get("relation_id") == "rel_2sp":
                item["review_status"] = "draft"
    # Add an unconfirmable draft node (missing evidence)
    b_conf.add_node("bad_draft", kind="transfer", process_section_id="sec-other", confirmed=False)
    b_conf.doc["nodes"][-1]["evidence"] = []
    b_conf.doc["scope"]["purpose"] = "candidate"
    for f in ("node_ids", "edge_ids", "mapping_ids", "purpose_keys", "capability_ids", "production_section_ids",
              "baseline_role_ids", "production_relation_ids", "pvc_oven_node_ids", "rule_applicability_ids",
              "rule_refs", "catalog_refs", "resource_refs"):
        b_conf.doc["scope"][f] = []
    write_v2_model(root, cfg, b_conf.build())

    # 5a. Zero-success pure confirm -> revision stays 1, permit_before == permit_after!
    st_zero = store.save_draft(
        "b109",
        None,
        expected_revision=1,
        expected_device_sha256=dev_sha,
        confirm_keys=[PlainObjectKey(type="node", id="bad_draft")],
    )
    assert st_zero.revision == 1
    assert st_zero.review_result.confirmed_keys == []
    assert PlainObjectKey(type="node", id="bad_draft") in st_zero.review_result.rejected_confirm_keys
    assert st_zero.review_result.permit_before == st_zero.review_result.permit_after

    # 5b. Partial success + same-batch dependency closure + blocked sub-item confirmable without entry!
    batch_keys = [
        PlainObjectKey(type="node", id="sp2"),
        PlainObjectKey(type="capability", id="cap_sp2"),
        PlainObjectKey(type="edge", id="e2_sp"),
        PlainObjectKey(type="baseline_role", id="r_ent2"),
        PlainObjectKey(type="production_relation", id="rel_2sp"),
        PurposePermissionKey(type="purpose_permission", id="e2_sp", purpose="production"),
        PurposePermissionKey(type="purpose_permission", id="e3", purpose="production"),  # blocked!
        PlainObjectKey(type="node", id="bad_draft"),  # will fail!
    ]
    st_part = store.save_draft(
        "b109",
        None,
        expected_revision=1,
        expected_device_sha256=dev_sha,
        confirm_keys=batch_keys,
    )
    assert st_part.revision == 2
    assert PlainObjectKey(type="node", id="bad_draft") in st_part.review_result.rejected_confirm_keys
    assert PurposePermissionKey(type="purpose_permission", id="e2_sp", purpose="production") in st_part.review_result.confirmed_keys
    assert PurposePermissionKey(type="purpose_permission", id="e3", purpose="production") in st_part.review_result.confirmed_keys

    # 5c. Forged review_status ignored; ordinary edit confirming its own edited object -> REVIEW_REQUIRED!
    ed_forge = store.open_draft("b109").working_copy
    bad_n = next(n for n in ed_forge.nodes if n.node_id == "bad_draft")
    bad_n.evidence = [ev("added-now")]
    bad_n.review_status = "confirmed"  # forged!
    st_same = store.save_draft(
        "b109",
        ed_forge,
        expected_revision=2,
        expected_device_sha256=dev_sha,
        confirm_keys=[PlainObjectKey(type="node", id="bad_draft")],
    )
    assert st_same.revision == 3
    assert next(n for n in st_same.working_copy.nodes if n.node_id == "bad_draft").review_status == "draft"
    assert PlainObjectKey(type="node", id="bad_draft") in st_same.review_result.rejected_confirm_keys
    assert any(i.code == "REVIEW_REQUIRED" for i in st_same.review_result.issues)

    # 6. Payload contract checks (Python + HTTP):
    #    2.0 passing legacy confirm -> 422 FORMAT_INVALID; mixed confirm+confirm_keys -> 422;
    #    missing purpose on purpose_permission -> 422 FORMAT_INVALID path=/confirm_keys/0/purpose!
    with pytest.raises(TopologyError) as e_leg:
        store.save_draft("b109", None, expected_revision=3, expected_device_sha256=dev_sha, confirm={"node": ["sp1"]})
    assert "FORMAT_INVALID" in codes(e_leg.value.issues)

    with pytest.raises(TopologyError) as e_mix:
        store.save_draft(
            "b109", None, expected_revision=3, expected_device_sha256=dev_sha,
            confirm={"node": ["sp1"]}, confirm_keys=[PlainObjectKey(type="node", id="sp1")],
        )
    assert "FORMAT_INVALID" in codes(e_mix.value.issues)

    with pytest.raises(TopologyError) as e_nopurp:
        parse_object_keys([{"type": "purpose_permission", "id": "e3"}], field_name="confirm_keys")
    assert e_nopurp.value.issues[0].code == "FORMAT_INVALID"
    assert e_nopurp.value.issues[0].path == "/confirm_keys/0/purpose"

    # Overlapping confirm_keys and withdraw_keys -> 422 FORMAT_INVALID!
    with pytest.raises(TopologyError) as e_ov_cw:
        store.save_draft(
            "b109", None, expected_revision=3, expected_device_sha256=dev_sha,
            confirm_keys=[PlainObjectKey(type="node", id="sp1")],
            withdraw_keys=[PlainObjectKey(type="node", id="sp1")],
        )
    assert "FORMAT_INVALID" in codes(e_ov_cw.value.issues)

    with local_editor(root, cfg) as req:
        # HTTP preview (/api/model/validate) returns review_result & original revision without committing!
        st_pv, body_pv = req("POST", "/api/model/validate", {
            "model_id": "b109",
            "expected_revision": 3,
            "expected_device_sha256": dev_sha,
            "confirm_keys": [{"type": "node", "id": "bad_draft"}],
        })
        assert st_pv == 200 and body_pv["revision"] == 3
        assert body_pv["review_result"]["confirmed_keys"] == [{"type": "node", "id": "bad_draft"}]
        assert store.open_draft("b109").revision == 3  # preview did not commit!

        st, body = req("PUT", "/api/model", {
            "model_id": "b109",
            "expected_revision": 3,
            "expected_device_sha256": dev_sha,
            "confirm_keys": [{"type": "purpose_permission", "id": "e3"}],
        })
        assert st == 422
        assert body["issues"][0]["code"] == "FORMAT_INVALID"
        assert body["issues"][0]["path"] == "/confirm_keys/0/purpose"

        # 1.0 passing confirm_keys -> 422 FORMAT_INVALID!
        demo_dir = root / "demo10"
        demo_dir.mkdir(parents=True)
        d10 = json.loads((FIXTURES / "demo_draft.json").read_bytes())
        d10["model_id"] = "demo10"
        (demo_dir / "draft.json").write_text(json.dumps(d10, ensure_ascii=False), encoding="utf-8")
        (demo_dir / "revision.counter").write_bytes(b"4\n")
        st10, body10 = req("PUT", "/api/model", {
            "model_id": "demo10",
            "expected_revision": 4,
            "expected_device_sha256": dev_sha,
            "confirm_keys": [{"type": "node", "id": "b"}],
        })
        assert st10 == 422 and body10["issues"][0]["code"] == "FORMAT_INVALID"


# ---------------------------------------------------------------------------
# B1-10: PVC C/D & D3 baseline_boundary (same context, bypass, A->B, layout edit, recovery)
# ---------------------------------------------------------------------------

def test_B1_10_pvc_cd_and_d3_baseline_boundary(tmp_path):
    dev_bytes = make_device_config([
        {"tag": "OVEN-1", "process_area": "PVC-OVEN"},
        {"tag": "BUF-A", "process_area": "AREA-A"},
    ])
    cfg = tmp_path / "dev.json"
    cfg.write_bytes(dev_bytes)
    dev_sha = load_device_index(cfg).sha256
    root = tmp_path / "models"
    store = ModelStore(root, cfg)

    def build_pvc_model(cfg_mode: str, *, include_exit: bool = True, d_stock_ev: bool = True, allow_entry_purposes: tuple[str, ...] = ()):
        b = (
            V2Builder("pvc-m", dev_bytes)
            .add_section("sec-pvc", "pvc")
            .add_section("sec-other", "other")
            .add_node("in_n", kind="transfer", process_section_id="sec-pvc")
            .add_node("oven", kind="process", binding_status="mapped", note="", process_section_id="sec-pvc")
            .add_node("out_n", kind="transfer", process_section_id="sec-pvc")
            .add_node("other_n", kind="process", process_section_id="sec-other")
            .add_mapping("m_oven", "oven", "PVC-OVEN")
            .add_capability("cap_dry", "oven", "operation", operation="dry", step_codes=["dry"])
            .add_capability("cap_stor", "oven", "storage")
            .add_capability("cap_tr", "oven", "transport")
            .add_capability("cap_out_tr", "out_n", "transport")
            .add_edge("e_in", "in_n", "oven", route_status="purpose_restricted")
            .add_edge("e_out", "oven", "out_n", route_status="purpose_restricted")
            .add_purpose("e_out", "transit", "allowed", capability_ids=["cap_out_tr"])
        )
        for p in allow_entry_purposes:
            cid = {"production": "cap_dry", "storage": "cap_stor", "transit": "cap_tr"}[p]
            b.add_purpose("e_in", p, "allowed", capability_ids=[cid])
        exits = []
        if include_exit:
            exits = [{
                "edge_ids": ["e_out"],
                "purpose": "transit",
                "rule_applicability_ids": [],
                "existing_stock_evidence": ev("D炉在位存量现场移出确认") if d_stock_ev else None,
            }]
        b.add_pvc_oven("oven", cfg_mode, exit_paths=exits)
        b.attach_fit_rules({"type": "capability", "id": "cap_stor"})
        b.attach_fit_rules({"type": "capability", "id": "cap_tr"})
        b.attach_fit_rules({"type": "capability", "id": "cap_out_tr"})
        b.select_all_confirmed()
        return b

    # 1. Valid PVC C (storage + transit allowed + confirmed exit, production blocked) -> publish & replay!
    write_v2_model(root, cfg, build_pvc_model("C", allow_entry_purposes=("storage", "transit")).build())
    rel_c = store.publish("pvc-m", 1, expected_device_sha256=dev_sha)
    assert store.load_release("pvc-m", 1) == rel_c
    pvc_c_views = {pv.view: pv for pv in rel_c.freeze.permits}
    assert "e_in" in pvc_c_views["storage"].edge_ids
    assert "e_in" in pvc_c_views["transit"].edge_ids
    assert "e_in" not in pvc_c_views["production"].edge_ids
    assert pvc_c_views["storage"].storage_exits[0].storage_exit_status == "confirmed"

    # 2. Valid PVC D (no entry, stock exit WITH existing_stock_evidence) -> confirmed exit & replayable!
    b_d_ok = build_pvc_model("D", include_exit=True, d_stock_ev=True, allow_entry_purposes=())
    v_d_ok = validate_model(b_d_ok.build())
    assert v_d_ok.can_publish
    d_se = next(s for s in v_d_ok.permit_view("storage").storage_exits if s.owner_key.type == "pvc_oven_mode")
    assert d_se.storage_exit_status == "confirmed" and d_se.witness_edge_ids == ["e_out"]

    # 3. PVC D missing existing_stock_evidence -> review_required exit with REVIEW_REQUIRED witness!
    b_d_noev = build_pvc_model("D", include_exit=True, d_stock_ev=False, allow_entry_purposes=())
    v_d_noev = validate_model(b_d_noev.build())
    assert v_d_noev.can_publish
    d_se_noev = next(s for s in v_d_noev.permit_view("storage").storage_exits if s.owner_key.type == "pvc_oven_mode")
    assert d_se_noev.storage_exit_status == "review_required"
    assert any(r.code == "REVIEW_REQUIRED" for r in d_se_noev.reasons)

    # 4. Illegal PVC proposals: C + production/universal; D + any purpose -> BASELINE_CONFLICT, 4 views empty!
    v_c_prod = validate_model(build_pvc_model("C", allow_entry_purposes=("production",)).build())
    assert not v_c_prod.can_publish and "BASELINE_CONFLICT" in codes(v_c_prod.issues)
    assert_all_four_permits_empty(v_c_prod)

    b_c_uni = build_pvc_model("C", allow_entry_purposes=())
    next(e for e in b_c_uni.doc["edges"] if e["edge_id"] == "e_in").update({
        "route_status": "allowed",
        "production_capability_ids": ["cap_dry"],
        "storage_capability_ids": ["cap_stor"],
        "transit_capability_ids": ["cap_tr"],
    })
    v_c_uni = validate_model(b_c_uni.build())
    assert not v_c_uni.can_publish and "BASELINE_CONFLICT" in codes(v_c_uni.issues)
    assert_all_four_permits_empty(v_c_uni)

    for bad_p in ("production", "storage", "transit"):
        v_d_bad = validate_model(build_pvc_model("D", allow_entry_purposes=(bad_p,)).build())
        assert not v_d_bad.can_publish and "BASELINE_CONFLICT" in codes(v_d_bad.issues)
        assert_all_four_permits_empty(v_d_bad)

    # 5. PVC normal: missing/unconfirmed -> REVIEW_REQUIRED; confirmed omitted -> SCOPE_OPEN; valid normal -> production permitted!
    b_norm = build_pvc_model("normal", include_exit=False, allow_entry_purposes=("production",))
    v_norm_ok = validate_model(b_norm.build())
    assert v_norm_ok.can_publish and "e_in" in v_norm_ok.permit_view("production").edge_ids

    b_norm_omit = deepcopy(b_norm.doc)
    b_norm_omit["scope"]["pvc_oven_node_ids"] = []
    assert "SCOPE_OPEN" in codes(validate_model(b_norm_omit).issues)

    b_norm_miss = deepcopy(b_norm.doc)
    b_norm_miss["pvc_oven_modes"] = []
    b_norm_miss["scope"]["pvc_oven_node_ids"] = []
    assert "REVIEW_REQUIRED" in codes(validate_model(b_norm_miss).issues)

    b_norm_unconf = deepcopy(b_norm.doc)
    b_norm_unconf["pvc_oven_modes"][0]["review_status"] = "draft"
    assert "REVIEW_REQUIRED" in codes(validate_model(b_norm_unconf).issues)

    # Non-PVC node OR PVC node without dry capability -> FORMAT_INVALID!
    b_bad_t = build_pvc_model("C")
    b_bad_t.add_pvc_oven("other_n", "C")
    assert "FORMAT_INVALID" in codes(validate_model(b_bad_t.build()).issues)

    b_no_dry = build_pvc_model("C")
    b_no_dry.add_pvc_oven("in_n", "C")  # in_n is in sec-pvc but has NO dry capability!
    assert "FORMAT_INVALID" in codes(validate_model(b_no_dry.build()).issues)

    # 6. D3 baseline_boundary: same-context expansion, date-only change, bypasses, independent channel, A->B switch!
    #    Start with a confirmed model in context A containing:
    #    - blocked edge e_blk (src -> buf) with channel_identity ch-orig
    #    - stopped spray booth sp3
    #    - PVC oven C
    #    - unreviewed draft edge e_new_legit (for same-context legitimate evidence completion!)
    b_d3 = (
        V2Builder("d3-m", dev_bytes, context="ctx-A")
        .add_section("sec-pvc", "pvc")
        .add_section("sec-tc", "topcoat_main")
        .add_section("sec-other", "other")
        .add_node("src", kind="transfer", process_section_id="sec-other")
        .add_node("buf", kind="buffer", binding_status="mapped", note="", process_section_id="sec-other")
        .add_node("out", kind="transfer", process_section_id="sec-other")
        .add_node("sp3", kind="process", line="3", process_section_id="sec-tc")
        .add_node("oven", kind="process", binding_status="mapped", note="", process_section_id="sec-pvc")
        .add_mapping("m_buf", "buf", "AREA-A")
        .add_mapping("m_ov", "oven", "PVC-OVEN")
        .add_capability("cap_buf_stor", "buf", "storage", exit_paths=[])
        .add_capability("cap_out_tr", "out", "transport")
        .add_capability("cap_sp3", "sp3", "operation", operation="spray", step_codes=["main_color"])
        .add_capability("cap_ov_dry", "oven", "operation", operation="dry", step_codes=["dry"])
        .add_edge(
            "e_blk", "src", "buf", route_status="blocked",
            channel_identity={"channel_id": "ch-orig", "station_sequence": ["S1", "S2"], "evidence": ev("主通道图纸")},
        )
        .add_edge("e_out", "buf", "out", route_status="purpose_restricted")
        .add_purpose("e_out", "transit", "allowed", capability_ids=["cap_out_tr"])
        .add_edge("e_legit", "src", "out", route_status="purpose_restricted", confirmed=False)
        .add_purpose("e_legit", "transit", "allowed", capability_ids=["cap_out_tr"], confirmed=False)
        .add_pvc_oven("oven", "C")
    )
    b_d3.attach_fit_rules({"type": "capability", "id": "cap_buf_stor"})
    b_d3.attach_fit_rules({"type": "capability", "id": "cap_out_tr"})
    b_d3.doc["baseline"]["spray_ids"] = ["sp3"]
    b_d3.doc["baseline"]["stopped_spray_ids"] = ["sp3"]
    b_d3.select_all_confirmed()

    write_v2_model(root, cfg, b_d3.build())
    # Save once (cosmetic) so server captures confirmed limits into baseline_boundary!
    st_cap = store.save_draft("d3-m", store.open_draft("d3-m").working_copy, expected_revision=1, expected_device_sha256=dev_sha)
    assert st_cap.revision == 2
    captured_draft = st_cap.working_copy
    assert {e.limit.kind for e in captured_draft.baseline_boundary.entries} >= {"route", "stopped_spray", "pvc_oven_mode"}

    # 6a. Same context: remove stopped_spray, change C->normal, or change ONLY date -> BASELINE_CONFLICT!
    bad_stop = captured_draft.model_copy(deep=True)
    bad_stop.baseline.stopped_spray_ids = []
    assert "BASELINE_CONFLICT" in codes(validate_model(bad_stop).issues)

    bad_c_norm = captured_draft.model_copy(deep=True)
    bad_c_norm.pvc_oven_modes[0].configuration = "normal"
    assert "BASELINE_CONFLICT" in codes(validate_model(bad_c_norm).issues)

    bad_date_only = captured_draft.model_copy(deep=True)
    bad_date_only.scope.as_of = "2026-12-30"
    bad_date_only.pvc_oven_modes[0].configuration = "normal"
    assert "BASELINE_CONFLICT" in codes(validate_model(bad_date_only).issues)

    # 6b. Proven bypass (delete e_blk & split via mid node with SAME channel_identity) -> BASELINE_CONFLICT!
    b_bypass = deepcopy(captured_draft.model_dump(mode="python"))
    b_bypass["nodes"].append({
        "node_id": "mid", "name": "mid", "kind": "transfer", "group_id": None, "line": None,
        "binding_status": "not_required", "note": "拆边中间点", "process_section_id": "sec-other",
        **rev_fields(confirmed=True, context="ctx-A"),
    })
    b_bypass["layout"]["nodes"]["mid"] = {"x": 1, "y": 1}
    b_bypass["capabilities"].append({
        "capability_id": "cap_mid_stor", "node_id": "mid", "kind": "storage", "operation": None,
        "step_codes": [], "rule_applicability_ids": [], "resource_refs": [], "exit_paths": [],
        **rev_fields(confirmed=False, context="ctx-A"),
    })
    b_bypass["edges"] = [e for e in b_bypass["edges"] if e["edge_id"] != "e_blk"]
    b_bypass["scope"]["edge_ids"].remove("e_blk")
    b_bypass["edges"].extend([
        {
            "edge_id": "e_split1", "from_id": "src", "to_id": "mid", "kind": "forward",
            "route_status": "purpose_restricted", "note": "", "rule_applicability_ids": [], "resource_refs": [],
            "production_capability_ids": [], "storage_capability_ids": [], "transit_capability_ids": [],
            "channel_identity": {"channel_id": "ch-orig", "station_sequence": ["S1"], "evidence": ev("原通道")},
            **rev_fields(confirmed=True, context="ctx-A"),
        },
        {
            "edge_id": "e_split2", "from_id": "mid", "to_id": "buf", "kind": "forward",
            "route_status": "purpose_restricted", "note": "", "rule_applicability_ids": [], "resource_refs": [],
            "production_capability_ids": [], "storage_capability_ids": [], "transit_capability_ids": [],
            "channel_identity": {"channel_id": "ch-orig", "station_sequence": ["S2"], "evidence": ev("原通道")},
            **rev_fields(confirmed=True, context="ctx-A"),
        },
    ])
    b_bypass["purpose_permissions"].extend([
        {
            "edge_id": "e_split1", "purpose": "storage", "route_status": "allowed",
            "capability_ids": ["cap_buf_stor"], "rule_applicability_ids": [], "resource_refs": [],
            **rev_fields(confirmed=True, context="ctx-A"),
        },
        {
            "edge_id": "e_split2", "purpose": "storage", "route_status": "allowed",
            "capability_ids": ["cap_buf_stor"], "rule_applicability_ids": [], "resource_refs": [],
            **rev_fields(confirmed=True, context="ctx-A"),
        },
    ])
    b_bypass["scope"]["node_ids"].append("mid")
    b_bypass["scope"]["edge_ids"].extend(["e_split1", "e_split2"])
    b_bypass["scope"]["purpose_keys"].extend([
        {"edge_id": "e_split1", "purpose": "storage"},
        {"edge_id": "e_split2", "purpose": "storage"},
    ])
    v_bp = validate_model(b_bypass)
    assert "BASELINE_CONFLICT" in codes(v_bp.issues)
    assert any(i.reason == "boundary_bypass_proven" and i.witness_edge_ids == ["e_split1", "e_split2"] for i in v_bp.issues)

    # 6b2. Rename-ID bypass (delete e_blk & add e_renamed with SAME channel_identity) -> BASELINE_CONFLICT!
    b_ren = deepcopy(captured_draft.model_dump(mode="python"))
    b_ren["edges"] = [e for e in b_ren["edges"] if e["edge_id"] != "e_blk"]
    b_ren["scope"]["edge_ids"].remove("e_blk")
    b_ren["edges"].append({
        "edge_id": "e_renamed", "from_id": "src", "to_id": "buf", "kind": "forward",
        "route_status": "purpose_restricted", "note": "", "rule_applicability_ids": [], "resource_refs": [],
        "production_capability_ids": [], "storage_capability_ids": [], "transit_capability_ids": [],
        "channel_identity": {"channel_id": "ch-orig", "station_sequence": ["S1", "S2"], "evidence": ev("原通道改名")},
        **rev_fields(confirmed=True, context="ctx-A"),
    })
    b_ren["purpose_permissions"].append({
        "edge_id": "e_renamed", "purpose": "storage", "route_status": "allowed",
        "capability_ids": ["cap_buf_stor"], "rule_applicability_ids": [], "resource_refs": [],
        **rev_fields(confirmed=True, context="ctx-A"),
    })
    b_ren["scope"]["edge_ids"].append("e_renamed")
    b_ren["scope"]["purpose_keys"].append({"edge_id": "e_renamed", "purpose": "storage"})
    v_ren = validate_model(b_ren)
    assert any(i.code == "BASELINE_CONFLICT" and i.reason == "boundary_bypass_proven" and i.witness_edge_ids == ["e_renamed"] for i in v_ren.issues)

    # 6c. Ambiguous bypass (renamed/parallel WITHOUT channel_identity) -> REVIEW_REQUIRED!
    b_amb = deepcopy(captured_draft.model_dump(mode="python"))
    b_amb["edges"].append({
        "edge_id": "e_par_amb", "from_id": "src", "to_id": "buf", "kind": "bypass",
        "route_status": "purpose_restricted", "note": "", "rule_applicability_ids": [], "resource_refs": [],
        "production_capability_ids": [], "storage_capability_ids": [], "transit_capability_ids": [],
        "channel_identity": None,
        **rev_fields(confirmed=True, context="ctx-A"),
    })
    b_amb["purpose_permissions"].append({
        "edge_id": "e_par_amb", "purpose": "storage", "route_status": "allowed",
        "capability_ids": ["cap_buf_stor"], "rule_applicability_ids": [], "resource_refs": [],
        **rev_fields(confirmed=True, context="ctx-A"),
    })
    b_amb["scope"]["edge_ids"].append("e_par_amb")
    b_amb["scope"]["purpose_keys"].append({"edge_id": "e_par_amb", "purpose": "storage"})
    v_amb = validate_model(b_amb)
    assert any(i.code == "REVIEW_REQUIRED" and i.reason == "boundary_successor_ambiguous" for i in v_amb.issues)

    # 6d. Independent physical parallel channel (distinct channel_id + distinct station_sequence + evidence) -> ALLOWED!
    b_ind = deepcopy(b_amb)
    next(e for e in b_ind["edges"] if e["edge_id"] == "e_par_amb")["channel_identity"] = {
        "channel_id": "ch-independent-2",
        "station_sequence": ["S9-ALT", "S10-ALT"],
        "evidence": ev("独立第二通道现场图纸", source="独立通道勘察"),
    }
    v_ind = validate_model(b_ind)
    assert v_ind.can_publish, v_ind.issues
    assert "e_par_amb" in v_ind.permit_view("storage").edge_ids

    # 6e. Same-context legitimate evidence completion (confirming previously unreviewed e_legit) -> PASS!
    st_legit = store.save_draft(
        "d3-m",
        None,
        expected_revision=2,
        expected_device_sha256=dev_sha,
        confirm_keys=[
            PlainObjectKey(type="edge", id="e_legit"),
            PurposePermissionKey(type="purpose_permission", id="e_legit", purpose="transit"),
        ],
    )
    assert st_legit.revision == 3
    assert PurposePermissionKey(type="purpose_permission", id="e_legit", purpose="transit") in st_legit.review_result.confirmed_keys

    # 7. Context switch ctx-A -> ctx-B expanding old whole-edge blocked e_blk to storage:
    #    7a. Without confirmed exit path -> BASELINE_CONFLICT & old boundary preserved!
    ed_ctx_b = store.open_draft("d3-m").working_copy
    ed_ctx_b.scope.context = "ctx-B"
    # Update all review objects to ctx-B and change e_blk -> purpose_restricted + storage=allowed (NO exit_path yet!)
    for coll in ("nodes", "edges", "mappings", "capabilities", "purpose_permissions", "pvc_oven_modes", "rule_applicability", "rules"):
        for item in getattr(ed_ctx_b, coll):
            item.context = "ctx-B"
    e_blk_obj = next(e for e in ed_ctx_b.edges if e.edge_id == "e_blk")
    e_blk_obj.route_status = "purpose_restricted"
    ed_ctx_b.purpose_permissions.append(
        parse_document({**ed_ctx_b.model_dump(mode="python"), "purpose_permissions": [{
            "edge_id": "e_blk", "purpose": "storage", "route_status": "allowed",
            "capability_ids": ["cap_buf_stor"], "rule_applicability_ids": [], "resource_refs": [],
            **rev_fields(confirmed=False, context="ctx-B"),
        }]}).purpose_permissions[0]
    )
    st_b_saved = store.save_draft("d3-m", ed_ctx_b, expected_revision=3, expected_device_sha256=dev_sha)
    assert st_b_saved.revision == 4
    assert st_b_saved.working_copy.scope.purpose == "candidate"  # context switch demoted all!

    # Confirm everything in ctx-B
    all_keys_b = []
    for n in st_b_saved.working_copy.nodes:
        all_keys_b.append(PlainObjectKey(type="node", id=n.node_id))
    for m in st_b_saved.working_copy.mappings:
        all_keys_b.append(PlainObjectKey(type="mapping", id=m.mapping_id))
    for c in st_b_saved.working_copy.capabilities:
        all_keys_b.append(PlainObjectKey(type="capability", id=c.capability_id))
    for e in st_b_saved.working_copy.edges:
        all_keys_b.append(PlainObjectKey(type="edge", id=e.edge_id))
    for p in st_b_saved.working_copy.purpose_permissions:
        all_keys_b.append(PurposePermissionKey(type="purpose_permission", id=p.edge_id, purpose=p.purpose))
    for pm in st_b_saved.working_copy.pvc_oven_modes:
        all_keys_b.append(PlainObjectKey(type="pvc_oven_mode", id=pm.node_id))
    for ra in st_b_saved.working_copy.rule_applicability:
        all_keys_b.append(PlainObjectKey(type="rule_applicability", id=ra.applicability_id))
    for r in st_b_saved.working_copy.rules:
        all_keys_b.append(VersionedObjectKey(type="rule", id=r.rule_id, version=r.version))

    st_b_conf = store.save_draft("d3-m", None, expected_revision=4, expected_device_sha256=dev_sha, confirm_keys=all_keys_b)
    assert st_b_conf.revision == 5

    # Select scope including e_blk storage (still NO exit path!) -> publish MUST fail with BASELINE_CONFLICT!
    d_no_exit = st_b_conf.working_copy
    d_no_exit.scope.purpose = "confirmed"
    d_no_exit.scope.node_ids = [n.node_id for n in d_no_exit.nodes]
    d_no_exit.scope.mapping_ids = [m.mapping_id for m in d_no_exit.mappings]
    d_no_exit.scope.capability_ids = [c.capability_id for c in d_no_exit.capabilities]
    d_no_exit.scope.edge_ids = [e.edge_id for e in d_no_exit.edges]
    d_no_exit.scope.purpose_keys = [{"edge_id": p.edge_id, "purpose": p.purpose} for p in d_no_exit.purpose_permissions]
    d_no_exit.scope.pvc_oven_node_ids = [pm.node_id for pm in d_no_exit.pvc_oven_modes]
    d_no_exit.scope.rule_applicability_ids = [ra.applicability_id for ra in d_no_exit.rule_applicability]
    d_no_exit.scope.rule_refs = [{"id": r.rule_id, "version": r.version} for r in d_no_exit.rules]
    st_no_exit = store.save_draft("d3-m", d_no_exit, expected_revision=5, expected_device_sha256=dev_sha)
    assert st_no_exit.revision == 6

    with pytest.raises(TopologyError) as exc_no_exit:
        store.publish("d3-m", 6, expected_device_sha256=dev_sha)
    assert "BASELINE_CONFLICT" in codes(exc_no_exit.value.issues)
    assert any(i.reason == "boundary_storage_exit_required" for i in exc_no_exit.value.issues)
    assert_all_four_permits_empty(validate_model(st_no_exit.working_copy))

    #    7b. Now add confirmed exit path [e_out] to cap_buf_stor, re-confirm cap_buf_stor + e_blk storage, select scope & PUBLISH!
    d_with_exit = store.open_draft("d3-m").working_copy
    cap_bs = next(c for c in d_with_exit.capabilities if c.capability_id == "cap_buf_stor")
    from psis.topology import ExitPath
    cap_bs.exit_paths = [ExitPath(edge_ids=["e_out"], purpose="transit", rule_applicability_ids=[], existing_stock_evidence=None)]
    st_we_saved = store.save_draft("d3-m", d_with_exit, expected_revision=6, expected_device_sha256=dev_sha)
    st_we_conf = store.save_draft(
        "d3-m", None, expected_revision=st_we_saved.revision, expected_device_sha256=dev_sha,
        confirm_keys=[
            PlainObjectKey(type="capability", id="cap_buf_stor"),
            PurposePermissionKey(type="purpose_permission", id="e_blk", purpose="storage"),
        ],
    )
    d_we_sc = st_we_conf.working_copy
    d_we_sc.scope.purpose = "confirmed"
    d_we_sc.scope.node_ids = [n.node_id for n in d_we_sc.nodes]
    d_we_sc.scope.mapping_ids = [m.mapping_id for m in d_we_sc.mappings]
    d_we_sc.scope.capability_ids = [c.capability_id for c in d_we_sc.capabilities]
    d_we_sc.scope.edge_ids = [e.edge_id for e in d_we_sc.edges]
    d_we_sc.scope.purpose_keys = [{"edge_id": p.edge_id, "purpose": p.purpose} for p in d_we_sc.purpose_permissions]
    d_we_sc.scope.pvc_oven_node_ids = [pm.node_id for pm in d_we_sc.pvc_oven_modes]
    d_we_sc.scope.rule_applicability_ids = [ra.applicability_id for ra in d_we_sc.rule_applicability]
    d_we_sc.scope.rule_refs = [{"id": r.rule_id, "version": r.version} for r in d_we_sc.rules]
    st_ready = store.save_draft("d3-m", d_we_sc, expected_revision=st_we_conf.revision, expected_device_sha256=dev_sha)

    rel_b = store.publish("d3-m", st_ready.revision, expected_device_sha256=dev_sha)
    assert isinstance(rel_b, ReleaseV2)
    assert store.load_release("d3-m", rel_b.revision) == rel_b
    # Verify ONLY storage was replaced in baseline_boundary.entries[].replacements!
    blk_entry = next(e for e in rel_b.baseline_boundary.entries if e.subject.id == "e_blk")
    assert len(blk_entry.replacements) == 1
    assert blk_entry.replacements[0].context == "ctx-B"
    assert blk_entry.replacements[0].purpose == "storage"
    assert blk_entry.replacements[0].revision == rel_b.revision
    assert rel_b.baseline_boundary.source_revision == rel_b.revision

    #    7c. Branch 1: Layout edit & reopen after B release -> inherits B's storage voucher automatically,
    #        storage STILL permitted, production/transit STILL restricted!
    d_layout = store.open_draft("d3-m").working_copy
    d_layout.layout.nodes["buf"].x = 555.0
    st_layout = store.save_draft("d3-m", d_layout, expected_revision=st_ready.revision, expected_device_sha256=dev_sha)
    reopened_after_layout = store.open_draft("d3-m").working_copy
    blk_after_layout = next(e for e in reopened_after_layout.baseline_boundary.entries if e.subject.id == "e_blk")
    assert any(r.context == "ctx-B" and r.purpose == "storage" and r.revision == rel_b.revision for r in blk_after_layout.replacements)
    assert reopened_after_layout.baseline_boundary.source_revision == rel_b.revision
    assert reopened_after_layout.baseline_boundary == st_layout.working_copy.baseline_boundary
    v_after_layout = validate_model(reopened_after_layout)
    assert v_after_layout.can_publish
    assert "e_blk" in v_after_layout.permit_view("storage").edge_ids
    assert "e_blk" not in v_after_layout.permit_view("production").edge_ids
    assert "e_blk" not in v_after_layout.permit_view("transit").edge_ids

    #    7d. Branch 2 (INDEPENDENT copy at same B release point):
    #        damage draft.json, highest revision proved by confirmed B release, restore comparable confirmed B backup!
    rec_root = tmp_path / "models_b_rec"
    rec_dir = rec_root / "d3-m"
    rec_dir.mkdir(parents=True)
    rel_b_bytes = (root / "d3-m" / "releases" / f"{rel_b.revision}.json").read_bytes()
    (rec_dir / "releases").mkdir()
    (rec_dir / "releases" / f"{rel_b.revision}.json").write_bytes(rel_b_bytes)
    # Comparable confirmed B backup (the pre-layout-edit draft at rel_b.revision)
    (rec_dir / "previous.json").write_bytes(encode_document(st_ready.working_copy))
    (rec_dir / "draft.json").write_bytes(b"{damaged-at-release-point")
    (rec_dir / "revision.counter").write_bytes(f"{rel_b.revision}\n".encode("ascii"))

    rec_store = ModelStore(rec_root, cfg)
    rec_prev = rec_store.preview_recovery("d3-m")
    assert rec_prev.provable_baseline is True
    restored_b = rec_store.restore_draft("d3-m", rec_prev)
    assert restored_b.working_copy.baseline_boundary.verification == "verified"
    assert restored_b.working_copy.baseline_boundary.source_revision == rel_b.revision
    blk_entry_rec = next(e for e in restored_b.working_copy.baseline_boundary.entries if e.subject.id == "e_blk")
    assert any(r.context == "ctx-B" and r.purpose == "storage" for r in blk_entry_rec.replacements)
    v_rec_b = validate_model(restored_b.working_copy)
    assert v_rec_b.can_publish
    assert "e_blk" in v_rec_b.permit_view("storage").edge_ids
    assert "e_blk" not in v_rec_b.permit_view("production").edge_ids
    assert "e_blk" not in v_rec_b.permit_view("transit").edge_ids


# ---------------------------------------------------------------------------
# B1-11: 2.0 freeze, catalog/rule refresh isolation, replay tampering & v2->v1 conversion
# ---------------------------------------------------------------------------

def test_B1_11_v2_freeze_refresh_replay_and_conversion(tmp_path):
    # Device config with a duplicate source row to verify DUPLICATE_SOURCE_ROW preservation!
    dev_bytes = make_device_config([
        {"tag": "B1", "process_area": "BUF-1", "RBindex": "first"},
        {"tag": "B1", "process_area": "BUF-1", "RBindex": "dup"},
    ])
    cfg = tmp_path / "dev.json"
    cfg.write_bytes(dev_bytes)
    dev_sha = load_device_index(cfg).sha256
    root = tmp_path / "models"
    store = ModelStore(root, cfg)

    b = (
        V2Builder("b111", dev_bytes)
        .add_section("sec", "other")
        .add_node("n1", kind="transfer", process_section_id="sec")
        .add_node("n2", kind="buffer", binding_status="mapped", note="", process_section_id="sec")
        .add_mapping("m2", "n2", "BUF-1")
        .add_capability("cap_op", "n2", "operation", operation="electrocoat", step_codes=["electrocoat"])
        .add_capability("cap_st", "n2", "storage")
        .add_capability("cap_tr", "n2", "transport")
        .add_catalog("cat_bt", 1, "body_type", [
            {"code": "SUV", "label": "老名称SUV", "source_kind": "source", "source_missing": False},
            {"code": "SEDAN", "label": "轿车", "source_kind": "source", "source_missing": False},
        ])
        .add_set_rule(
            "r_deny_bt", 1, "body_type", "deny_list",
            codes=["SEDAN"],
            coverage={"catalog_refs": [{"id": "cat_bt", "version": 1}], "codes": ["SUV", "SEDAN"]},
        )
        .add_set_rule(
            "r_allow_bt", 1, "body_type", "allow_list",
            codes=["SUV"],
        )
        .add_condition_rule("r_cond_shift", 1, "interlock", "shift == 'day'", ["shift"])
        # Edge 1: universal allowed with ONLY all_allowed_confirmed (COMPATIBLE with v1 permitted!)
        .add_edge("e_compat", "n1", "n2", route_status="allowed", prod_caps=["cap_op"], stor_caps=["cap_st"], trans_caps=["cap_tr"],
                  channel_identity={"channel_id": "ch1", "station_sequence": ["S1"], "evidence": ev("ch1")})
        # Edge 2: universal allowed WITH restrictive deny_list + metering resource (EXCLUDED from v1 permitted!)
        .add_edge("e_restrict", "n1", "n2", route_status="allowed", prod_caps=["cap_op"], stor_caps=["cap_st"], trans_caps=["cap_tr"],
                  channel_identity={"channel_id": "ch2", "station_sequence": ["S2"], "evidence": ev("ch2")})
        # Edge 2b: universal allowed WITH restrictive allow_list (EXCLUDED from v1 permitted!)
        .add_edge("e_allow_list", "n1", "n2", route_status="allowed", prod_caps=["cap_op"], stor_caps=["cap_st"], trans_caps=["cap_tr"],
                  channel_identity={"channel_id": "ch2b", "station_sequence": ["S2b"], "evidence": ev("ch2b")})
        # Edge 2c: universal allowed WITH non-set condition rule (EXCLUDED from v1 permitted!)
        .add_edge("e_cond_rule", "n1", "n2", route_status="allowed", prod_caps=["cap_op"], stor_caps=["cap_st"], trans_caps=["cap_tr"],
                  channel_identity={"channel_id": "ch2c", "station_sequence": ["S2c"], "evidence": ev("ch2c")})
        # Edge 3: purpose_restricted with ALL 3 purposes allowed (EXCLUDED from v1 permitted!)
        .add_edge("e_all_pr", "n1", "n2", route_status="purpose_restricted",
                  channel_identity={"channel_id": "ch3", "station_sequence": ["S3"], "evidence": ev("ch3")})
        .add_purpose("e_all_pr", "production", "allowed", capability_ids=["cap_op"])
        .add_purpose("e_all_pr", "storage", "allowed", capability_ids=["cap_st"])
        .add_purpose("e_all_pr", "transit", "allowed", capability_ids=["cap_tr"])
        .add_resource("res_m", 1, "throughput", targets=[{"type": "edge", "id": "e_restrict"}],
                      metering={"kind": "node", "node_id": "n1", "edge_ids": []})
    )
    b.attach_fit_rules({"type": "capability", "id": "cap_st"})
    b.attach_fit_rules({"type": "capability", "id": "cap_tr"})
    b.attach_ra({"type": "edge", "id": "e_restrict"}, "body_type", status="applicable", rule_ref={"id": "r_deny_bt", "version": 1})
    b.attach_ra({"type": "edge", "id": "e_allow_list"}, "body_type", status="applicable", rule_ref={"id": "r_allow_bt", "version": 1})
    b.attach_ra({"type": "edge", "id": "e_cond_rule"}, "interlock", status="applicable", rule_ref={"id": "r_cond_shift", "version": 1})
    b.doc["layout"]["background"] = {"path": "missing-at-publish.png", "x": 0, "y": 0, "visible": True, "scale": 1}
    b.select_all_confirmed()

    write_v2_model(root, cfg, b.build())
    rel = store.publish("b111", 1, expected_device_sha256=dev_sha)
    assert isinstance(rel, ReleaseV2)
    assert {"BACKGROUND_MISSING", "DUPLICATE_SOURCE_ROW"} <= codes(rel.checklist.issues)

    # Verify compatible universal view vs per-purpose views!
    pv = {p.view: p for p in rel.freeze.permits}
    assert pv["permitted"].edge_ids == ["e_compat"]
    expected_all = {"e_compat", "e_restrict", "e_allow_list", "e_cond_rule", "e_all_pr"}
    assert set(pv["production"].edge_ids) == expected_all
    assert set(pv["storage"].edge_ids) == expected_all
    assert set(pv["transit"].edge_ids) == expected_all

    # Draft catalog refreshes:
    # 1. Label-only display version -> ZERO demotions!
    d = store.open_draft("b111").working_copy
    display = d.catalogs[0].model_copy(deep=True)
    display.version = 2
    display.review_status = "draft"
    display.items[0].label = "新展示名SUV"
    d.catalogs.append(display)
    st_lbl = store.save_draft("b111", d, expected_revision=1, expected_device_sha256=dev_sha)
    assert st_lbl.review_result.demoted_keys == []
    assert st_lbl.working_copy.catalogs[0].review_status == "confirmed"
    assert st_lbl.working_copy.catalogs[1].review_status == "draft"
    assert st_lbl.review_result.permit_before == st_lbl.review_result.permit_after
    assert next(r for r in st_lbl.working_copy.rules if r.rule_id == "r_deny_bt").review_status == "confirmed"

    # 2. Add "MPV" and retain the missing source code in v3. The v1 coverage stays exact.
    d2 = store.open_draft("b111").working_copy
    refreshed = d2.catalogs[1].model_copy(deep=True)
    refreshed.version = 3
    refreshed.items[0].source_missing = True
    refreshed.items.append(type(refreshed.items[0])(
        code="MPV", label="商务车", source_kind="source", source_missing=False,
    ))
    d2.catalogs.append(refreshed)
    st_ref = store.save_draft("b111", d2, expected_revision=2, expected_device_sha256=dev_sha)
    rule_v1 = next(r for r in st_ref.working_copy.rules if r.rule_id == "r_deny_bt")
    assert "MPV" not in rule_v1.definition.coverage.codes
    assert "SOURCE_CODE_MISSING" in codes(st_ref.issues)

    # 3. Remove live device config and replay frozen release 1 -> identical, preserving external hints!
    cfg.unlink()
    replayed = store.load_release("b111", 1)
    assert replayed == rel
    assert {"BACKGROUND_MISSING", "DUPLICATE_SOURCE_ROW"} <= codes(replayed.checklist.issues)

    # 4. Tampering tests (including recomputed content_sha256!) -> ALL report RELEASE_INCONSISTENT + empty permits!
    rel_raw = json.loads((root / "b111" / "releases" / "1.json").read_bytes())

    def tamper_cases():
        # a. Alter content_sha256 directly
        c = deepcopy(rel_raw); c["freeze"]["content_sha256"] = "a" * 64; yield "bad_sha", c
        # b. Alter dependency_keys + recompute sha
        c = deepcopy(rel_raw); c["freeze"]["dependency_keys"].pop()
        c["freeze"]["content_sha256"] = compute_release_v2_content_sha256(c); yield "dep_keys_rehash", c
        # c. Alter resolved_keys + recompute sha
        c = deepcopy(rel_raw); c["mappings"][0]["resolved_keys"].pop()
        c["freeze"]["content_sha256"] = compute_release_v2_content_sha256(c); yield "resolved_keys_rehash", c
        # d. Alter decisions + recompute sha
        c = deepcopy(rel_raw); c["freeze"]["permits"][0]["decisions"][0]["result"] = "blocked"
        c["freeze"]["content_sha256"] = compute_release_v2_content_sha256(c); yield "decisions_rehash", c
        # e. Alter storage_exits + recompute sha
        c = deepcopy(rel_raw); c["freeze"]["permits"][2]["storage_exits"][0]["storage_exit_status"] = "confirmed"
        c["freeze"]["content_sha256"] = compute_release_v2_content_sha256(c); yield "storage_exits_rehash", c
        # f. Alter checklist issue order + recompute sha
        c = deepcopy(rel_raw); c["checklist"]["issues"].reverse()
        c["freeze"]["content_sha256"] = compute_release_v2_content_sha256(c); yield "issue_order_rehash", c
        # g. Alter checklist.excluded + recompute sha
        c = deepcopy(rel_raw); c["checklist"]["excluded"].append({"key": {"type": "edge", "id": "e_compat"}, "reason": "tampered"})
        c["freeze"]["content_sha256"] = compute_release_v2_content_sha256(c); yield "excluded_rehash", c

    for label, tampered in tamper_cases():
        v_tam = validate_model(tampered, operation="replay")
        assert not v_tam.can_publish, f"{label} should fail replay"
        assert "RELEASE_INCONSISTENT" in codes(v_tam.issues), f"{label} missing RELEASE_INCONSISTENT"
        assert_all_four_permits_empty(v_tam)

    # 5. Explicit 2.0 -> 1.0 conversion:
    #    - allow_stricter=True succeeds with provenance binding and stricter-or-equal permissions
    v1_rel, prov = convert_v2_release_to_v1(rel, allow_stricter=True)
    assert isinstance(v1_rel, Release)
    assert prov["source_schema_version"] == "2.0" and prov["source_revision"] == 1
    assert prov["stricter_or_equal"] is True
    assert list(build_graph(v1_rel, "permitted").graph.edges(keys=True)) == [("n1", "n2", "e_compat")]

    #    - allow_stricter=False rejects because e_restrict & e_all_pr cannot be equivalently expressed in 1.0!
    with pytest.raises(TopologyError) as exc_conv:
        convert_v2_release_to_v1(rel, allow_stricter=False)
    assert "BASELINE_CONFLICT" in codes(exc_conv.value.issues)

    #    - Relabeling schema_version 2.0 -> 1.0 rejected with FORMAT_INVALID!
    relabelled = deepcopy(rel_raw)
    relabelled["schema_version"] = "1.0"
    with pytest.raises(TopologyError) as exc_relab:
        parse_document(relabelled)
    assert "FORMAT_INVALID" in codes(exc_relab.value.issues)


# ---------------------------------------------------------------------------
# B1-12: Device isolation, incomparable ledger, recovery provable vs unprovable & concurrency
# ---------------------------------------------------------------------------

def test_B1_12_device_isolation_recovery_and_concurrency(tmp_path, monkeypatch):
    dev_bytes = make_device_config([{"tag": "K1", "process_area": "AREA-1"}])
    cfg = tmp_path / "dev.json"
    cfg.write_bytes(dev_bytes)
    dev_sha = load_device_index(cfg).sha256
    root = tmp_path / "models"
    store = ModelStore(root, cfg)

    def make_simple_v2(model_id: str, edge_status: str = "allowed", rev: int = 5):
        b = (
            V2Builder(model_id, dev_bytes, revision=rev)
            .add_section("sec", "other")
            .add_node("a", kind="transfer", process_section_id="sec")
            .add_node("b", kind="buffer", binding_status="mapped", note="", process_section_id="sec")
            .add_mapping("m1", "b", "AREA-1")
            .add_capability("c_op", "b", "operation", operation="electrocoat", step_codes=["electrocoat"])
            .add_capability("c_st", "b", "storage")
            .add_capability("c_tr", "b", "transport")
            .add_edge(
                "e1", "a", "b", route_status=edge_status,
                prod_caps=["c_op"] if edge_status == "allowed" else [],
                stor_caps=["c_st"] if edge_status == "allowed" else [],
                trans_caps=["c_tr"] if edge_status == "allowed" else [],
            )
        )
        b.attach_fit_rules({"type": "capability", "id": "c_st"})
        b.attach_fit_rules({"type": "capability", "id": "c_tr"})
        b.select_all_confirmed()
        return b.build()

    # 1. Incomparable baseline (same digest different index) survives role swap + whitespace change + restart,
    #    explicit rebuild succeeds with new revision!
    m_inc = make_simple_v2("m-inc", "allowed", rev=4)
    m_inc_dir = write_v2_model(root, cfg, m_inc)
    # Tamper stored device_index rb_index without changing device_sha256!
    raw_inc = json.loads((m_inc_dir / "draft.json").read_bytes())
    raw_inc["device_index"][0]["rb_index"] = "wrong-rb"
    marked_bytes = json.dumps(raw_inc, ensure_ascii=False, indent=2).encode("utf-8")
    (m_inc_dir / "draft.json").write_bytes(marked_bytes)

    opened_inc = store.open_draft("m-inc")
    assert "BASELINE_MISSING" in codes(opened_inc.issues)
    assert (m_inc_dir / "incomparable-baselines.json").is_file()

    # Role swap (put marked bytes in previous.json, damage draft.json), add whitespace to device config, restart store!
    (m_inc_dir / "previous.json").write_bytes(marked_bytes)
    (m_inc_dir / "draft.json").write_bytes(b"{broken")
    cfg.write_bytes(dev_bytes + b" ")
    fresh_store = ModelStore(root, cfg)
    rec_inc = fresh_store.preview_recovery("m-inc")
    assert "BASELINE_MISSING" in codes(rec_inc.issues)
    with pytest.raises(TopologyError) as exc_rec_inc:
        fresh_store.restore_draft("m-inc", rec_inc)
    assert "BASELINE_MISSING" in codes(exc_rec_inc.value.issues)

    # Restore marked bytes to draft.json and perform explicit rebuild_baseline=True -> creates rev 5 pending draft!
    (m_inc_dir / "draft.json").write_bytes(marked_bytes)
    new_dev_sha = load_device_index(cfg).sha256
    rebuilt = fresh_store.save_draft(
        "m-inc", None, expected_revision=4, expected_device_sha256=new_dev_sha, rebuild_baseline=True
    )
    assert rebuilt.revision == 5
    assert rebuilt.working_copy.scope.purpose == "candidate"
    assert all(n.review_status == "draft" for n in rebuilt.working_copy.nodes)

    # Corrupt incomparable-baselines.json -> IO_FAILED blocks writes!
    (m_inc_dir / "incomparable-baselines.json").write_bytes(b"{corrupt-ledger")
    with pytest.raises(TopologyError) as exc_led:
        fresh_store.save_draft("m-inc", rebuilt.working_copy, expected_revision=5, expected_device_sha256=new_dev_sha)
    assert "IO_FAILED" in codes(exc_led.value.issues)

    # Retention failure when flushing incomparable-baselines.json -> IO_FAILED & empty permits!
    m_ret_dir = write_v2_model(root, cfg, make_simple_v2("m-ret", "allowed", rev=2))
    raw_ret = json.loads((m_ret_dir / "draft.json").read_bytes())
    raw_ret["device_index"][0]["rb_index"] = "tampered-ret"
    (m_ret_dir / "draft.json").write_bytes(json.dumps(raw_ret, ensure_ascii=False).encode("utf-8"))
    cfg.write_bytes(dev_bytes)
    real_replace = storage._replace_bytes

    def fail_ledger_flush(path: Path, data: bytes):
        if path.name == "incomparable-baselines.json":
            raise OSError("simulated ledger retention failure")
        return real_replace(path, data)

    with monkeypatch.context() as mp:
        mp.setattr(storage, "_replace_bytes", fail_ledger_flush)
        opened_ret = ModelStore(root, cfg).open_draft("m-ret")
        assert "IO_FAILED" in codes(opened_ret.issues)
        with pytest.raises(TopologyError) as exc_ret_pub:
            ModelStore(root, cfg).publish("m-ret", 2, expected_device_sha256=dev_sha)
        assert "IO_FAILED" in codes(exc_ret_pub.value.issues)
    # Clean pending state for m-ret so subsequent tests don't see it
    storage._pending_baselines.pop(m_ret_dir, None)

    # Restore clean device bytes
    cfg.write_bytes(dev_bytes)

    # 2. Bad counter, stale revision, device swap at commit, concurrent publish race (at most 1 release!)
    m_race = make_simple_v2("m-race", "allowed", rev=1)
    m_race_dir = write_v2_model(root, cfg, m_race)

    # Stale revision -> REVISION_CONFLICT
    with pytest.raises(TopologyError) as exc_stale:
        store.save_draft("m-race", m_race, expected_revision=99, expected_device_sha256=dev_sha)
    assert "REVISION_CONFLICT" in codes(exc_stale.value.issues)

    # Bad counter -> BASELINE_MISSING
    (m_race_dir / "revision.counter").write_bytes(b"broken\n")
    with pytest.raises(TopologyError) as exc_cnt:
        store.save_draft("m-race", m_race, expected_revision=1, expected_device_sha256=dev_sha)
    assert "BASELINE_MISSING" in codes(exc_cnt.value.issues)
    (m_race_dir / "revision.counter").write_bytes(b"1\n")

    # Concurrent publish race -> exactly 1 success + 1 RELEASE_EXISTS!
    def do_pub():
        try:
            ModelStore(root, cfg).publish("m-race", 1, expected_device_sha256=dev_sha)
            return "success"
        except TopologyError as exc:
            return exc.issues[0].code

    with ThreadPoolExecutor(max_workers=2) as pool:
        pub_results = sorted(f.result() for f in [pool.submit(do_pub), pool.submit(do_pub)])
    assert pub_results == ["RELEASE_EXISTS", "success"]
    assert cfg.read_bytes() == dev_bytes  # device source untouched!

    # Device swap at commit boundary -> CONFIG_CHANGED, no release written!
    m_swap = make_simple_v2("m-swap", "allowed", rev=1)
    write_v2_model(root, cfg, m_swap)
    orig_verify = ModelStore._verify_device

    def swap_dev(self_store, snap, baseline=None, work=None):
        cfg.write_bytes(dev_bytes + b" ")
        orig_verify(self_store, snap, baseline, work)

    with monkeypatch.context() as mp:
        mp.setattr(ModelStore, "_verify_device", swap_dev)
        with pytest.raises(TopologyError) as exc_sw:
            store.publish("m-swap", 1, expected_device_sha256=dev_sha)
        assert "CONFIG_CHANGED" in codes(exc_sw.value.issues)
    assert not (root / "m-swap" / "releases" / "1.json").exists()
    cfg.write_bytes(dev_bytes)

    # 3. Recovery Case A (PROVABLE): rev 5 backup (e1=allowed), rev 6 verified release (e1=blocked), damaged draft, counter=6!
    m_rec_ok_dir = write_v2_model(root, cfg, make_simple_v2("m-rec-provable", "blocked", rev=6))
    rel6 = store.publish("m-rec-provable", 6, expected_device_sha256=dev_sha)
    assert rel6.revision == 6
    backup5 = make_simple_v2("m-rec-provable", "allowed", rev=5)
    (m_rec_ok_dir / "previous.json").write_bytes(encode_document(backup5))
    (m_rec_ok_dir / "draft.json").write_bytes(b"{damaged-current-rev6")
    (m_rec_ok_dir / "revision.counter").write_bytes(b"6\n")

    prev_ok = store.preview_recovery("m-rec-provable")
    assert prev_ok.provable_baseline is True
    restored_ok = store.restore_draft("m-rec-provable", prev_ok)
    assert restored_ok.revision == 7
    assert restored_ok.working_copy.baseline_boundary.verification == "verified"
    # e1 was demoted and removed from scope/permits due to inherited rev 6 blocked limit!
    assert next(e for e in restored_ok.working_copy.edges if e.edge_id == "e1").review_status == "draft"
    assert "e1" not in restored_ok.working_copy.scope.edge_ids
    assert "e1" not in validate_model(restored_ok.working_copy).permit_view("permitted").edge_ids
    # Attempting to confirm e1=allowed under the SAME context raises BASELINE_CONFLICT!
    st_try = store.save_draft(
        "m-rec-provable", None, expected_revision=7, expected_device_sha256=dev_sha,
        confirm_keys=[PlainObjectKey(type="edge", id="e1")],
    )
    assert PlainObjectKey(type="edge", id="e1") in st_try.review_result.rejected_confirm_keys
    assert "BASELINE_CONFLICT" in codes(st_try.review_result.issues)

    # 4. Recovery Case B (UNPROVABLE — damaged release 6, damaged draft, counter=6)!
    m_rec_bad_rel = write_v2_model(root, cfg, make_simple_v2("m-rec-badrel", "allowed", rev=5))
    (m_rec_bad_rel / "previous.json").write_bytes(encode_document(make_simple_v2("m-rec-badrel", "allowed", rev=5)))
    (m_rec_bad_rel / "draft.json").write_bytes(b"{damaged-draft")
    (m_rec_bad_rel / "releases").mkdir()
    (m_rec_bad_rel / "releases" / "6.json").write_bytes(b"{damaged-release-6")
    (m_rec_bad_rel / "revision.counter").write_bytes(b"6\n")

    prev_br = store.preview_recovery("m-rec-badrel")
    assert prev_br.provable_baseline is False
    restored_br = store.restore_draft("m-rec-badrel", prev_br)
    assert restored_br.working_copy.baseline_boundary.verification == "review_required"
    assert restored_br.working_copy.scope.purpose == "candidate"
    assert next(e for e in restored_br.working_copy.edges if e.edge_id == "e1").review_status == "draft"
    assert "REVIEW_REQUIRED" in codes(restored_br.issues)
    assert_all_four_permits_empty(validate_model(restored_br.working_copy))

    # 5. Recovery Case C (UNPROVABLE — NO release 6, missing draft.json OR damaged draft.json, counter=6)!
    for variant, corrupt_draft in (("missing", False), ("damaged", True)):
        mid = f"m-rec-unpub-{variant}"
        m_rec_unpub = write_v2_model(root, cfg, make_simple_v2(mid, "allowed", rev=5))
        (m_rec_unpub / "previous.json").write_bytes(encode_document(make_simple_v2(mid, "allowed", rev=5)))
        if corrupt_draft:
            (m_rec_unpub / "draft.json").write_bytes(b"{damaged-unpub-rev6")
        else:
            (m_rec_unpub / "draft.json").unlink()
        (m_rec_unpub / "revision.counter").write_bytes(b"6\n")

        prev_unpub = store.preview_recovery(mid)
        assert prev_unpub.provable_baseline is False
        restored_unpub = store.restore_draft(mid, prev_unpub)
        assert restored_unpub.working_copy.baseline_boundary.verification == "review_required"
        assert restored_unpub.working_copy.scope.purpose == "candidate"
        assert_all_four_permits_empty(validate_model(restored_unpub.working_copy))

    # 6. Counter skip ONLY while current draft IS intact & trusted -> NOT unprovable!
    m_skip_dir = write_v2_model(root, cfg, make_simple_v2("m-skip", "allowed", rev=5))
    (m_skip_dir / "revision.counter").write_bytes(b"7\n")
    opened_skip = store.open_draft("m-skip")
    assert opened_skip.working_copy.baseline_boundary.verification == "verified"
    saved_skip = store.save_draft("m-skip", opened_skip.working_copy, expected_revision=5, expected_device_sha256=dev_sha)
    assert saved_skip.revision == 8
    assert saved_skip.working_copy.baseline_boundary.verification == "verified"
    assert "e1" in validate_model(saved_skip.working_copy).permit_view("permitted").edge_ids


# ---------------------------------------------------------------------------
# Local HTTP service end-to-end verification of 2.0 + upgrade endpoints
# ---------------------------------------------------------------------------

def test_B1_http_v2_upgrade_confirm_publish_and_replay(tmp_path):
    root = tmp_path / "models"
    cfg = tmp_path / "demo_device.json"
    cfg.write_bytes((FIXTURES / "demo_device.json").read_bytes())
    dev_sha = load_device_index(cfg).sha256

    src_dir = root / "demo"
    src_dir.mkdir(parents=True)
    (src_dir / "draft.json").write_bytes((FIXTURES / "demo_draft.json").read_bytes())
    (src_dir / "revision.counter").write_bytes(b"4\n")

    with local_editor(root, cfg) as req:
        # 1. Preview & apply 1.0 -> 2.0 upgrade over HTTP
        st, prev = req("POST", "/api/model/upgrade/preview", {
            "source_model_id": "demo",
            "source_kind": "draft",
            "source_revision": 4,
            "target_model_id": "demo-v2-http",
        })
        assert st == 200 and prev["can_apply"] is True

        st, applied = req("POST", "/api/model/upgrade", {
            "binding": prev["binding"],
            "preview_sha256": prev["preview_sha256"],
        })
        assert st == 201 and applied["initial_revision"] == 1 and applied["current_revision"] == 1

        # 2. List models shows both 1.0 (read_only=True) and 2.0 (read_only=False)
        st, listed = req("GET", "/api/models")
        assert st == 200
        by_id = {m["model_id"]: m for m in listed["models"]}
        assert by_id["demo"]["schema_version"] == "1.0" and by_id["demo"]["read_only"] is True
        assert by_id["demo-v2-http"]["schema_version"] == "2.0" and by_id["demo-v2-http"]["read_only"] is False

        # 3. Preview edit & pure confirmation & candidate publish & release view + download on 2.0
        st, opened = req("GET", "/api/model", params={"model_id": "demo-v2-http"})
        assert st == 200 and opened["read_only"] is False and opened["revision"] == 1

        st, conf = req("PUT", "/api/model", {
            "model_id": "demo-v2-http",
            "expected_revision": 1,
            "expected_device_sha256": dev_sha,
            "confirm_keys": [
                {"type": "mapping", "id": "m"},
                {"type": "node", "id": "b"},
                {"type": "node", "id": "t"},
            ],
        })
        assert st == 200 and conf["revision"] == 2
        assert len(conf["review_result"]["confirmed_keys"]) == 3

        st, exp_prev = req("GET", "/api/model/export/preview", params={
            "model_id": "demo-v2-http",
            "expected_revision": 2,
            "expected_device_sha256": dev_sha,
        })
        assert st == 200 and exp_prev["can_publish"] is True and len(exp_prev["permits"]) == 4

        st, receipt = req("POST", "/api/model/export", {
            "model_id": "demo-v2-http",
            "expected_revision": 2,
            "expected_device_sha256": dev_sha,
        })
        assert st == 201 and receipt["revision"] == 2

        st, rel_view = req("GET", "/api/model/release", params={"model_id": "demo-v2-http", "revision": 2})
        assert st == 200 and rel_view["release_view"]["schema_version"] == "2.0"
        assert len(rel_view["permits"]) == 4

        st, dl = req("GET", "/api/model/release", params={
            "model_id": "demo-v2-http", "revision": 2, "download": "true"
        })
        assert st == 200 and dl == (root / "demo-v2-http" / "releases" / "2.json").read_bytes()
