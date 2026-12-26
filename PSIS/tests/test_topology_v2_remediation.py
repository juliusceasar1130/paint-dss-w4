"""Regression tests for the Codex implementation review findings R01-R10, Ruling 1 and supplemental items.

Source: PSIS/docs/tool/psis-P1-模型格式与升级-实现-复审_codex_20261222.md
Every test uses synthetic offline fixtures only (no PG, no real models or site configs).
"""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import socket
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlencode

from PIL import Image
import pytest
import uvicorn

from psis.topology import (
    ModelStore,
    PlainObjectKey,
    PurposePermissionKey,
    TopologyError,
    encode_document,
    load_device_index,
    parse_document,
    validate_model,
)
from psis.topology import storage, upgrade
from psis.topology.model_v2 import compute_release_v2_content_sha256
from psis.topology_editor.app import create_app

from topology_v2_helpers import (
    CTX,
    V2Builder,
    assert_all_four_permits_empty,
    dir_digest_map,
    ev,
    make_device_config,
    rev_fields,
    write_v2_model,
)


FIXTURES = Path(__file__).parent / "fixtures" / "topology"
_REVIEW_COLLECTIONS = (
    "nodes", "edges", "mappings", "capabilities", "purpose_permissions", "production_sections",
    "baseline_roles", "production_relations", "pvc_oven_modes", "rule_applicability", "rules",
    "catalogs", "resources",
)


def codes(items) -> set[str]:
    return {it.code for it in items}


def reasons(items) -> set[str]:
    return {it.reason for it in items}


def view(val, name):
    return val.permit_view(name)


def recontext(doc: dict, ctx: str) -> dict:
    """Return a copy with scope and every review object switched to a new baseline context."""
    out = deepcopy(doc)
    out["scope"]["context"] = ctx
    for coll in _REVIEW_COLLECTIONS:
        for item in out[coll]:
            item["context"] = ctx
    return out


def _png(color: str = "blue") -> bytes:
    buf = BytesIO()
    Image.new("RGB", (8, 6), color).save(buf, format="PNG")
    return buf.getvalue()


@contextmanager
def http_editor(root: Path, config: Path):
    static = root.parent / "_static_remed"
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

            def req(method, path, body=None, *, params=None, headers=None):
                hdrs = {"Origin": origin, "X-PSIS-Editor": "1", **(headers or {})}
                if isinstance(body, dict):
                    hdrs["Content-Type"] = "application/json"
                    body = json.dumps(body, ensure_ascii=False).encode("utf-8")
                if params:
                    path += "?" + urlencode(params)
                conn = HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    conn.request(method, path, body, headers=hdrs)
                    resp = conn.getresponse()
                    raw = resp.read()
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
# Shared synthetic fixtures
# ---------------------------------------------------------------------------

LINE_DEV = make_device_config([{"tag": "E3-1", "process_area": "L3-BUF"}])


def line_builder(*, deny_rule: bool = False, interlock: bool = False) -> V2Builder:
    """Two independent topcoat lines plus a shared-resource storage edge (B1-09 shape)."""
    b = (
        V2Builder("lines", LINE_DEV)
        .add_section("sec-tc", "topcoat_main")
        .add_section("sec-other", "other")
        .add_node("sand1", kind="process", line="1", process_section_id="sec-tc")
        .add_node("sort1", kind="transfer", line="1", process_section_id="sec-tc")
        .add_node("sp1", kind="process", line="1", process_section_id="sec-tc")
        .add_node("sand2", kind="process", line="2", process_section_id="sec-tc")
        .add_node("sp2", kind="process", line="2", process_section_id="sec-tc")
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
            "res1", 1, "throughput",
            targets=[
                {"type": "purpose_permission", "id": "e3", "purpose": "storage"},
                {"type": "purpose_permission", "id": "e3", "purpose": "transit"},
            ],
            metering={"kind": "node", "node_id": "hub3", "edge_ids": []},
        )
    )
    b.fit_ids = {}
    for cid in ("cap_sort1", "cap_b3_tr"):
        b.fit_ids[cid] = b.attach_fit_rules({"type": "capability", "id": cid})
    if deny_rule:
        b.add_all_allowed_base_rules()
        b.add_catalog("cat_bt", 1, "body_type", [
            {"code": c, "label": c, "source_kind": "source", "source_missing": False}
            for c in ("SUV", "MPV", "SEDAN")
        ])
        b.add_set_rule(
            "r_deny_bt", 1, "body_type", "deny_list", codes=["SUV", "MPV"],
            coverage={"catalog_refs": [{"id": "cat_bt", "version": 1}], "codes": ["SUV", "MPV", "SEDAN"]},
        )
        b.deny_ra = b.attach_ra({"type": "capability", "id": "cap_b3_stor"}, "body_type",
                                rule_ref={"id": "r_deny_bt", "version": 1})
        b.fit_ids["cap_b3_stor"] = [
            b.deny_ra,
            b.attach_ra({"type": "capability", "id": "cap_b3_stor"}, "carrier_type",
                        rule_ref={"id": "r-all-carrier_type", "version": 1}),
        ]
    else:
        b.fit_ids["cap_b3_stor"] = b.attach_fit_rules({"type": "capability", "id": "cap_b3_stor"})
    for cid in ("cap_sp1", "cap_sp2"):
        b.fit_ids[cid] = b.attach_fit_rules({"type": "capability", "id": cid},
                                            dims=("body_type", "color", "body_type_color"))
    if interlock:
        b.add_condition_rule("r_lock", 1, "interlock", "entry interlock released", ["interlock_state"])
        b.lock_ra = b.attach_ra({"type": "baseline_role", "id": "r_ent1"}, "interlock",
                                rule_ref={"id": "r_lock", "version": 1})
    b.doc["baseline"]["pre_start_ids"] = ["sand1", "sand2"]
    b.doc["baseline"]["spray_ids"] = ["sp1", "sp2"]
    b.select_all_confirmed()
    return b


def drop_ra(doc: dict, ra_id: str) -> None:
    """Delete one applicability record and all reverse references to it, keeping the document consistent."""
    doc["rule_applicability"] = [ra for ra in doc["rule_applicability"] if ra["applicability_id"] != ra_id]
    for coll in ("capabilities", "edges", "purpose_permissions", "production_relations", "pvc_oven_modes", "resources"):
        for item in doc[coll]:
            if ra_id in item.get("rule_applicability_ids", []):
                item["rule_applicability_ids"].remove(ra_id)
            for ep in item.get("exit_paths", []):
                if ra_id in ep["rule_applicability_ids"]:
                    ep["rule_applicability_ids"].remove(ra_id)
    if ra_id in doc["scope"]["rule_applicability_ids"]:
        doc["scope"]["rule_applicability_ids"].remove(ra_id)


def _store(tmp_path: Path, dev_bytes: bytes = LINE_DEV, name: str = "models"):
    cfg = tmp_path / f"{name}-dev.json"
    cfg.write_bytes(dev_bytes)
    root = tmp_path / name
    return ModelStore(root, cfg), root, cfg, load_device_index(cfg).sha256


def captured(store: ModelStore, root: Path, cfg: Path, dev_sha: str, model) -> object:
    """Write a confirmed model, then save once so the server captures its confirmed upper bounds."""
    write_v2_model(root, cfg, model)
    state = store.save_draft(model.model_id, store.open_draft(model.model_id).working_copy,
                             expected_revision=model.revision, expected_device_sha256=dev_sha)
    assert state.revision == model.revision + 1
    return state.working_copy


# ---------------------------------------------------------------------------
# R01: every §4.3 boundary kind is captured and compared under the same context
# ---------------------------------------------------------------------------

def test_R01_same_context_upper_bounds_for_all_boundary_kinds(tmp_path):
    store, root, cfg, dev_sha = _store(tmp_path)
    base = line_builder(deny_rule=True)
    assert validate_model(base.build()).can_publish
    work = captured(store, root, cfg, dev_sha, base.build())
    assert {e.limit.kind for e in work.baseline_boundary.entries} >= {
        "capability", "role", "resource", "rule", "rule_applicability",
    }
    doc = work.model_dump(mode="python")

    def cap(d, cid):
        return next(c for c in d["capabilities"] if c["capability_id"] == cid)

    def expand_capability(d):
        cap(d, "cap_sp1")["step_codes"] = ["main_color", "blacktop"]

    def drop_resource_target(d):
        d["resources"][0]["targets"] = [t for t in d["resources"][0]["targets"] if t.get("purpose") != "transit"]
        next(p for p in d["purpose_permissions"] if p["edge_id"] == "e3" and p["purpose"] == "transit")["resource_refs"] = []

    def move_metering(d):
        d["resources"][0]["metering"]["node_id"] = "buf3"

    def drop_denied_code(d):
        next(r for r in d["rules"] if r["rule_id"] == "r_deny_bt")["definition"]["codes"] = ["SUV"]

    def deny_to_all_allowed(d):
        r = next(r for r in d["rules"] if r["rule_id"] == "r_deny_bt")
        r["definition"].update(declaration="all_allowed_confirmed", codes=[], coverage=None)

    def ra_not_applicable(d):
        ra = next(ra for ra in d["rule_applicability"] if ra["applicability_id"] == base.deny_ra)
        ra.update(status="not_applicable", rule_ref=None)

    def ra_deleted(d):
        drop_ra(d, base.deny_ra)

    def move_role(d):
        next(r for r in d["baseline_roles"] if r["role_id"] == "r_st1")["node_id"] = "sort1"

    cases = (
        ("capability", expand_capability, "boundary_capability_expansion"),
        ("resource_target", drop_resource_target, "boundary_resource_expansion"),
        ("resource_metering", move_metering, "boundary_resource_expansion"),
        ("rule_codes", drop_denied_code, "boundary_rule_expansion"),
        ("rule_declaration", deny_to_all_allowed, "boundary_rule_expansion"),
        ("ra_not_applicable", ra_not_applicable, "boundary_rule_applicability_expansion"),
        ("ra_deleted", ra_deleted, "boundary_rule_applicability_expansion"),
        ("role", move_role, "boundary_role_expansion"),
    )
    for label, mutate, reason in cases:
        same_ctx = deepcopy(doc)
        mutate(same_ctx)
        v_same = validate_model(same_ctx)
        assert not v_same.can_publish, label
        assert any(i.code == "BASELINE_CONFLICT" and i.reason == reason for i in v_same.issues), (label, v_same.issues)
        assert_all_four_permits_empty(v_same)
        # Switching the baseline context with re-confirmed objects removes the same-context expansion conflict.
        v_new = validate_model(recontext(same_ctx, "ctx-B"))
        assert reason not in reasons(v_new.issues), (label, v_new.issues)

    # Capability expansion under a new context is fully publishable and yields a replacement voucher.
    new_doc = deepcopy(doc)
    expand_capability(new_doc)
    v_cap_b = validate_model(recontext(new_doc, "ctx-B"))
    assert v_cap_b.can_publish, v_cap_b.issues
    assert PlainObjectKey(type="capability", id="cap_sp1") in {rep.key for _, rep in v_cap_b.boundary_replacements}

    # Store flow: saving the proposal demotes it; confirming it under the old context is rejected.
    edit = store.open_draft("lines").working_copy
    next(c for c in edit.capabilities if c.capability_id == "cap_sp1").step_codes = ["main_color", "blacktop"]
    saved = store.save_draft("lines", edit, expected_revision=2, expected_device_sha256=dev_sha)
    assert next(c for c in saved.working_copy.capabilities if c.capability_id == "cap_sp1").review_status == "draft"
    tried = store.save_draft("lines", None, expected_revision=saved.revision, expected_device_sha256=dev_sha,
                             confirm_keys=[PlainObjectKey(type="capability", id="cap_sp1")])
    assert PlainObjectKey(type="capability", id="cap_sp1") in tried.review_result.rejected_confirm_keys
    assert "boundary_capability_expansion" in reasons(tried.review_result.issues)

    # Publish path: a forged confirmed expansion under the same context is refused with no release written.
    pub_store, pub_root, pub_cfg, pub_sha = _store(tmp_path, name="pub")
    forged = deepcopy(doc)
    expand_capability(forged)
    pub_dir = write_v2_model(pub_root, pub_cfg, parse_document(forged))
    with pytest.raises(TopologyError) as rejected:
        pub_store.publish("lines", forged["revision"], expected_device_sha256=pub_sha)
    assert "boundary_capability_expansion" in reasons(rejected.value.issues)
    assert not (pub_dir / "releases").exists()


def test_R01_rehanging_same_applicability_id_preserves_original_target(tmp_path):
    store, root, cfg, dev_sha = _store(tmp_path)
    base = line_builder(interlock=True)
    original = captured(store, root, cfg, dev_sha, base.build())
    doc = original.model_dump(mode="python")
    ra = next(ra for ra in doc["rule_applicability"] if ra["applicability_id"] == base.lock_ra)
    ra["target"]["id"] = "r_ent2"
    bad = validate_model(doc)
    assert not bad.can_publish
    assert any(i.code == "BASELINE_CONFLICT" and i.reason == "boundary_rule_applicability_expansion"
               and PlainObjectKey(type="baseline_role", id="r_ent1") in i.related_objects for i in bad.issues)
    assert_all_four_permits_empty(bad)

    # A distinct, independently reviewed equivalent restriction at the old
    # target preserves it; the new target is still reviewed under its own ID.
    restored = deepcopy(doc)
    old_ra = deepcopy(next(ra for ra in original.model_dump(mode="python")["rule_applicability"]
                          if ra["applicability_id"] == base.lock_ra))
    old_ra["applicability_id"] = "replacement-lock-at-original-entry"
    restored["rule_applicability"].append(old_ra)
    restored["scope"]["rule_applicability_ids"].append(old_ra["applicability_id"])
    assert validate_model(restored).can_publish

    # New context independently confirmed may re-evaluate the original entry;
    # a replacement voucher applies to the old target, not the moved RA ID.
    new_ctx = validate_model(recontext(doc, "ctx-B"))
    assert new_ctx.can_publish, new_ctx.issues
    assert PlainObjectKey(type="baseline_role", id="r_ent1") in {rep.key for _, rep in new_ctx.boundary_replacements}


# ---------------------------------------------------------------------------
# R02: same-ID split, no silent path cap, parallel channel evidence
# ---------------------------------------------------------------------------

def _blocked_route_builder() -> V2Builder:
    dev = make_device_config([{"tag": "BUF-A", "process_area": "AREA-A"}])
    b = (
        V2Builder("route", dev)
        .add_section("sec", "other")
        .add_node("src", kind="transfer", process_section_id="sec")
        .add_node("mid", kind="transfer", process_section_id="sec")
        .add_node("buf", kind="buffer", binding_status="mapped", note="", process_section_id="sec")
        .add_mapping("m_buf", "buf", "AREA-A")
        .add_capability("cap_buf_stor", "buf", "storage")
        .add_edge("e_blk", "src", "buf", route_status="blocked",
                  channel_identity={"channel_id": "ch-orig", "station_sequence": ["S1", "S2"], "evidence": ev("主通道")})
    )
    b.attach_fit_rules({"type": "capability", "id": "cap_buf_stor"})
    b.select_all_confirmed()
    return b


def _edge(eid, frm, to, ci=None):
    return {
        "edge_id": eid, "from_id": frm, "to_id": to, "kind": "forward", "route_status": "purpose_restricted",
        "note": "", "rule_applicability_ids": [], "resource_refs": [], "production_capability_ids": [],
        "storage_capability_ids": [], "transit_capability_ids": [], "channel_identity": ci,
        **rev_fields(confirmed=True, context=CTX, locator=f"edge:{eid}"),
    }


def _storage_pp(eid):
    return {
        "edge_id": eid, "purpose": "storage", "route_status": "allowed", "capability_ids": ["cap_buf_stor"],
        "rule_applicability_ids": [], "resource_refs": [],
        **rev_fields(confirmed=True, context=CTX, locator=f"pp:{eid}:storage"),
    }


def _add_storage_edge(doc, eid, frm, to, ci=None):
    doc["edges"].append(_edge(eid, frm, to, ci))
    doc["purpose_permissions"].append(_storage_pp(eid))
    doc["scope"]["edge_ids"].append(eid)
    doc["scope"]["purpose_keys"].append({"edge_id": eid, "purpose": "storage"})


def _add_node(doc, nid):
    doc["nodes"].append({
        "node_id": nid, "name": nid, "kind": "transfer", "group_id": None, "line": None,
        "binding_status": "not_required", "note": "合成逻辑节点", "process_section_id": "sec",
        **rev_fields(confirmed=True, context=CTX, locator=f"node:{nid}"),
    })
    doc["layout"]["nodes"][nid] = {"x": 0.0, "y": 0.0}
    doc["scope"]["node_ids"].append(nid)


def test_R02_split_reusing_old_id_and_paths_beyond_32_are_caught(tmp_path):
    store, root, cfg, dev_sha = _store(tmp_path, _blocked_route_builder().doc and make_device_config(
        [{"tag": "BUF-A", "process_area": "AREA-A"}]))
    work = captured(store, root, cfg, dev_sha, _blocked_route_builder().build())
    doc = work.model_dump(mode="python")

    # Same-ID split: e_blk shortened to src->mid (old ID kept) plus e2 mid->buf.
    split = deepcopy(doc)
    e_blk = next(e for e in split["edges"] if e["edge_id"] == "e_blk")
    e_blk.update(to_id="mid", route_status="purpose_restricted")
    split["purpose_permissions"].append(_storage_pp("e_blk"))
    split["scope"]["purpose_keys"].append({"edge_id": "e_blk", "purpose": "storage"})
    _add_storage_edge(split, "e2", "mid", "buf")
    v_split = validate_model(split)
    assert not v_split.can_publish
    assert any(i.code == "BASELINE_CONFLICT" and i.reason == "boundary_bypass_proven"
               and i.witness_edge_ids == ["e_blk", "e2"] for i in v_split.issues), v_split.issues
    assert_all_four_permits_empty(v_split)

    # 35 parallel corridors: the first 34 are proven independent, the 35th reuses the original channel.
    def corridors(last_same: bool):
        d = deepcopy(doc)
        for i in range(35):
            mid = f"m{i:02d}"
            _add_node(d, mid)
            for leg, frm, to in (("a", "src", mid), ("b", mid, "buf")):
                if last_same and i == 34:
                    ci = {"channel_id": "ch-orig", "station_sequence": [], "evidence": ev("原通道复用")}
                else:
                    ci = {"channel_id": f"ch-{i:02d}{leg}", "station_sequence": [f"X{i:02d}{leg}"],
                          "evidence": ev(f"独立通道{i:02d}{leg}", source="独立通道勘察")}
                _add_storage_edge(d, f"p{i:02d}{leg}", frm, to, ci)
        return d

    v_many = validate_model(corridors(last_same=True))
    assert any(i.code == "BASELINE_CONFLICT" and i.reason == "boundary_bypass_proven"
               and i.witness_edge_ids == ["p34a", "p34b"] for i in v_many.issues), v_many.issues
    assert_all_four_permits_empty(v_many)
    v_indep = validate_model(corridors(last_same=False))
    assert not reasons(v_indep.issues) & {
        "boundary_bypass_proven", "boundary_successor_ambiguous", "boundary_corridor_unprovable",
    }, v_indep.issues


def test_R02_parallel_edges_need_distinct_physical_channel_evidence(tmp_path):
    def build(ci_b, *, confirmed=True):
        b = line_builder()
        next(e for e in b.doc["edges"] if e["edge_id"] == "e3")["channel_identity"] = {
            "channel_id": "ch-e3", "station_sequence": ["H1"], "evidence": ev("e3 通道图"),
        }
        b.add_edge("e3b", "hub3", "buf3", route_status="purpose_restricted", channel_identity=ci_b, confirmed=confirmed)
        b.add_purpose("e3b", "storage", "allowed", capability_ids=["cap_b3_stor"], confirmed=confirmed)
        b.select_all_confirmed()
        return b

    distinct = {"channel_id": "ch-e3b", "station_sequence": ["H2"], "evidence": ev("e3b 通道图")}
    v_ok = validate_model(build(distinct).build())
    assert v_ok.can_publish, v_ok.issues
    assert "e3b" in view(v_ok, "storage").edge_ids

    for label, ci, reason in (
        ("same_channel_id", {**distinct, "channel_id": "ch-e3"}, "parallel_edge_channel_evidence_duplicate"),
        ("same_stations", {**distinct, "station_sequence": ["H1"]}, "parallel_edge_channel_evidence_duplicate"),
        ("same_evidence_no_stations", None, "parallel_edge_channel_evidence_duplicate"),
        ("missing", "missing", "parallel_edge_channel_evidence_missing"),
    ):
        if label == "same_evidence_no_stations":
            b = build({"channel_id": "ch-e3b", "station_sequence": [], "evidence": ev("共用证据")})
            next(e for e in b.doc["edges"] if e["edge_id"] == "e3")["channel_identity"] = {
                "channel_id": "ch-e3", "station_sequence": [], "evidence": ev("共用证据"),
            }
        else:
            b = build(None if ci == "missing" else ci)
        v_bad = validate_model(b.build())
        assert not v_bad.can_publish, label
        assert any(i.code == "REVIEW_REQUIRED" and i.reason == reason for i in v_bad.issues), (label, v_bad.issues)
        assert_all_four_permits_empty(v_bad)

    # Confirmation applies the same rule: a draft parallel edge with a duplicate channel is not confirmed.
    store, root, cfg, dev_sha = _store(tmp_path)
    dup = build({**distinct, "channel_id": "ch-e3"}, confirmed=False)
    write_v2_model(root, cfg, dup.build())
    tried = store.save_draft("lines", None, expected_revision=1, expected_device_sha256=dev_sha,
                             confirm_keys=[PlainObjectKey(type="edge", id="e3b")])
    assert PlainObjectKey(type="edge", id="e3b") in tried.review_result.rejected_confirm_keys
    assert "parallel_edge_channel_evidence_duplicate" in reasons(tried.review_result.issues)


# ---------------------------------------------------------------------------
# R03: production eligibility matches section, operation and step codes
# ---------------------------------------------------------------------------

def test_R03_section_steps_capability_and_applicability_must_match(tmp_path):
    # Section asks for blacktop while the spray capabilities only cover main_color.
    b_bt = line_builder()
    b_bt.doc["production_sections"][0]["step_codes"] = ["blacktop"]
    v_bt = validate_model(b_bt.doc)
    assert not v_bt.can_publish
    assert "capability_section_step_mismatch" in reasons(v_bt.issues), v_bt.issues
    assert_all_four_permits_empty(v_bt)

    # Applicability scoped to blacktop only cannot satisfy the main_color section's colour condition.
    b_ra = line_builder()
    next(c for c in b_ra.doc["capabilities"] if c["capability_id"] == "cap_sp1")["step_codes"] = ["main_color", "blacktop"]
    color_ra = b_ra.fit_ids["cap_sp1"][1]
    next(ra for ra in b_ra.doc["rule_applicability"] if ra["applicability_id"] == color_ra)["step_codes"] = ["blacktop"]
    v_ra = validate_model(b_ra.doc)
    assert not v_ra.can_publish
    assert any(i.code == "REVIEW_REQUIRED" and i.reason == "required_condition_missing" for i in v_ra.issues), v_ra.issues
    assert "e1_sp" not in view(v_ra, "production").edge_ids

    # Confirmation shares the same rules: mismatched section and empty capability_ids are rejected.
    store, root, cfg, dev_sha = _store(tmp_path)
    key = PurposePermissionKey(type="purpose_permission", id="e1_sp", purpose="production")
    for label, mutate in (
        ("section_mismatch", lambda d: d["production_sections"][0].update(step_codes=["blacktop"])),
        ("no_capability", lambda d: next(p for p in d["purpose_permissions"]
                                         if p["edge_id"] == "e1_sp")["capability_ids"].clear()),
    ):
        b = line_builder()
        mutate(b.doc)
        next(p for p in b.doc["purpose_permissions"] if p["edge_id"] == "e1_sp")["review_status"] = "draft"
        b.doc["scope"]["purpose"] = "candidate"
        for field, value in list(b.doc["scope"].items()):
            if isinstance(value, list):
                b.doc["scope"][field] = []
        write_v2_model(root, cfg, b.build())
        tried = store.save_draft("lines", None, expected_revision=1, expected_device_sha256=dev_sha, confirm_keys=[key])
        assert key in tried.review_result.rejected_confirm_keys, label
        assert tried.revision == 1, label


# ---------------------------------------------------------------------------
# R04: node/role dependencies discovered from the referencing side; compatible projection
# ---------------------------------------------------------------------------

def test_R04_role_interlock_and_node_resource_close_scope_and_projection():
    b_lock = line_builder(interlock=True)
    assert validate_model(b_lock.doc).can_publish
    omitted = deepcopy(b_lock.doc)
    omitted["scope"]["rule_applicability_ids"].remove(b_lock.lock_ra)
    v_lock = validate_model(omitted)
    assert not v_lock.can_publish and "SCOPE_OPEN" in codes(v_lock.issues), v_lock.issues
    assert_all_four_permits_empty(v_lock)

    dev = make_device_config([{"tag": "K1", "process_area": "AREA-1"}])

    def simple(with_resource: bool):
        b = (
            V2Builder("node-res", dev)
            .add_section("sec", "other")
            .add_node("a", kind="transfer", process_section_id="sec")
            .add_node("b", kind="buffer", binding_status="mapped", note="", process_section_id="sec")
            .add_mapping("m1", "b", "AREA-1")
            .add_capability("c_op", "b", "operation", operation="electrocoat", step_codes=["electrocoat"])
            .add_capability("c_st", "b", "storage")
            .add_capability("c_tr", "b", "transport")
            .add_edge("e1", "a", "b", route_status="allowed", prod_caps=["c_op"], stor_caps=["c_st"], trans_caps=["c_tr"])
        )
        b.attach_fit_rules({"type": "capability", "id": "c_st"})
        b.attach_fit_rules({"type": "capability", "id": "c_tr"})
        if with_resource:
            b.add_resource("res_b", 1, "throughput", targets=[{"type": "node", "id": "b"}],
                           metering={"kind": "node", "node_id": "b", "edge_ids": []})
        b.select_all_confirmed()
        return b

    v_plain = validate_model(simple(False).doc)
    assert v_plain.can_publish and view(v_plain, "permitted").edge_ids == ["e1"]

    with_res = simple(True)
    v_res = validate_model(with_res.doc)
    assert v_res.can_publish, v_res.issues
    assert view(v_res, "permitted").edge_ids == []
    for purpose in ("production", "storage", "transit"):
        assert "e1" in view(v_res, purpose).edge_ids

    no_res = deepcopy(with_res.doc)
    no_res["scope"]["resource_refs"] = []
    v_open = validate_model(no_res)
    assert not v_open.can_publish and "SCOPE_OPEN" in codes(v_open.issues), v_open.issues
    assert_all_four_permits_empty(v_open)


# ---------------------------------------------------------------------------
# R05: D-state stock evidence per node; physical storage fit
# ---------------------------------------------------------------------------

PVC_DEV = make_device_config([{"tag": "OVEN-1", "process_area": "PVC-OVEN"}])


def pvc_d_builder(*, cap_exit_evidence: bool) -> V2Builder:
    exit_with = {"edge_ids": ["e_out"], "purpose": "transit", "rule_applicability_ids": [],
                 "existing_stock_evidence": ev("D炉在位存量现场移出确认")}
    cap_exit = dict(exit_with) if cap_exit_evidence else {**exit_with, "existing_stock_evidence": None}
    b = (
        V2Builder("pvc-d", PVC_DEV)
        .add_section("sec-pvc", "pvc")
        .add_node("in_n", kind="transfer", process_section_id="sec-pvc")
        .add_node("oven", kind="process", binding_status="mapped", note="", process_section_id="sec-pvc")
        .add_node("out_n", kind="transfer", process_section_id="sec-pvc")
        .add_mapping("m_oven", "oven", "PVC-OVEN")
        .add_capability("cap_dry", "oven", "operation", operation="dry", step_codes=["dry"])
        .add_capability("cap_stor", "oven", "storage", exit_paths=[cap_exit])
        .add_capability("cap_out_tr", "out_n", "transport")
        .add_edge("e_in", "in_n", "oven", route_status="purpose_restricted")
        .add_edge("e_out", "oven", "out_n", route_status="purpose_restricted")
        .add_purpose("e_out", "transit", "allowed", capability_ids=["cap_out_tr"])
        .add_pvc_oven("oven", "D", exit_paths=[dict(exit_with)])
    )
    b.attach_fit_rules({"type": "capability", "id": "cap_stor"})
    b.attach_fit_rules({"type": "capability", "id": "cap_out_tr"})
    b.select_all_confirmed()
    return b


def test_R05_d_state_stock_evidence_per_node_and_storage_fit(tmp_path):
    v_cap = validate_model(pvc_d_builder(cap_exit_evidence=False).doc)
    assert v_cap.can_publish, v_cap.issues
    cap_exit = next(s for s in view(v_cap, "storage").storage_exits if s.owner_key.type == "capability")
    assert cap_exit.storage_exit_status == "review_required"
    assert "existing_stock_evidence_missing" in reasons(cap_exit.reasons)
    pvc_exit = next(s for s in view(v_cap, "storage").storage_exits if s.owner_key.type == "pvc_oven_mode")
    assert pvc_exit.storage_exit_status == "confirmed"
    v_cap_ok = validate_model(pvc_d_builder(cap_exit_evidence=True).doc)
    assert next(s for s in view(v_cap_ok, "storage").storage_exits
                if s.owner_key.type == "capability").storage_exit_status == "confirmed"

    # Physical storage capability on a mapped node without body/carrier fit declarations.
    b_fit = line_builder()
    for ra_id in b_fit.fit_ids["cap_b3_stor"]:
        drop_ra(b_fit.doc, ra_id)
    v_fit = validate_model(b_fit.doc)
    assert not v_fit.can_publish
    assert "REVIEW_REQUIRED" in codes(v_fit.issues), v_fit.issues
    assert_all_four_permits_empty(v_fit)

    store, root, cfg, dev_sha = _store(tmp_path)
    next(c for c in b_fit.doc["capabilities"] if c["capability_id"] == "cap_b3_stor")["review_status"] = "draft"
    b_fit.select_all_confirmed()
    write_v2_model(root, cfg, b_fit.build())
    key = PlainObjectKey(type="capability", id="cap_b3_stor")
    tried = store.save_draft("lines", None, expected_revision=1, expected_device_sha256=dev_sha, confirm_keys=[key])
    assert key in tried.review_result.rejected_confirm_keys


# ---------------------------------------------------------------------------
# R06: withdrawal propagates along production relations and keeps independent permits
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("withdrawn", [
    PurposePermissionKey(type="purpose_permission", id="e1_sort", purpose="production"),
    PlainObjectKey(type="capability", id="cap_sort1"),
])
def test_R06_upstream_withdrawal_prunes_downstream_and_keeps_line2(tmp_path, withdrawn):
    store, root, cfg, dev_sha = _store(tmp_path)
    write_v2_model(root, cfg, line_builder().build())
    state = store.save_draft("lines", None, expected_revision=1, expected_device_sha256=dev_sha,
                             withdraw_keys=[withdrawn])
    scope = state.working_copy.scope
    assert {"edge_id": "e1_sp", "purpose": "production"} not in [pk.model_dump() for pk in scope.purpose_keys]
    assert "rel_1sp" not in scope.production_relation_ids
    after = {pv.view: pv for pv in state.review_result.permit_after}
    assert "e2_sp" in after["production"].edge_ids
    assert "e3" in after["storage"].edge_ids and "e3" in after["transit"].edge_ids
    assert "e1_sp" not in after["production"].edge_ids
    assert any(i.reason == "dependency_demoted" for i in state.review_result.issues), state.review_result.issues
    reopened = validate_model(state.working_copy)
    assert reopened.can_publish, reopened.issues


# ---------------------------------------------------------------------------
# R07: trusted history gates every permit payload; rebuild and recovery keep newest limits
# ---------------------------------------------------------------------------

def test_R07_damaged_or_regressed_counter_and_incomparable_open_emit_no_permits(tmp_path):
    store, root, cfg, dev_sha = _store(tmp_path)
    for label, revision, counter in (("damaged", 1, b"broken\n"), ("regressed", 3, b"2\n")):
        b = line_builder()
        b.doc["revision"] = revision
        directory = write_v2_model(root, cfg, b.build())
        (directory / "revision.counter").write_bytes(counter)
        opened = store.open_draft("lines")
        assert "BASELINE_MISSING" in codes(opened.issues), label
        assert opened.working_copy.scope.purpose == "candidate", label
        assert_all_four_permits_empty(validate_model(opened.working_copy))
        if opened.review_result is not None:
            for pv in (*opened.review_result.permit_before, *opened.review_result.permit_after):
                assert pv.edge_ids == [] and pv.node_ids == [], label

    directory = write_v2_model(root, cfg, line_builder().build())
    raw = json.loads((directory / "draft.json").read_bytes())
    raw["device_index"][0]["rb_index"] = "forged-index"
    (directory / "draft.json").write_bytes(json.dumps(raw, ensure_ascii=False).encode("utf-8"))
    opened = store.open_draft("lines")
    assert "BASELINE_MISSING" in codes(opened.issues)
    assert opened.review_result is not None
    for pv in (*opened.review_result.permit_before, *opened.review_result.permit_after):
        assert pv.edge_ids == [] and pv.node_ids == []


def test_R07_rebuild_keeps_newer_blocked_limit_from_backup(tmp_path):
    dev = make_device_config([{"tag": "BUF-A", "process_area": "AREA-A"}])
    store, root, cfg, dev_sha = _store(tmp_path, dev)
    work2 = captured(store, root, cfg, dev_sha, _blocked_route_builder().build())
    assert any(e.subject.id == "e_blk" and e.limit.kind == "route" for e in work2.baseline_boundary.entries)
    third = store.save_draft("route", work2, expected_revision=2, expected_device_sha256=dev_sha)
    directory = root / "route"
    backup = parse_document((directory / "previous.json").read_bytes())
    assert any(e.subject.id == "e_blk" for e in backup.baseline_boundary.entries)

    # The current draft loses both the limit and the confirmed blocked edge, and is incomparable.
    damaged = third.working_copy.model_dump(mode="python")
    damaged["baseline_boundary"]["entries"] = []
    e_blk = next(e for e in damaged["edges"] if e["edge_id"] == "e_blk")
    e_blk.update(route_status="unknown", review_status="draft")
    damaged["scope"]["edge_ids"].remove("e_blk")
    damaged["device_index"][0]["rb_index"] = "forged-index"
    (directory / "draft.json").write_bytes(json.dumps(damaged, ensure_ascii=False).encode("utf-8"))
    assert "BASELINE_MISSING" in codes(store.open_draft("route").issues)

    rebuilt = store.save_draft("route", None, expected_revision=third.revision, expected_device_sha256=dev_sha,
                               rebuild_baseline=True)
    assert rebuilt.revision == third.revision + 1
    assert any(e.subject.id == "e_blk" and e.limit.kind == "route"
               for e in rebuilt.working_copy.baseline_boundary.entries)
    assert rebuilt.working_copy.baseline_boundary.verification == "review_required"
    assert rebuilt.working_copy.baseline_boundary.source_revision == 2
    assert rebuilt.working_copy.scope.purpose == "candidate"
    assert "latest_baseline_unprovable" in reasons(rebuilt.issues)
    assert_all_four_permits_empty(validate_model(rebuilt.working_copy))
    reopened = store.open_draft("route")
    assert reopened.working_copy.baseline_boundary.source_revision == 2
    assert reopened.working_copy.baseline_boundary.verification == "review_required"


@pytest.mark.parametrize("cover", [False, True])
def test_R07_higher_damaged_release_must_have_trusted_coverage(tmp_path, cover):
    store, root, cfg, dev_sha = _store(tmp_path)
    base = line_builder()
    base.doc["revision"] = 3
    directory = write_v2_model(root, cfg, base.build())
    releases = directory / "releases"
    releases.mkdir()
    (releases / "4.json").write_bytes(b"{damaged")
    if cover:
        # Current rev 3 remains intact, but an independently replayable higher
        # release proves the latest baseline. Produce it from a separate root.
        other, other_root, other_cfg, other_sha = _store(tmp_path, name="cover")
        base.doc["revision"] = 5
        write_v2_model(other_root, other_cfg, base.build())
        rel = other.publish("lines", 5, expected_device_sha256=other_sha)
        (releases / "5.json").write_bytes(encode_document(rel))
    (directory / "revision.counter").write_bytes(b"5\n")
    opened = store.open_draft("lines")
    checked, _ = store.preview_publish("lines", 3, expected_device_sha256=dev_sha)
    if cover:
        assert opened.working_copy.baseline_boundary.verification == "verified"
        assert checked.can_publish
    else:
        assert opened.working_copy.baseline_boundary.verification == "review_required"
        assert opened.working_copy.scope.purpose == "candidate"
        assert not checked.can_publish
        assert_all_four_permits_empty(checked)
        with pytest.raises(TopologyError):
            store.publish("lines", 3, expected_device_sha256=dev_sha)
        assert not (releases / "3.json").exists()
    saved = store.save_draft("lines", opened.working_copy, expected_revision=3, expected_device_sha256=dev_sha)
    assert saved.working_copy.baseline_boundary.verification == ("verified" if cover else "review_required")


@pytest.mark.parametrize("marker_preexisting", [False, True])
def test_R07_rebuild_never_uses_incomparable_backup(tmp_path, marker_preexisting):
    store, root, cfg, dev_sha = _store(tmp_path)
    blocked = _blocked_route_builder()
    # Use matching device source bytes for this independently synthetic model.
    cfg.write_bytes(make_device_config([{"tag": "BUF-A", "process_area": "AREA-A"}]))
    dev_sha = load_device_index(cfg).sha256
    blocked.doc["revision"] = 3
    directory = write_v2_model(root, cfg, blocked.build())
    prev = blocked.build().model_copy(deep=True)
    prev.revision = 2
    prev.device_index[0] = prev.device_index[0].model_copy(update={"rb_index": "forged-backup-index"})
    (directory / "previous.json").write_bytes(encode_document(prev))
    if marker_preexisting:
        raw = (directory / "previous.json").read_bytes()
        (directory / "incomparable-baselines.json").write_text(json.dumps({sha256(raw).hexdigest(): {
            "revision": 2, "file": "previous.json", "reason": "same_config_different_index"
        }}), encoding="utf-8")
        cfg.write_bytes(cfg.read_bytes() + b" ")  # Ledger still disqualifies old bytes despite changed configuration.
        dev_sha = load_device_index(cfg).sha256
    current = blocked.build().model_copy(deep=True)
    current.device_sha256 = dev_sha
    current.device_index[0] = current.device_index[0].model_copy(update={"rb_index": "forged-current-index"})
    (directory / "draft.json").write_bytes(encode_document(current))
    rebuilt = store.save_draft("route", None, expected_revision=3, expected_device_sha256=dev_sha, rebuild_baseline=True)
    assert rebuilt.working_copy.baseline_boundary.verification == "review_required"
    assert rebuilt.working_copy.baseline_boundary.source_revision is None
    assert not rebuilt.working_copy.baseline_boundary.entries
    assert_all_four_permits_empty(validate_model(rebuilt.working_copy))


def test_R07_same_revision_replayed_release_covers_marked_current(tmp_path):
    store, root, cfg, dev_sha = _store(tmp_path)
    base = line_builder()
    base.doc["revision"] = 3
    directory = write_v2_model(root, cfg, base.build())
    store.publish("lines", 3, expected_device_sha256=dev_sha)
    current = base.build().model_dump(mode="python")
    current["device_index"][0]["rb_index"] = "wrong-index"
    (directory / "draft.json").write_bytes(json.dumps(current, ensure_ascii=False).encode("utf-8"))
    opened = store.open_draft("lines")
    assert "BASELINE_MISSING" in codes(opened.issues)
    preview = store.preview_recovery("lines")
    assert preview.provable_baseline
    rebuilt = store.restore_draft("lines", preview)
    assert rebuilt.working_copy.baseline_boundary.verification == "verified"
    assert rebuilt.working_copy.baseline_boundary.source_revision == 3
    assert rebuilt.working_copy.scope.purpose == "candidate"


@pytest.mark.parametrize("cover", [False, True])
def test_R07_marked_higher_backup_cannot_prove_basis_of_current(tmp_path, cover):
    store, root, cfg, dev_sha = _store(tmp_path)
    base = line_builder()
    base.doc["revision"] = 3
    directory = write_v2_model(root, cfg, base.build())
    previous = base.build().model_dump(mode="python")
    previous["revision"] = 4
    previous["device_index"][0]["rb_index"] = "wrong-previous-index"
    (directory / "previous.json").write_bytes(json.dumps(previous, ensure_ascii=False).encode("utf-8"))
    (directory / "revision.counter").write_bytes(b"4\n")
    if cover:
        alternate, alt_root, alt_cfg, alt_sha = _store(tmp_path, name="cover")
        base.doc["revision"] = 4
        write_v2_model(alt_root, alt_cfg, base.build())
        rel = alternate.publish("lines", 4, expected_device_sha256=alt_sha)
        releases = directory / "releases"
        releases.mkdir()
        (releases / "4.json").write_bytes(encode_document(rel))
    opened = store.open_draft("lines")
    assert (directory / "incomparable-baselines.json").is_file()
    assert opened.working_copy.baseline_boundary.verification == ("verified" if cover else "review_required")
    checked, _ = store.preview_publish("lines", 3, expected_device_sha256=dev_sha)
    assert checked.can_publish is cover


def test_R07_incomparable_frozen_release_marker_survives_configuration_change(tmp_path):
    store, root, cfg, dev_sha = _store(tmp_path)
    base = line_builder()
    base.doc["revision"] = 3
    directory = write_v2_model(root, cfg, base.build())
    alternate, alt_root, alt_cfg, alt_sha = _store(tmp_path, name="cover")
    base.doc["revision"] = 4
    write_v2_model(alt_root, alt_cfg, base.build())
    release = alternate.publish("lines", 4, expected_device_sha256=alt_sha).model_dump(mode="python")
    release["device_index"][0]["rb_index"] = "forged-release-index"
    release["freeze"]["content_sha256"] = compute_release_v2_content_sha256(release)
    raw = encode_document(parse_document(release))
    assert validate_model(raw, operation="replay").can_publish
    releases = directory / "releases"
    releases.mkdir()
    (releases / "4.json").write_bytes(raw)
    (directory / "revision.counter").write_bytes(b"4\n")

    opened = store.open_draft("lines")
    assert opened.working_copy.baseline_boundary.verification == "review_required"
    assert opened.working_copy.baseline_boundary.source_revision == 3
    ledger = json.loads((directory / "incomparable-baselines.json").read_bytes())
    assert ledger[sha256(raw).hexdigest()]["file"] == "releases/4.json"
    # Reopening in a fresh store after configuration-byte drift must not turn
    # the same immutable release into trustworthy evidence.
    cfg.write_bytes(cfg.read_bytes() + b" ")
    fresh = ModelStore(root, cfg)
    reopened = fresh.open_draft("lines")
    assert reopened.working_copy.baseline_boundary.verification == "review_required"
    assert reopened.working_copy.baseline_boundary.source_revision == 3
    assert_all_four_permits_empty(validate_model(reopened.working_copy))
    with pytest.raises(TopologyError) as rejected:
        fresh.read_release("lines", 4)
    assert "BASELINE_MISSING" in codes(rejected.value.issues)
    assert (releases / "4.json").read_bytes() == raw


def test_R07_recovery_never_upgrades_review_required_backup(tmp_path):
    dev = make_device_config([{"tag": "K1", "process_area": "AREA-1"}])
    store, root, cfg, dev_sha = _store(tmp_path, dev)
    b = (
        V2Builder("rec", dev, revision=5)
        .add_section("sec", "other")
        .add_node("a", kind="transfer", process_section_id="sec")
        .add_node("b", kind="buffer", binding_status="mapped", note="", process_section_id="sec")
        .add_mapping("m1", "b", "AREA-1")
        .add_capability("c_st", "b", "storage")
        .add_edge("e1", "a", "b", route_status="purpose_restricted")
        .add_purpose("e1", "storage", "allowed", capability_ids=["c_st"])
    )
    b.attach_fit_rules({"type": "capability", "id": "c_st"})
    b.select_all_confirmed()
    model = b.build()
    directory = write_v2_model(root, cfg, model)
    store.publish("rec", 5, expected_device_sha256=dev_sha)

    unproved = model.model_copy(deep=True)
    unproved.baseline_boundary.verification = "review_required"
    (directory / "previous.json").write_bytes(encode_document(unproved))
    (directory / "draft.json").write_bytes(b"{damaged")
    (directory / "revision.counter").write_bytes(b"5\n")
    preview = store.preview_recovery("rec")
    restored = store.restore_draft("rec", preview)
    assert restored.working_copy.baseline_boundary.verification == "review_required"


def test_B1_09_empty_draft_and_nonbusiness_save_keep_the_boundary_source(tmp_path):
    store, _, _, dev_sha = _store(tmp_path)
    created = store.create_draft("blank", "Blank", context=CTX, as_of="2026-12-22",
                                 expected_device_sha256=dev_sha)
    draft = store.open_draft("blank").working_copy
    assert draft == created.working_copy
    assert draft.baseline_boundary.source_revision is None
    draft.name = "Renamed blank"
    saved = store.save_draft("blank", draft, expected_revision=1, expected_device_sha256=dev_sha)
    assert saved.revision == 2
    assert saved.working_copy.baseline_boundary.source_revision is None
    assert store.read_stored_draft("blank") == store.open_draft("blank").working_copy == saved.working_copy


@pytest.mark.parametrize(("migrated", "legacy_revision"), [(False, 2), (True, 2), (True, 3)])
def test_B1_09_legacy_unproved_boundary_source_is_ignored_in_history_only(tmp_path, migrated, legacy_revision):
    device = (FIXTURES / "demo_device.json").read_bytes() if migrated else LINE_DEV
    store, root, _, dev_sha = _store(tmp_path, device)
    if migrated:
        src = _v1_source(root, with_background=False) / "draft.json"
        old = json.loads(src.read_bytes())
        for edge in old["edges"]:
            edge["route_status"] = "blocked"
        src.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        preview = store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4,
                                        target_model_id="blank")
        store.apply_upgrade(preview.binding, preview.preview_sha256)
    else:
        store.create_draft("blank", "Blank", context=CTX, as_of="2026-12-22",
                           expected_device_sha256=dev_sha)

    initial = store.read_stored_draft("blank")
    assert bool(initial.baseline_boundary.entries) is migrated
    if migrated:
        assert initial.migration.source_revision == 4
    frozen = store.publish("blank", 1, expected_device_sha256=dev_sha).model_dump(mode="python")
    release_revision = legacy_revision if legacy_revision == 3 else 1
    frozen["revision"] = release_revision
    frozen["baseline_boundary"]["source_revision"] = legacy_revision - 1
    frozen["freeze"]["content_sha256"] = compute_release_v2_content_sha256(frozen)
    legacy_release = parse_document(frozen)
    legacy_release_bytes = encode_document(legacy_release)
    directory = root / "blank"
    release_file = directory / "releases" / f"{release_revision}.json"
    release_file.write_bytes(legacy_release_bytes)

    draft_file = directory / "draft.json"
    legacy_draft = initial.model_copy(deep=True)
    for revision in range(2, legacy_revision + 1):
        (directory / "previous.json").write_bytes(draft_file.read_bytes())
        legacy_draft.revision = revision
        legacy_draft.name = f"Renamed with the old editor at revision {revision}"
        legacy_draft.baseline_boundary.source_revision = revision - 1
        draft_file.write_bytes(encode_document(legacy_draft))
    legacy_draft_bytes = draft_file.read_bytes()
    (directory / "revision.counter").write_bytes(f"{legacy_revision}\n".encode("ascii"))

    opened = store.open_draft("blank").working_copy
    assert opened.baseline_boundary.entries == initial.baseline_boundary.entries
    assert opened.baseline_boundary.source_revision is None
    assert opened.migration == initial.migration
    assert draft_file.read_bytes() == legacy_draft_bytes
    assert store.read_release("blank", release_revision) == (legacy_release, legacy_release_bytes)

    opened.name = "Renamed with the current editor"
    saved = store.save_draft("blank", opened, expected_revision=legacy_revision, expected_device_sha256=dev_sha)
    assert saved.revision == legacy_revision + 1
    assert saved.working_copy.baseline_boundary.source_revision is None
    assert saved.working_copy.baseline_boundary.entries == initial.baseline_boundary.entries
    assert saved.working_copy.migration == initial.migration
    assert store.read_stored_draft("blank") == store.open_draft("blank").working_copy == saved.working_copy
    assert store.publish("blank", saved.revision, expected_device_sha256=dev_sha).baseline_boundary.source_revision is None
    assert store.open_draft("blank").working_copy == saved.working_copy
    assert release_file.read_bytes() == legacy_release_bytes
    assert store.read_release("blank", release_revision) == (legacy_release, legacy_release_bytes)

    if legacy_revision == 3:
        builder = V2Builder("blank", device, context=opened.scope.context, as_of=opened.scope.as_of)
        builder.doc = saved.working_copy.model_dump(mode="python")
        (builder.add_section("native", "other")
         .add_node("local-a", kind="transfer", process_section_id="native", confirmed=False)
         .add_node("local-b", kind="transfer", process_section_id="native", confirmed=False)
         .add_edge("local-block", "local-a", "local-b", route_status="blocked", confirmed=False))
        pending = store.save_draft("blank", builder.build(), expected_revision=saved.revision,
                                   expected_device_sha256=dev_sha)
        keys = [PlainObjectKey(type="node", id="local-a"), PlainObjectKey(type="node", id="local-b"),
                PlainObjectKey(type="edge", id="local-block")]
        confirmed = store.save_draft("blank", expected_revision=pending.revision, expected_device_sha256=dev_sha,
                                     confirm_keys=keys)
        assert set(confirmed.review_result.confirmed_keys) == set(keys)
        assert confirmed.working_copy.baseline_boundary.source_revision == confirmed.revision
        assert store.open_draft("blank").working_copy == confirmed.working_copy
        assert store.publish("blank", confirmed.revision, expected_device_sha256=dev_sha).baseline_boundary.source_revision == confirmed.revision
        assert store.read_release("blank", release_revision) == (legacy_release, legacy_release_bytes)


def test_B1_09_boundary_source_is_assigned_only_to_a_committed_confirmation(tmp_path, monkeypatch):
    dev = make_device_config([{"tag": "A", "process_area": "AREA-A"}])
    store, root, cfg, dev_sha = _store(tmp_path, dev)
    draft = (V2Builder("source", dev)
             .add_section("sec", "other")
             .add_node("a", kind="transfer", process_section_id="sec")
             .add_node("b", kind="transfer", process_section_id="sec")
             .add_node("unchecked", kind="transfer", process_section_id="sec", confirmed=False)
             .add_edge("blocked", "a", "b", route_status="blocked", confirmed=False))
    draft.doc["nodes"][-1]["evidence"] = []
    directory = write_v2_model(root, cfg, draft.build())
    raw = (directory / "draft.json").read_bytes()
    counter = directory / "revision.counter"
    counter.write_bytes(b"7\n")
    first = store.open_draft("source").working_copy
    assert first.baseline_boundary.source_revision is None

    good_key = PlainObjectKey(type="edge", id="blocked")
    bad_key = PlainObjectKey(type="node", id="unchecked")
    preview = validate_model(first, load_device_index(cfg), original=first, confirm_keys=[good_key, bad_key])
    assert preview.review_result.confirmed_keys == [good_key]
    assert preview.model.revision == 1
    assert preview.model.baseline_boundary.source_revision is None
    assert any(e.subject == good_key for e in preview.model.baseline_boundary.entries)
    assert (directory / "draft.json").read_bytes() == raw
    assert counter.read_bytes() == b"7\n"

    zero = store.save_draft("source", expected_revision=1, expected_device_sha256=dev_sha, confirm_keys=[bad_key])
    assert zero.review_result.rejected_confirm_keys == [bad_key]
    assert zero.revision == 1 and zero.working_copy.baseline_boundary == first.baseline_boundary
    assert (directory / "draft.json").read_bytes() == raw
    assert counter.read_bytes() == b"7\n"

    with monkeypatch.context() as fault:
        def deny_commit(*args, **kwargs):
            raise OSError("synthetic pre-commit write failure")

        fault.setattr(store, "_verify_commit_device", deny_commit)
        with pytest.raises(TopologyError) as rejected:
            store.save_draft("source", expected_revision=1, expected_device_sha256=dev_sha, confirm_keys=[good_key])
        assert codes(rejected.value.issues) == {"IO_FAILED"}

    assert (directory / "draft.json").read_bytes() == raw
    assert store.open_draft("source").working_copy.baseline_boundary == first.baseline_boundary
    saved = store.save_draft("source", expected_revision=1, expected_device_sha256=dev_sha,
                             confirm_keys=[good_key, bad_key])
    assert saved.revision == 9
    assert saved.review_result.confirmed_keys == [good_key]
    assert saved.review_result.rejected_confirm_keys == [bad_key]
    assert saved.working_copy.baseline_boundary.source_revision == 9
    assert saved.working_copy == store.read_stored_draft("source") == store.open_draft("source").working_copy

    edited = saved.working_copy.model_copy(deep=True)
    edited.name = "Renamed"
    edited.layout.viewport.x = 20
    renamed = store.save_draft("source", edited, expected_revision=9, expected_device_sha256=dev_sha)
    assert renamed.revision == 10
    assert renamed.working_copy.baseline_boundary == saved.working_copy.baseline_boundary
    assert renamed.working_copy == store.read_stored_draft("source") == store.open_draft("source").working_copy
    with pytest.raises(TopologyError) as stale:
        store.save_draft("source", edited, expected_revision=9, expected_device_sha256=dev_sha)
    assert codes(stale.value.issues) == {"REVISION_CONFLICT"}
    frozen = store.publish("source", 10, expected_device_sha256=dev_sha)
    assert frozen.baseline_boundary.source_revision == 9
    assert store.load_release("source", 10) == frozen
    assert store.open_draft("source").working_copy == renamed.working_copy

    candidate = renamed.working_copy.model_copy(update={"name": "Another rename"})
    newer = store.save_draft("source", candidate, expected_revision=10, expected_device_sha256=dev_sha)
    assert newer.working_copy.baseline_boundary.source_revision == 9
    (directory / "draft.json").write_bytes(b"{damaged")
    restored = store.restore_draft("source", store.preview_recovery("source"))
    assert restored.revision == 12
    assert restored.working_copy.baseline_boundary.verification == "review_required"
    assert restored.working_copy.baseline_boundary.source_revision == 9
    assert store.read_stored_draft("source") == store.open_draft("source").working_copy == restored.working_copy


def test_B1_12_recovering_a_blank_draft_does_not_create_boundary_evidence(tmp_path):
    store, root, _, dev_sha = _store(tmp_path)
    original = store.create_draft("blank", "Blank", context=CTX, as_of="2026-12-22",
                                  expected_device_sha256=dev_sha)
    working = original.working_copy.model_copy(update={"name": "Renamed blank"})
    store.save_draft("blank", working, expected_revision=1, expected_device_sha256=dev_sha)
    (root / "blank" / "draft.json").write_bytes(b"{damaged")
    restored = store.restore_draft("blank", store.preview_recovery("blank"))
    assert restored.revision == 3
    assert restored.working_copy.baseline_boundary.verification == "review_required"
    assert restored.working_copy.baseline_boundary.source_revision is None
    assert store.read_stored_draft("blank") == store.open_draft("blank").working_copy == restored.working_copy


@pytest.mark.parametrize("change_assignment", [False, True])
def test_B1_09_zero_success_confirmation_never_commits_device_drift(tmp_path, change_assignment):
    store, root, cfg, dev_sha = _store(tmp_path)
    builder = line_builder().add_node("unchecked", kind="transfer", process_section_id="sec-other",
                                      confirmed=False)
    builder.doc["nodes"][-1]["evidence"] = []
    directory = write_v2_model(root, cfg, builder.build())
    checked_draft = store.open_draft("lines").working_copy
    store.save_draft("lines", checked_draft, expected_revision=1, expected_device_sha256=dev_sha)
    draft_file = directory / "draft.json"
    raw = draft_file.read_bytes()
    previous = (directory / "previous.json").read_bytes()
    original = parse_document(raw)
    checked = validate_model(store.open_draft("lines").working_copy, load_device_index(cfg))
    assert "e3" in checked.permit_view("storage").edge_ids

    if change_assignment:
        cfg.write_bytes(make_device_config([{"tag": "UNRELATED", "process_area": "INDEPENDENT"}]))
    else:
        cfg.write_bytes(cfg.read_bytes() + b" ")
    new_sha = load_device_index(cfg).sha256
    rejected_key = PlainObjectKey(type="node", id="unchecked")
    rejected = store.save_draft("lines", expected_revision=2, expected_device_sha256=new_sha,
                                 confirm_keys=[rejected_key])
    assert rejected.revision == 2
    assert rejected.device_sha256 == new_sha
    assert rejected.working_copy.baseline_boundary == original.baseline_boundary
    assert rejected.review_result.confirmed_keys == []
    assert rejected.review_result.rejected_confirm_keys == [rejected_key]
    assert rejected.review_result.demoted_keys == []
    assert rejected.review_result.removed_scope_only_keys == []
    assert rejected.review_result.permit_before == rejected.review_result.permit_after
    storage_view = next(pv for pv in rejected.review_result.permit_after if pv.view == "storage")
    assert ("e3" in storage_view.edge_ids) is not change_assignment
    assert draft_file.read_bytes() == raw
    assert (directory / "revision.counter").read_bytes() == b"2\n"
    assert (directory / "previous.json").read_bytes() == previous


def _unconfirmed_blocked_boundary(dev, model_id, *, revision=1):
    return (V2Builder(model_id, dev, revision=revision)
            .add_section("sec", "other")
            .add_node("a", kind="transfer", process_section_id="sec")
            .add_node("b", kind="transfer", process_section_id="sec")
            .add_edge("blocked", "a", "b", route_status="blocked", confirmed=False))


def test_B1_12_future_source_claim_does_not_replace_actual_confirmed_evidence(tmp_path):
    store, root, cfg, dev_sha = _store(tmp_path)
    builder = _unconfirmed_blocked_boundary(LINE_DEV, "source", revision=2)
    builder.doc["baseline_boundary"]["source_revision"] = 999
    directory = write_v2_model(root, cfg, builder.build())
    assert store.open_draft("source").working_copy.baseline_boundary.source_revision is None

    key = PlainObjectKey(type="edge", id="blocked")
    saved = store.save_draft("source", expected_revision=2, expected_device_sha256=dev_sha, confirm_keys=[key])
    assert saved.revision == 3 and saved.review_result.confirmed_keys == [key]
    assert saved.working_copy.baseline_boundary.source_revision == 3
    assert store.read_stored_draft("source") == store.open_draft("source").working_copy == saved.working_copy
    assert parse_document((directory / "previous.json").read_bytes()).baseline_boundary.source_revision == 999

    alternate, alt_root, alt_cfg, alt_sha = _store(tmp_path, name="alternate")
    builder.doc = saved.working_copy.model_dump(mode="python")
    builder.doc["revision"] = 4
    builder.add_edge("later", "b", "a", route_status="blocked")
    write_v2_model(alt_root, alt_cfg, builder.build())
    released = alternate.publish("source", 4, expected_device_sha256=alt_sha)
    assert released.baseline_boundary.source_revision == 4
    (directory / "releases").mkdir()
    (_, released_bytes) = alternate.read_release("source", 4)
    (directory / "releases" / "4.json").write_bytes(released_bytes)
    (directory / "revision.counter").write_bytes(b"4\n")

    reopened = store.open_draft("source").working_copy
    assert reopened.revision == 3
    assert reopened.baseline_boundary.source_revision == 4
    assert {e.subject.id for e in reopened.baseline_boundary.entries} == {"blocked", "later"}

    raw = (directory / "draft.json").read_bytes()
    already_confirmed = store.save_draft("source", expected_revision=3, expected_device_sha256=dev_sha,
                                         confirm_keys=[key])
    assert already_confirmed.revision == 3
    assert already_confirmed.review_result.confirmed_keys == []
    assert already_confirmed.working_copy.baseline_boundary == reopened.baseline_boundary
    assert (directory / "draft.json").read_bytes() == raw

    (directory / "releases" / "5.json").write_bytes(b"{damaged")
    (directory / "revision.counter").write_bytes(b"5\n")
    unproved = store.save_draft("source", expected_revision=3, expected_device_sha256=dev_sha, confirm_keys=[key])
    assert unproved.revision == 3
    assert unproved.review_result.rejected_confirm_keys == [key]
    assert unproved.working_copy.baseline_boundary.verification == "review_required"
    assert unproved.working_copy.baseline_boundary.source_revision == 4
    assert unproved.working_copy.baseline_boundary.entries == reopened.baseline_boundary.entries
    assert_all_four_permits_empty(validate_model(unproved.working_copy))
    assert (directory / "draft.json").read_bytes() == raw
    assert (directory / "revision.counter").read_bytes() == b"5\n"


def test_B1_12_recovered_boundary_rejects_old_context_and_records_independent_confirmation(tmp_path):
    store, root, cfg, dev_sha = _store(tmp_path)
    builder = _unconfirmed_blocked_boundary(LINE_DEV, "source")
    base = builder.build()
    directory = write_v2_model(root, cfg, base)
    store.save_draft("source", base, expected_revision=1, expected_device_sha256=dev_sha)
    draft_file = directory / "draft.json"
    draft_file.write_bytes(b"{damaged")
    restored = store.restore_draft("source", store.preview_recovery("source"))
    assert restored.revision == 3
    assert restored.working_copy.baseline_boundary.verification == "review_required"
    assert restored.working_copy.baseline_boundary.source_revision is None
    raw = draft_file.read_bytes()
    keys = [PlainObjectKey(type="node", id="a"), PlainObjectKey(type="node", id="b"),
            PlainObjectKey(type="edge", id="blocked")]
    snapshot = load_device_index(cfg)

    preview = validate_model(restored.working_copy, snapshot, original=restored.working_copy, confirm_keys=keys)
    assert preview.review_result.confirmed_keys == []
    assert set(preview.review_result.rejected_confirm_keys) == set(keys)
    assert all(any(i.code == "REVIEW_REQUIRED" and k in i.related_objects for i in preview.review_result.issues)
               for k in keys)
    refused = store.save_draft("source", expected_revision=3, expected_device_sha256=dev_sha, confirm_keys=keys)
    assert refused.revision == 3
    assert refused.working_copy.baseline_boundary == restored.working_copy.baseline_boundary
    assert refused.review_result.confirmed_keys == []
    assert set(refused.review_result.rejected_confirm_keys) == set(keys)
    assert draft_file.read_bytes() == raw
    assert (directory / "revision.counter").read_bytes() == b"3\n"

    new_context = refused.working_copy.model_copy(deep=True)
    new_context.scope.context = "new-context"
    for obj in (*new_context.nodes, *new_context.edges):
        obj.context = new_context.scope.context
    saved = store.save_draft("source", new_context, expected_revision=3, expected_device_sha256=dev_sha)
    assert saved.revision == 4
    assert saved.working_copy.baseline_boundary.source_revision is None
    preview = validate_model(saved.working_copy, snapshot, original=saved.working_copy, confirm_keys=keys)
    assert set(preview.review_result.confirmed_keys) == set(keys)
    assert preview.model.baseline_boundary.source_revision is None

    confirmed = store.save_draft("source", expected_revision=4, expected_device_sha256=dev_sha, confirm_keys=keys)
    assert confirmed.revision == 5
    assert set(confirmed.review_result.confirmed_keys) == set(keys)
    boundary = confirmed.working_copy.baseline_boundary
    assert boundary.source_revision == 5
    assert boundary.verification == "review_required" and boundary.context == CTX
    assert any(e.subject.id == "blocked" and e.limit.context == "new-context" for e in boundary.entries)
    assert store.read_stored_draft("source") == store.open_draft("source").working_copy == confirmed.working_copy


def test_B1_11_frozen_read_ignores_only_unrelated_pending_diagnostics(tmp_path, monkeypatch):
    store, root, cfg, dev_sha = _store(tmp_path)
    directory = write_v2_model(root, cfg, line_builder().build())
    frozen = store.publish("lines", 1, expected_device_sha256=dev_sha)
    release, raw = store.read_release("lines", 1)
    assert release == frozen
    draft_file = directory / "draft.json"
    incomparable = json.loads(draft_file.read_bytes())
    incomparable["device_index"][0]["rb_index"] = "wrong-draft-index"
    incomparable_bytes = encode_document(parse_document(incomparable))
    draft_file.write_bytes(incomparable_bytes)
    original_replace = storage._replace_bytes

    def deny_ledger(path, data):
        if path.name == "incomparable-baselines.json":
            raise PermissionError("synthetic diagnostics write failure")
        original_replace(path, data)

    with monkeypatch.context() as fault:
        fault.setattr(storage, "_replace_bytes", deny_ledger)
        opened = store.open_draft("lines")
        assert "IO_FAILED" in codes(opened.issues)
        assert opened.working_copy.scope.purpose == "candidate"
        assert_all_four_permits_empty(validate_model(opened.working_copy))
        with pytest.raises(TopologyError) as rejected:
            store.save_draft("lines", expected_revision=1, expected_device_sha256=dev_sha)
        assert codes(rejected.value.issues) == {"IO_FAILED"}
        with pytest.raises(TopologyError) as rejected:
            store.preview_publish("lines", 1, expected_device_sha256=dev_sha)
        assert codes(rejected.value.issues) == {"IO_FAILED"}
        assert draft_file.read_bytes() == incomparable_bytes
        assert store.read_release("lines", 1) == (frozen, raw)

        ledger_file = directory / "incomparable-baselines.json"
        ledger_file.write_bytes(b"{invalid")
        with pytest.raises(TopologyError) as rejected:
            store.read_release("lines", 1)
        assert codes(rejected.value.issues) == {"IO_FAILED"}
        ledger_file.write_text(json.dumps({sha256(incomparable_bytes).hexdigest(): {
            "revision": 1, "file": "draft.json", "reason": "same_config_different_index"
        }}), encoding="utf-8")

    store.open_draft("lines")
    assert store.read_release("lines", 1) == (frozen, raw)
    tampered = json.loads(raw)
    tampered["freeze"]["content_sha256"] = "0" * 64
    (directory / "releases" / "1.json").write_bytes(encode_document(parse_document(tampered)))
    with pytest.raises(TopologyError) as rejected:
        store.read_release("lines", 1)
    assert "RELEASE_INCONSISTENT" in codes(rejected.value.issues)


def test_B1_11_frozen_read_cannot_miss_marker_becoming_durable(tmp_path, monkeypatch):
    store, root, cfg, dev_sha = _store(tmp_path)
    directory = write_v2_model(root, cfg, line_builder().build())
    store.publish("lines", 1, expected_device_sha256=dev_sha)
    _, raw = store.read_release("lines", 1)
    digest = sha256(raw).hexdigest()
    store._remember_baseline(directory, digest, 1, "releases/1.json")

    with pytest.raises(TopologyError) as pending:
        store.read_release("lines", 1)
    assert codes(pending.value.issues) == {"BASELINE_MISSING"}

    read_ledger = store._baseline_ledger

    def persist_after_first_ledger_snapshot(path):
        before = read_ledger(path)
        assert digest not in before
        with store._locked("lines"):
            assert digest in read_ledger(path, flush=True)
        return before

    with monkeypatch.context() as interleave:
        interleave.setattr(store, "_baseline_ledger", persist_after_first_ledger_snapshot)
        with pytest.raises(TopologyError) as during_flush:
            store.read_release("lines", 1)
        assert codes(during_flush.value.issues) == {"BASELINE_MISSING"}
    with pytest.raises(TopologyError) as persisted:
        store.read_release("lines", 1)
    assert codes(persisted.value.issues) == {"BASELINE_MISSING"}
    assert (directory / "releases" / "1.json").read_bytes() == raw


# ---------------------------------------------------------------------------
# R08: final pre-commit checks and trusted retry
# ---------------------------------------------------------------------------

def _v1_source(root: Path, *, with_background: bool = True) -> Path:
    src = root / "src1"
    src.mkdir(parents=True)
    doc = json.loads((FIXTURES / "demo_draft.json").read_bytes())
    doc["model_id"] = "src1"
    if with_background:
        doc["layout"]["background"] = {"path": "bg.png", "x": 0, "y": 0, "visible": True, "scale": 1}
        (src / "backgrounds").mkdir()
        (src / "backgrounds" / "bg.png").write_bytes(_png("yellow"))
    (src / "draft.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    (src / "revision.counter").write_bytes(b"4\n")
    return src


def test_B1_02_migration_keeps_legacy_limits_separate_from_native_boundary_source(tmp_path):
    store, root, _, _ = _store(tmp_path, (FIXTURES / "demo_device.json").read_bytes())
    src = _v1_source(root, with_background=False) / "draft.json"
    source = json.loads(src.read_bytes())
    source["edges"].reverse()
    for edge in source["edges"]:
        edge["route_status"] = "blocked"
    raw = json.dumps(source, ensure_ascii=False).encode("utf-8")
    src.write_bytes(raw)

    preview = store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4,
                                    target_model_id="migrated")
    store.apply_upgrade(preview.binding, preview.preview_sha256)
    persisted = store.read_stored_draft("migrated")
    reopened = store.open_draft("migrated").working_copy
    assert persisted.revision == 1 and persisted.migration.source_revision == 4
    assert persisted.baseline_boundary.source_revision is None
    assert [entry.subject.id for entry in persisted.baseline_boundary.entries] == ["e1", "e2"]
    assert reopened == persisted
    assert src.read_bytes() == raw


def _hook_before_commit(monkeypatch, action):
    real = upgrade._write_verified_file

    def wrapped(path, data):
        result = real(path, data)
        if path.name == upgrade.UPGRADE_RECEIPT_FILE:
            action()
        return result

    monkeypatch.setattr(upgrade, "_write_verified_file", wrapped)


def test_R08_background_change_before_commit_is_rejected(tmp_path, monkeypatch):
    root = tmp_path / "models"
    cfg = tmp_path / "dev.json"
    cfg.write_bytes((FIXTURES / "demo_device.json").read_bytes())
    src = _v1_source(root)
    store = ModelStore(root, cfg)
    preview = store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="t1")
    _hook_before_commit(monkeypatch, lambda: (src / "backgrounds" / "bg.png").write_bytes(_png("red")))
    with pytest.raises(TopologyError) as rejected:
        store.apply_upgrade(preview.binding, preview.preview_sha256)
    assert "REVISION_CONFLICT" in codes(rejected.value.issues)
    assert not (root / "t1").exists() and not list(root.glob(".upgrade-stage-*"))


def test_R08_device_appearing_before_commit_is_config_changed(tmp_path, monkeypatch):
    root = tmp_path / "models"
    cfg = tmp_path / "dev.json"  # absent during preview
    rel_dir = root / "relsrc" / "releases"
    rel_dir.mkdir(parents=True)
    rel = json.loads((FIXTURES / "demo_release.json").read_bytes())
    rel["model_id"] = "relsrc"
    (rel_dir / "4.json").write_text(json.dumps(rel, ensure_ascii=False), encoding="utf-8")
    store = ModelStore(root, cfg)
    preview = store.preview_upgrade(source_model_id="relsrc", source_kind="release", source_revision=4,
                                    target_model_id="t2")
    assert preview.binding.observed_device_sha256 is None
    _hook_before_commit(monkeypatch, lambda: cfg.write_bytes((FIXTURES / "demo_device.json").read_bytes()))
    with pytest.raises(TopologyError) as rejected:
        store.apply_upgrade(preview.binding, preview.preview_sha256)
    assert "CONFIG_CHANGED" in codes(rejected.value.issues)
    assert not (root / "t2").exists()


def test_R08_retry_against_incomparable_target_reports_target_invalid(tmp_path):
    root = tmp_path / "models"
    cfg = tmp_path / "dev.json"
    cfg.write_bytes((FIXTURES / "demo_device.json").read_bytes())
    _v1_source(root, with_background=False)
    store = ModelStore(root, cfg)
    preview = store.preview_upgrade(source_model_id="src1", source_kind="draft", source_revision=4, target_model_id="t3")
    first = store.apply_upgrade(preview.binding, preview.preview_sha256)
    assert first.current_revision == 1
    target = root / "t3" / "draft.json"
    data = json.loads(target.read_bytes())
    data["device_index"][0]["rb_index"] = "forged-target-index"
    target.write_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    retry = ModelStore(root, cfg).apply_upgrade(preview.binding, preview.preview_sha256)
    assert retry.current_revision is None
    assert retry.initial_revision == 1 and retry.initial_draft_sha256 == first.initial_draft_sha256
    assert "TARGET_DRAFT_INVALID" in codes(retry.issues)


# ---------------------------------------------------------------------------
# R09 + Ruling 1: 1.0 attachment writes and request contract over HTTP
# ---------------------------------------------------------------------------

def test_R09_ruling1_v1_background_upload_and_strict_request_contract(tmp_path):
    root = tmp_path / "models"
    cfg = tmp_path / "dev.json"
    cfg.write_bytes((FIXTURES / "demo_device.json").read_bytes())
    dev_sha = load_device_index(cfg).sha256
    demo = root / "demo"
    demo.mkdir(parents=True)
    (demo / "draft.json").write_bytes((FIXTURES / "demo_draft.json").read_bytes())
    (demo / "revision.counter").write_bytes(b"4\n")
    v2 = V2Builder("v2m", (FIXTURES / "demo_device.json").read_bytes()).add_section("sec", "other")
    v2.add_node("n", kind="transfer", process_section_id="sec", confirmed=False)
    write_v2_model(root, cfg, v2.build())
    before = dir_digest_map(demo)

    with http_editor(root, cfg) as req:
        st, body = req("POST", "/api/backgrounds", _png("red"), params={"model_id": "demo"},
                       headers={"Content-Type": "image/png"})
        assert st == 409 and body["issues"][0]["code"] == "MODEL_READ_ONLY"
        assert dir_digest_map(demo) == before

        base = {"model_id": "demo", "expected_revision": 4, "expected_device_sha256": dev_sha}
        st, body = req("PUT", "/api/model", base)
        assert st == 409 and body["issues"][0]["code"] == "MODEL_READ_ONLY"
        for payload in (base | {"confirm": {"bad": ["x"]}}, base | {"confirm_keys": None}):
            st, body = req("PUT", "/api/model", payload)
            assert st == 422 and body["issues"][0]["code"] == "FORMAT_INVALID", (payload, body)
        st, body = req("PUT", "/api/model", {"model_id": "v2m", "expected_revision": 1,
                                             "expected_device_sha256": dev_sha, "confirm": None})
        assert st == 422 and body["issues"][0]["code"] == "FORMAT_INVALID", body
        assert dir_digest_map(demo) == before

        st, schema = req("GET", "/openapi.json")
        assert st == 200
        shapes = schema["components"]["schemas"]
        edit_props = shapes["EditModel"]["properties"]
        save_props = shapes["SaveModel"]["properties"]
        for props in (edit_props, save_props):
            wc = json.dumps(props["working_copy"])
            assert "#/components/schemas/DraftV2" in wc and "#/components/schemas/Draft\"" in wc
            for field in ("confirm_keys", "withdraw_keys"):
                text = json.dumps(props[field])
                assert "PlainObjectKey" in text and "PurposePermissionKey" in text and "VersionedObjectKey" in text
        assert "#/components/schemas/Confirm" in json.dumps(save_props["confirm"])
        assert "confirm" not in edit_props


# ---------------------------------------------------------------------------
# R10: binding-exempt delivery roles need a formal off-line station and business role
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("locator,ok", [
    ("25IS010 出环标签 RFID", False),
    ("25IS110 正式下线口", False),
    ("K1IS225 正式下线口", False),
    ("09IS360 正式下线口", False),
    ("32IS130 正式下线事件 event_id: EVT-130", False),
    ("下线口", False),
    ("交付测点", False),
    ("交付测点 RFID station event", False),
    ("正式下线事件 event_id: EVT-135", True),
    ("event_id: DELIVERY_EVENT-01", False),
    ("K1IS135 not an offline delivery_point", False),
    ("K1IS135 不是正式下线口", False),
    ("K1IS135 交付测点待确认", False),
    ("K1IS135 RFID", False),
    ("K1IS135 下线延续 RFID", False),
    ("K1IS135 正式下线口 RFID delivery_point 事件", True),
    ("K2IS075 正式下线口", True),
    ("K3IS140 正式下线口", True),
    ("1J440RB 正式下线口", True),
])
def test_R10_delivery_point_evidence_requires_formal_offline_role(locator, ok):
    dev = make_device_config([{"tag": "X", "process_area": "AREA-X"}])
    b = (
        V2Builder("deliv", dev)
        .add_section("sec", "other")
        .add_node("del_rfid", kind="boundary", binding_status="not_required", note="正式下线口", process_section_id="sec")
        .add_role("r_del", "delivery_point", "del_rfid", mapping_ids=[], evidence_list=[ev(locator, source="E3站点目录")])
    )
    b.select_all_confirmed()
    v = validate_model(b.doc)
    if ok:
        assert v.can_publish, v.issues
    else:
        assert not v.can_publish
        assert any(i.code == "REVIEW_REQUIRED" and i.reason == "delivery_point_evidence_insufficient"
                   for i in v.issues), v.issues
        assert_all_four_permits_empty(v)


# ---------------------------------------------------------------------------
# Supplemental verification items
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("field", ["owner", "effective_from"])
def test_S1_missing_owner_or_effective_date_reports_review_required(field):
    b = line_builder()
    next(n for n in b.doc["nodes"] if n["node_id"] == "sand2")[field] = None
    v = validate_model(b.doc)
    assert not v.can_publish
    on_node = [i for i in v.issues if i.object_id == "sand2"]
    assert "REVIEW_REQUIRED" in codes(on_node), on_node
    assert codes(on_node) & {"EVIDENCE_MISSING", "CONTEXT_MISMATCH"}, on_node
    assert_all_four_permits_empty(v)


def test_S2_upstream_purpose_omitted_only_from_scope_is_scope_open():
    b = line_builder()
    b.doc["scope"]["purpose_keys"] = [pk for pk in b.doc["scope"]["purpose_keys"]
                                      if not (pk["edge_id"] == "e1_sort" and pk["purpose"] == "production")]
    v = validate_model(b.doc)
    assert not v.can_publish
    assert "SCOPE_OPEN" in codes(v.issues), v.issues
    assert "BASELINE_CONFLICT" not in codes(v.issues), v.issues
    assert_all_four_permits_empty(v)


def test_S3_pvc_d_formal_publish_and_independent_replay(tmp_path):
    store, root, cfg, dev_sha = _store(tmp_path, PVC_DEV)
    write_v2_model(root, cfg, pvc_d_builder(cap_exit_evidence=True).build())
    rel = store.publish("pvc-d", 1, expected_device_sha256=dev_sha)
    cfg.unlink()
    replayed = ModelStore(root, cfg).load_release("pvc-d", 1)
    assert replayed == rel
    views = {pv.view: pv for pv in replayed.freeze.permits}
    for purpose in ("production", "storage", "transit"):
        assert "e_in" not in views[purpose].edge_ids
    assert {s.storage_exit_status for s in views["storage"].storage_exits} == {"confirmed"}


def test_S4_hard_deleted_catalog_code_keeps_rule_and_flags_source_missing(tmp_path):
    # Case 1: New catalog version cat_bt v2 hard-deletes 'MPV' while r_deny_bt v1 pins cat_bt v1 coverage.
    b = line_builder(deny_rule=True)
    b.add_set_rule("r_allow_bt", 1, "body_type", "allow_list", codes=["MPV"])
    b.select_all_confirmed()

    refreshed = deepcopy(b.doc)
    refreshed["catalogs"].append({
        **deepcopy(refreshed["catalogs"][0]),
        "version": 2,
        "review_status": "draft",
        "items": [it for it in refreshed["catalogs"][0]["items"] if it["code"] != "MPV"],
    })
    v = validate_model(refreshed)
    flagged = [i for i in v.issues if i.code == "SOURCE_CODE_MISSING" and i.severity == "review"]
    assert {i.object_id for i in flagged} == {"r_deny_bt", "r_allow_bt"}, v.issues
    assert {i.reason for i in flagged} == {"catalog_source_code_deleted"}, flagged
    deny_rule = next(r for r in v.model.rules if r.rule_id == "r_deny_bt")
    allow_rule = next(r for r in v.model.rules if r.rule_id == "r_allow_bt")
    assert deny_rule.definition.codes == ["SUV", "MPV"] and "MPV" in deny_rule.definition.coverage.codes
    assert allow_rule.definition.codes == ["MPV"]

    # Case 2: Saving cat_bt v2 deleting 'MPV' preserves rule values and surfaces SOURCE_CODE_MISSING.
    store, root, cfg, dev_sha = _store(tmp_path)
    write_v2_model(root, cfg, b.build())
    edit = store.open_draft("lines").working_copy
    cat_v1 = next(c for c in edit.catalogs if c.catalog_id == "cat_bt" and c.version == 1)
    edit.catalogs.append(cat_v1.model_copy(update={
        "version": 2,
        "review_status": "draft",
        "items": [it for it in cat_v1.items if it.code != "MPV"],
    }))
    saved = store.save_draft("lines", edit, expected_revision=1, expected_device_sha256=dev_sha)
    assert any(i.code == "SOURCE_CODE_MISSING" and i.reason == "catalog_source_code_deleted" for i in saved.issues)
    kept_deny = next(r for r in saved.working_copy.rules if r.rule_id == "r_deny_bt")
    kept_allow = next(r for r in saved.working_copy.rules if r.rule_id == "r_allow_bt")
    assert kept_deny.definition.codes == ["SUV", "MPV"] and kept_allow.definition.codes == ["MPV"]

    # Case 3: Hard-deleting 'MPV' directly from cat_bt v1 when ONLY an allow_list rule (no coverage) uses it
    # still saves, keeps rule codes, and reports SOURCE_CODE_MISSING; while breaking a pinned coverage version
    # is rejected as FORMAT_INVALID per §2.2.
    b_allow = line_builder(deny_rule=False)
    b_allow.add_catalog("cat_bt", 1, "body_type", [
        {"code": c, "label": c, "source_kind": "source", "source_missing": False} for c in ("SUV", "MPV")
    ])
    b_allow.add_set_rule("r_allow_only", 1, "body_type", "allow_list", codes=["MPV"])
    b_allow.select_all_confirmed()
    b_allow.doc["catalogs"][0]["items"] = [it for it in b_allow.doc["catalogs"][0]["items"] if it["code"] != "MPV"]
    v_allow = validate_model(b_allow.doc)
    assert any(i.code == "SOURCE_CODE_MISSING" and i.reason == "catalog_source_code_deleted"
               and i.object_id == "r_allow_only" for i in v_allow.issues), v_allow.issues
    assert next(r for r in v_allow.model.rules if r.rule_id == "r_allow_only").definition.codes == ["MPV"]

    broken_cov = deepcopy(b.doc)
    broken_cov["catalogs"][0]["items"] = [it for it in broken_cov["catalogs"][0]["items"] if it["code"] != "MPV"]
    v_broken = validate_model(broken_cov)
    assert any(i.code == "FORMAT_INVALID" and i.reason == "coverage_code_missing_from_catalog"
               for i in v_broken.issues), v_broken.issues
