"""E1.1–E1.7, using only synthetic equipment and process models."""

import json
import multiprocessing
import os
from importlib.resources import files
from pathlib import Path

import pytest

from psis.cache_query.config import load_area_points
from psis.topology import (
    DeviceKey, ModelStore, TopologyError, build_graph, compare_devices, document_schema,
    encode_document, load_device_index, parse_document, resolve_mappings, validate_model,
)
from psis.topology import storage
from psis.topology.model import Background, Edge, ExcludedKey, Group, Mapping


FIXTURES = Path(__file__).parent / "fixtures" / "topology"
LABEL = "DEMO 缓存区"
A, B, C = (DeviceKey(plc="DEMO", tag=tag) for tag in "ABC")
DEMO_DIGEST = "7f58613365a05bd251364463c8e3ebfc2c11bcb7deeabb8f12612a0097c8095e"


def config_bytes(*rows):
    return json.dumps({"config": {"DEMO": rows}}, ensure_ascii=False).encode("utf-8")


def row(tag, label=LABEL, **extra):
    return {"tag": tag, "process_area": label, **extra}


def codes(items):
    return {item.code for item in items}


def draft_fixture():
    return parse_document((FIXTURES / "demo_draft.json").read_bytes())


def write_model(root, model):
    directory = ModelStore(root, FIXTURES / "demo_device.json").model_directory(model.model_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "draft.json").write_bytes(encode_document(model))
    (directory / "revision.counter").write_text(str(model.revision), encoding="ascii")
    return directory


@pytest.fixture
def demo(tmp_path):
    config = tmp_path / "device.json"
    config.write_bytes((FIXTURES / "demo_device.json").read_bytes())
    root = tmp_path / "models"
    directory = write_model(root, draft_fixture())
    return ModelStore(root, config), config, directory


def save(store, draft, digest=DEMO_DIGEST, **options):
    return store.save_draft(draft.model_id, draft, expected_revision=draft.revision,
                            expected_device_sha256=digest, **options)


def mapping(draft, mid, *, node="b", label=LABEL, selected=None):
    return Mapping.model_validate({
        **draft.mappings[0].model_dump(), "mapping_id": mid, "node_id": node,
        "process_area": label, "review_status": "draft",
        "mode": "all" if selected is None else "selected", "selected_keys": selected or [],
    })


def test_T01_device_index_matches_existing_loader():
    path = FIXTURES.parent / "deviceConfig_sample.json"
    snapshot = load_device_index(path)
    for label, expected in (("DEMO面漆储存线", 5), (LABEL, 2)):
        points = load_area_points(path, label)
        assert len(points) == expected
        assert snapshot.keys_for(label) == tuple(DeviceKey(plc=p.plc, tag=p.tag) for p in points)
        assert [(entry.plc, entry.tag, entry.rb_index) for entry in snapshot.rows
                if entry.process_area == label] == [(p.plc, p.tag, p.rb_index) for p in points]
    assert len({key.plc for key in snapshot.keys_for("DEMO面漆储存线")}) == 2
    assert snapshot.keys_for("DEMO缓存区") is None
    assert load_area_points(path, "DEMO缓存区") == []


def test_T02_editor_collects_errors_cli_only_checks_selected_keys(tmp_path):
    path = tmp_path / "config.json"
    rows = [row("A", RBindex="first"), row("B", plc=""),
            row("A", RBindex="second"), row("Z", None), row("X", "bad", plc=" "),
            row("Y", "bad", plc=None), row("Q", "bad", plc=False), row(7, "bad"),
            row("", "bad")]
    path.write_bytes(config_bytes(*rows))
    assert [(p.plc, p.tag, p.rb_index) for p in load_area_points(path, LABEL)] == [
        ("DEMO", "A", "first"), ("DEMO", "B", ""),
    ]
    with pytest.raises(TopologyError) as error:
        load_device_index(path)
    assert {item.path for item in error.value.issues if item.code == "KEY_SHAPE"} == {
        "/config/DEMO/4/plc", "/config/DEMO/5/plc", "/config/DEMO/6/plc",
        "/config/DEMO/7/tag", "/config/DEMO/8/tag",
    }
    assert "/config/DEMO/3/process_area" in {item.path for item in error.value.issues}
    duplicate = next(item for item in error.value.issues if item.code == "DUPLICATE_SOURCE_ROW")
    assert duplicate.source_paths == ["/config/DEMO/0", "/config/DEMO/2"]
    assert load_device_index(config_bytes(*rows[:3])).rows[0].rb_index == "first"


def test_T03_demo_roundtrip_layout_and_release(demo):
    store, _, _ = demo
    opened = store.open_draft("demo")
    draft = opened.working_copy
    assert opened.revision == 4 and opened.device_sha256 == DEMO_DIGEST
    physical = build_graph(draft, "physical")
    assert physical.graph.number_of_nodes() == physical.graph.number_of_edges() == 2
    assert physical.adjacent("b", "out").node_ids == ("t",)
    assert tuple(edge.edge_id for edge in physical.adjacent("b", "out").edges) == ("e1", "e2")
    assert build_graph(draft, "permitted").edge("e1").to_id == "t"
    release = store.publish("demo", 4, expected_device_sha256=DEMO_DIGEST)
    assert release.mappings[0].resolved_keys == [A, B]
    assert codes(release.checklist.issues) == {"ROUTE_CONDITIONAL"}
    assert release.checklist.excluded == release.checklist.unassigned_keys == []
    assert store.load_release("demo", 4) == release
    example = parse_document((FIXTURES / "demo_release.json").read_bytes())
    assert validate_model(example, operation="replay").can_publish
    assert release.model_copy(update={"published_at": example.published_at}) == example

    draft.nodes[0].name = "新展示名"
    draft.groups.append(Group(group_id="outer", name="外层", parent_group_id=None))
    draft.groups[0].parent_group_id = "outer"
    draft.nodes[0].group_id = "outer"
    draft.layout.groups["b"].collapsed = True
    draft.layout.nodes["b"].x = 999
    draft.layout.background = Background(path="not_here.svg", x=0, y=1, visible=True, scale=1)
    state = save(store, draft)
    assert state.revision == 5 and "BACKGROUND_MISSING" in codes(state.issues)
    reopened = store.open_draft("demo").working_copy
    assert reopened.layout == draft.layout
    assert {n.node_id for n in reopened.nodes} == {"b", "t"}
    assert {n.review_status for n in reopened.nodes} == {"confirmed"}
    assert build_graph(reopened, "physical").edge("e2").from_id == "b"
    assert resolve_mappings(reopened, load_device_index(store.device_config)).mapping_keys == {"m": (A, B)}


def test_T04_buffer_counts_with_independent_hub():
    counts = {1: 98, 2: 99, 3: 97}
    rows = [row(f"L{line}-{index}", f"buffer-{line}")
            for line, size in counts.items() for index in range(size)]
    draft = draft_fixture()
    draft.nodes = [draft.nodes[0].model_copy(update={"node_id": f"b{line}"}) for line in counts]
    draft.mappings = [mapping(draft, f"m{line}", node=f"b{line}", label=f"buffer-{line}")
                      for line in counts]
    draft.mappings = [entry.model_copy(update={"selected_keys": []}) for entry in draft.mappings]
    hub = draft.nodes[0].model_copy(update={"node_id": "hub", "kind": "transfer"})
    draft.nodes.append(hub)
    draft.mappings.append(mapping(draft, "hub", node="hub", label="hub"))
    rows.append(row("hub-1", "hub"))
    result = resolve_mappings(draft, load_device_index(config_bytes(*rows)))
    assert result.node_point_counts == {"b1": 98, "b2": 99, "b3": 97, "hub": 1}
    assert "capacity" not in draft.nodes[2].model_dump()
    rows.pop(0)
    rows.append(row("L2-extra", "buffer-2"))
    assert resolve_mappings(draft, load_device_index(config_bytes(*rows))).node_point_counts == {
        "b1": 97, "b2": 100, "b3": 97, "hub": 1,
    }


def test_T05_mapping_merge_split_overlap_alias_and_exclusion(demo):
    store, config, _ = demo
    source_bytes = config_bytes(row("A"), row("B"), row("A", "other"), row("C", "other"), row("Z", "ignore"))
    config.write_bytes(source_bytes)
    snapshot = load_device_index(config)
    original = store.open_draft("demo").working_copy
    original.scope.purpose = "candidate"
    original.scope.node_ids = original.scope.edge_ids = original.scope.mapping_ids = []
    original.mappings[0] = mapping(original, "m", selected=[A, B])
    original.mappings.append(mapping(original, "m2", label="other", selected=[C]))
    original.excluded_keys = [ExcludedKey(plc="DEMO", tag="Z", reason="Outside scope")]
    good = validate_model(original, snapshot)
    assert good.can_publish
    assert good.resolution.node_keys["b"] == (A, B, C)
    assert good.resolution.unassigned_keys == ()
    assert good.resolution.excluded_keys[0].tag == "Z"
    assert snapshot.labels_for(A) == (LABEL, "other")
    assert snapshot.key_count == len(good.resolution.key_owners) + len(good.resolution.excluded_keys)
    confirmed_evidence = original.mappings[0].evidence[0]
    confirmed_evidence.locator = "A belongs to DEMO cache; other supplies C only"

    actual = original.nodes[0].model_copy(update={"node_id": "split", "review_status": "draft"})
    original.nodes.append(actual)
    original.mappings[0].selected_keys = [A]
    original.mappings.append(mapping(original, "m3", node="split", selected=[B]))
    assert validate_model(original, snapshot).resolution.node_keys["split"] == (B,)
    for node_id in ("split", "b"):
        original.mappings[-1].node_id = node_id
        original.mappings[-1].selected_keys = [A]
        check = validate_model(original, snapshot)
        overlap = next(i for i in check.issues if i.code == "KEY_OVERLAP")
        assert overlap.related_ids == ["m", "m3"] and len(overlap.source_paths) == 2
        assert not check.can_publish
    original.mappings[-1].selected_keys = []
    assert not validate_model(original, snapshot).can_save
    original.mappings[-1].selected_keys = [B]
    original.excluded_keys.append(ExcludedKey(plc=A.plc, tag=A.tag, reason="Conflicting exclusion"))
    saved = save(store, original, snapshot.sha256)
    assert "EXCLUSION_CONFLICT" in codes(saved.issues)
    with pytest.raises(TopologyError):
        store.publish("demo", saved.revision, expected_device_sha256=snapshot.sha256)
    assert config.read_bytes() == source_bytes


def test_T06_parallel_edges_cycle_and_bad_structure(demo):
    store, _, directory = demo
    draft = store.open_draft("demo").working_copy
    new_edge = Edge.model_validate({
        **draft.edges[0].model_dump(), "edge_id": "return", "from_id": "t",
        "to_id": "b", "kind": "rework", "route_status": "unknown",
    })
    draft.edges.append(new_edge)
    draft.edges.pop(1)
    draft.scope.edge_ids = ["e1"]
    saved = save(store, draft)
    reopened = store.open_draft("demo").working_copy
    graph = build_graph(reopened, "physical")
    assert graph.adjacent("b", "in").node_ids == ("t",)
    assert graph.adjacent("b", "out").node_ids == ("t",)
    assert graph.edge("return").review_status == "draft"
    with pytest.raises(KeyError):
        graph.edge("e2")
    with pytest.raises(KeyError):
        graph.adjacent("missing", "out")
    before = (directory / "draft.json").read_bytes()
    for expected, mutate in (
        ("ID_DUPLICATE", lambda d: setattr(d.edges[1], "edge_id", "e1")),
        ("REF_MISSING", lambda d: setattr(d.edges[1], "to_id", "missing")),
        ("GROUP_CYCLE", lambda d: setattr(d.groups[0], "parent_group_id", "b")),
    ):
        bad = saved.working_copy.model_copy(deep=True)
        mutate(bad)
        with pytest.raises(TopologyError) as rejected:
            save(store, bad)
        assert expected in codes(rejected.value.issues)
        assert (directory / "draft.json").read_bytes() == before


def topcoat():
    return parse_document((FIXTURES / "topcoat_draft.json").read_bytes())


@pytest.mark.parametrize("permit", ["allowed", "unknown", "blocked", "conditional"])
def test_T07_permission_status_and_review_preconditions(permit):
    model = draft_fixture()
    model.edges[0].route_status = permit
    assert list(build_graph(model, "permitted").graph.edges(keys=True)) == (
        [("b", "t", "e1")] if permit == "allowed" else []
    )
    for field, value, expected in (
        ("review_status", "draft", "REVIEW_REQUIRED"),
        ("evidence", [], "EVIDENCE_MISSING"),
        ("context", "different", "CONTEXT_MISMATCH"),
        ("effective_from", "2026-12-13", "CONTEXT_MISMATCH"),
    ):
        broken = model.model_copy(deep=True)
        setattr(broken.nodes[0], field, value)
        assert build_graph(broken, "permitted").graph.number_of_nodes() == 0
        assert expected in codes(validate_model(broken).issues)
    model.scope.purpose = "candidate"
    model.scope.node_ids, model.scope.edge_ids, model.scope.mapping_ids = [], [], []
    projection = build_graph(model, "permitted")
    assert not projection.graph.edges
    assert set(projection.exclusions.values()) == {"candidate"}


def test_T07_topcoat_independent_baseline_faults(tmp_path):
    model = topcoat()
    source = FIXTURES / "topcoat_device.json"
    store = ModelStore(tmp_path, source)
    state = load_device_index(source)
    assert model.device_sha256 == state.sha256 and tuple(model.device_index) == state.rows
    write_model(tmp_path, model)
    published = store.publish(model.model_id, model.revision, expected_device_sha256=state.sha256)
    assert len(published.mappings) == 3
    assert model.baseline.pre_start_ids == ["prep1", "prep2", "prep3"]
    assert model.baseline.spray_ids == ["spray1", "spray2", "spray3"]
    assert model.baseline.stopped_spray_ids == ["spray3"]
    assert set(model.baseline.conditional_edge_ids) == {
        "buffer1hub", "buffer2hub", "buffer3hub", "hub1out", "hub2out", "hub3out",
    }
    allowed = build_graph(model, "permitted")
    assert [edge.edge_id for edge in allowed.adjacent("buffer3", "out").edges] == ["direct3"]
    assert not allowed.adjacent("spray3", "in").node_ids
    assert not allowed.adjacent("hub", "out").node_ids
    actual = build_graph(model, "physical")
    assert set(actual.adjacent("hub", "in").node_ids) == {"buffer1", "buffer2", "buffer3"}
    assert set(actual.adjacent("hub", "out").node_ids) == {"handover1", "handover2", "handover3"}
    assert actual.edge("return").to_id == "buffer3"
    assert {edge.edge_id for edge in actual.adjacent("buffer3", "out").edges} == {
        "buffer3hub", "conditional-parallel", "direct3",
    }
    for edge_id, witness in (
        ("cross", ["prep1", "spray2", "sort1in", "cross", "spray2in"]),
        ("spray3in", ["spray3"]),
        ("buffer2hub", []),
    ):
        bad = model.model_copy(deep=True)
        next(edge for edge in bad.edges if edge.edge_id == edge_id).route_status = "allowed"
        checked = validate_model(bad, operation="publish")
        conflict = next(entry for entry in checked.issues if entry.code == "BASELINE_CONFLICT")
        assert conflict.related_ids == witness
        assert not checked.can_publish
        assert build_graph(bad, "permitted").graph.number_of_nodes() == 0
        assert build_graph(bad, "physical").graph.number_of_edges() == actual.graph.number_of_edges()


def test_T07_changing_independent_baseline_cannot_confirm_same_save(tmp_path):
    model = topcoat()
    store = ModelStore(tmp_path, FIXTURES / "topcoat_device.json")
    write_model(tmp_path, model)
    edited = store.open_draft(model.model_id).working_copy
    edited.baseline.stopped_spray_ids.clear()
    next(edge for edge in edited.edges if edge.edge_id == "spray3in").route_status = "allowed"
    result = save(store, edited, model.device_sha256, confirm={"edge": ["spray3in"]})
    assert result.working_copy.scope.purpose == "candidate"
    assert "REVIEW_REQUIRED" in codes(result.issues)
    assert build_graph(result.working_copy, "permitted").graph.number_of_edges() == 0


def _collaborator(action, root, config, ready, start, results):
    store = ModelStore(root, config)
    try:
        state = store.open_draft("demo")
        ready.put(None)
        if not start.wait(15):
            results.put("start timeout")
            return
        if action == "save":
            save(store, state.working_copy, state.device_sha256)
        else:
            store.publish("demo", state.revision, expected_device_sha256=state.device_sha256)
        results.put("success")
    except TopologyError as exc:
        results.put(exc.issues[0].code)


def race(action, store):
    ctx = multiprocessing.get_context("spawn")
    ready, results, start = ctx.Queue(), ctx.Queue(), ctx.Event()
    writers = [ctx.Process(target=_collaborator,
                           args=(action, store.root, store.device_config, ready, start, results))
               for _ in range(2)]
    try:
        for writer in writers:
            writer.start()
        for _ in writers:
            ready.get(timeout=20)
        start.set()
        return sorted(results.get(timeout=20) for _ in writers)
    finally:
        for writer in writers:
            writer.join(timeout=5)
            if writer.is_alive():
                writer.terminate()
                writer.join(timeout=5)


def test_T08_concurrent_save_has_one_winner(demo):
    store, _, _ = demo
    assert race("save", store) == ["REVISION_CONFLICT", "success"]
    assert store.open_draft("demo").revision == 5


def test_T08_fresh_expected_revision_cannot_authorize_a_stale_working_copy(demo):
    store, config, directory = demo
    stale = store.open_draft("demo").working_copy
    current = save(store, stale.model_copy(update={"name": "Newer edit"}))
    assert current.revision == 5
    tracked = [directory / "draft.json", directory / "previous.json",
               directory / "revision.counter", config]
    before = {path: path.read_bytes() for path in tracked}
    checked = validate_model(stale, operation="save", original=current.working_copy)
    assert not checked.can_save and codes(checked.issues) == {"REVISION_CONFLICT"}
    stale.name = "Stale edit"
    with pytest.raises(TopologyError) as rejected:
        store.save_draft("demo", stale, expected_revision=current.revision,
                         expected_device_sha256=current.device_sha256)
    assert codes(rejected.value.issues) == {"REVISION_CONFLICT"}
    assert rejected.value.details == {"expected_revision": 4, "current_revision": 5}
    assert {path: path.read_bytes() for path in tracked} == before


@pytest.mark.parametrize("failed_step", ["stage", "replace"])
def test_T08_fault_leaves_intact_draft_and_skips_allocated_number(demo, monkeypatch, failed_step):
    store, _, directory = demo
    original = (directory / "draft.json").read_bytes()
    draft = store.open_draft("demo").working_copy
    draft.name = "edited"
    real_temp = storage.NamedTemporaryFile
    real_replace = storage.os.replace

    def failing_stage(*args, **kwargs):
        if (directory / "revision.counter").read_text(encoding="ascii").strip() == "5":
            raise OSError("simulated temp creation failure")
        return real_temp(*args, **kwargs)

    def failing_replace(source, dest):
        if dest.name == "draft.json":
            raise OSError("simulated draft swap interruption")
        return real_replace(source, dest)

    with monkeypatch.context() as patch:
        if failed_step == "stage":
            patch.setattr(storage, "NamedTemporaryFile", failing_stage)
        else:
            patch.setattr(storage.os, "replace", failing_replace)
        with pytest.raises(TopologyError) as rejected:
            save(store, draft)
        assert codes(rejected.value.issues) == {"IO_FAILED"}
    assert (directory / "draft.json").read_bytes() == original
    assert (directory / "revision.counter").read_text(encoding="ascii").strip() == "5"
    assert save(store, draft).revision == 6


def test_T08_two_recoveries_same_backup_and_counter_protection(demo):
    store, _, directory = demo
    session_four = store.open_draft("demo").working_copy
    session_five = save(store, session_four).working_copy
    previous = (directory / "previous.json").read_bytes()
    archive_contents = set()
    for expected_revision in (6, 7):
        corrupt = f"invalid {expected_revision}".encode("ascii")
        archive_contents.add(corrupt)
        (directory / "draft.json").write_bytes(corrupt)
        preview = store.preview_recovery("demo")
        assert preview.backup.revision == 4
        restored = store.restore_draft("demo", preview)
        assert restored.revision == expected_revision
        assert (directory / "previous.json").read_bytes() == previous
        assert {path.read_bytes() for path in (directory / "damaged").glob("*.json")} == archive_contents
        with pytest.raises(TopologyError) as rejected:
            save(store, session_five)
        assert codes(rejected.value.issues) == {"REVISION_CONFLICT"}

    counter = directory / "revision.counter"
    for invalid in (None, b"broken", b"5"):
        if invalid is None:
            counter.unlink()
        else:
            counter.write_bytes(invalid)
        current = store.open_draft("demo").working_copy
        assert current.revision == 7
        with pytest.raises(TopologyError) as rejected:
            save(store, current)
        assert codes(rejected.value.issues) == {"BASELINE_MISSING"}


def test_T08_creation_retry_and_stale_recovery_token(demo, tmp_path, monkeypatch):
    store, _, directory = demo
    created = ModelStore(tmp_path / "new", store.device_config)
    real_replace = storage.os.replace

    def fail_once(source, dest):
        if dest.name == "draft.json":
            raise OSError("first draft did not land")
        return real_replace(source, dest)

    params = {"context": "demo", "as_of": "2026-12-12", "expected_device_sha256": DEMO_DIGEST}
    assert created.create_draft("normal", "Normal save", **params).revision == 1
    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "replace", fail_once)
        with pytest.raises(TopologyError):
            created.create_draft("new", "First save", **params)
    assert created.create_draft("new", "First save", **params).revision == 2
    with pytest.raises(TopologyError):
        created.create_draft("new", "Duplicate", **params)

    save(store, store.open_draft("demo").working_copy)
    (directory / "draft.json").write_bytes(b"damaged version one")
    recovery = store.preview_recovery("demo")
    (directory / "draft.json").write_bytes(b"damaged version two")
    with pytest.raises(TopologyError) as rejected:
        store.restore_draft("demo", recovery)
    assert codes(rejected.value.issues) == {"REVISION_CONFLICT"}


@pytest.mark.parametrize("reserved", ["previous.json", "draft.json", "revision.counter",
                                      ".write.lock", "releases/4.json", f"damaged/{'0' * 64}.json"])
def test_T08_model_store_never_writes_a_device_source_under_a_reserved_name(demo, reserved):
    store, config, directory = demo
    device_bytes = config.read_bytes()
    reserved_path = directory / reserved
    reserved_path.parent.mkdir(parents=True, exist_ok=True)
    reserved_path.write_bytes(device_bytes)
    before = {path: path.read_bytes() for path in directory.rglob("*") if path.is_file()}
    overlapping = ModelStore(store.root, reserved_path)
    with pytest.raises(TopologyError) as rejected:
        save(overlapping, draft_fixture())
    assert codes(rejected.value.issues) == {"PATH_INVALID"}
    assert {path: path.read_bytes() for path in directory.rglob("*") if path.is_file()} == before
    assert reserved_path.read_bytes() == device_bytes


def test_T08_detects_config_alias_and_allows_regular_config_next_to_draft(demo):
    store, config, directory = demo
    source = directory / "local-device.json"
    source.write_bytes(config.read_bytes())
    aliased_store = ModelStore(store.root, source)
    assert save(aliased_store, draft_fixture()).revision == 5
    backup = directory / "previous.json"
    backup.unlink()
    os.link(source, backup)
    stored = (directory / "draft.json").read_bytes()
    with pytest.raises(TopologyError) as rejected:
        save(aliased_store, draft_fixture().model_copy(update={"revision": 5}))
    assert codes(rejected.value.issues) == {"PATH_INVALID"}
    assert source.read_bytes() == config.read_bytes()
    assert (directory / "draft.json").read_bytes() == stored
    assert (directory / "revision.counter").read_text(encoding="ascii").strip() == "5"


@pytest.mark.parametrize("confirm, code", [
    ({"node": "bt"}, "FORMAT_INVALID"),
    ({"node": b"bt"}, "FORMAT_INVALID"),
    (["b", "t"], "FORMAT_INVALID"),
    ({"node": "b", "mapping": ["m"]}, "FORMAT_INVALID"),
    ({"node": None}, "FORMAT_INVALID"),
    ({"node": [7]}, "FORMAT_INVALID"),
    ({"node": [" "]}, "FORMAT_INVALID"),
    ({"node": ["unknown"]}, "REF_MISSING"),
    ({"other": ["b"]}, "FORMAT_INVALID"),
])
def test_T09_confirmation_is_a_typed_collection_of_stable_ids(demo, confirm, code):
    store, _, directory = demo
    original = (directory / "draft.json").read_bytes()
    with pytest.raises(TopologyError) as rejected:
        save(store, draft_fixture(), confirm=confirm)
    assert code in codes(rejected.value.issues)
    assert (directory / "draft.json").read_bytes() == original
    assert (directory / "revision.counter").read_text(encoding="ascii").strip() == "4"


def test_T09_revoking_mapping_review_retracts_dependent_scope_only(demo):
    store, config, _ = demo
    draft = store.open_draft("demo").working_copy
    draft.mappings[0].review_status = "draft"
    validated = validate_model(draft, operation="save", original=draft_fixture())
    saved = save(store, draft)
    assert validated.model.scope == saved.working_copy.scope
    assert saved.working_copy.nodes[0].review_status == "draft"
    assert saved.comparison.affected_ids == {"mapping": ("m",), "node": ("b",), "edge": ("e1", "e2")}
    permitted = build_graph(store.open_draft("demo").working_copy, "permitted")
    assert list(permitted.graph.nodes) == ["t"] and not permitted.graph.edges
    assert "SCOPE_OPEN" not in codes(saved.issues)
    assert store.publish("demo", saved.revision,
                         expected_device_sha256=load_device_index(config).sha256).scope.node_ids == ["t"]


def test_T09_full_mapping_changed_and_reconfirmed_after_save(demo):
    store, config, _ = demo
    old = store.publish("demo", 4, expected_device_sha256=DEMO_DIGEST)
    config.write_bytes(config_bytes(row("A"), row("B"), row("C")))
    state = store.open_draft("demo")
    pending = state.working_copy
    assert state.comparison.affected_ids["mapping"] == ("m",)
    assert state.comparison.affected_ids["node"] == ("b",)
    assert state.comparison.affected_ids["edge"] == ("e1", "e2")
    mapping_change = next(change for change in state.comparison.object_changes
                          if change.object_type == "mapping")
    assert mapping_change.before["resolved_keys"] == [A.model_dump(), B.model_dump()]
    assert mapping_change.after["resolved_keys"] == [A.model_dump(), B.model_dump(), C.model_dump()]
    assert [diff.key for diff in state.comparison.device_changes] == [C]
    assert pending.scope.node_ids == ["t"] and pending.scope.edge_ids == []
    assert resolve_mappings(pending, load_device_index(config)).mapping_keys["m"] == (A, B, C)
    assert not build_graph(pending, "permitted").graph.edges
    assert store.load_release("demo", 4) == old
    assert old.mappings[0].resolved_keys == [A, B]

    # Another change between preview and save invalidates this submission.
    config.write_bytes(config_bytes(row("A"), row("B"), row("C"), row("D")))
    with pytest.raises(TopologyError) as rejected:
        save(store, pending, state.device_sha256)
    assert codes(rejected.value.issues) == {"CONFIG_CHANGED"}
    assert rejected.value.details["comparison"].device_changes[-1].key.tag == "D"
    new_digest = rejected.value.details["current_device_sha256"]
    # Submitting a fresh index and review flags cannot avoid server-side reconciliation.
    forged = store.load_release("demo", 4)
    forged_draft = pending.model_copy(deep=True)
    forged_draft.mappings[0].review_status = forged.mappings[0].review_status
    forged_draft.nodes[0].review_status = "confirmed"
    forged_draft.scope.node_ids = ["b", "t"]
    forged_draft.scope.mapping_ids = ["m"]
    forged_draft.scope.edge_ids = ["e1"]
    saved = save(store, forged_draft, new_digest, confirm={"mapping": ["m"], "node": ["b"]})
    assert saved.revision == 5 and "REVIEW_REQUIRED" in codes(saved.issues)
    reopened = store.open_draft("demo").working_copy
    assert reopened.mappings[0].review_status == reopened.nodes[0].review_status == "draft"
    assert reopened.scope.node_ids == ["t"]
    raw_promotion = reopened.model_copy(deep=True)
    raw_promotion.mappings[0].review_status = raw_promotion.nodes[0].review_status = "confirmed"
    unchecked = save(store, raw_promotion, new_digest).working_copy
    assert unchecked.mappings[0].review_status == unchecked.nodes[0].review_status == "draft"

    unchecked.scope.node_ids = ["b", "t"]
    unchecked.scope.mapping_ids = ["m"]
    unchecked.scope.edge_ids = ["e1", "e2"]
    confirmed = save(store, unchecked, new_digest, confirm={"mapping": ["m"], "node": ["b"]})
    assert confirmed.working_copy.mappings[0].review_status == "confirmed"
    assert build_graph(confirmed.working_copy, "permitted").graph.has_edge("b", "t", "e1")
    assert store.publish("demo", confirmed.revision, expected_device_sha256=new_digest).mappings[0].resolved_keys[-1].tag == "D"


def test_T09_subset_changes_aliases_exclusions_and_stale_baseline(demo):
    store, config, directory = demo
    adjusted = store.open_draft("demo").working_copy
    adjusted.mappings[0].mode, adjusted.mappings[0].selected_keys = "selected", [A]
    adjusted = save(store, adjusted).working_copy
    adjusted.scope.node_ids = ["b", "t"]
    adjusted.scope.mapping_ids, adjusted.scope.edge_ids = ["m"], ["e1"]
    adjusted = save(store, adjusted, confirm={"mapping": ["m"], "node": ["b"]}).working_copy

    added_beside_subset = load_device_index(config_bytes(row("A"), row("B"), row("C")))
    unchanged = compare_devices(adjusted, added_beside_subset)
    assert unchanged.affected_ids["mapping"] == ()
    assert unchanged.working_copy.mappings[0].review_status == "confirmed"
    assert resolve_mappings(unchanged.working_copy, added_beside_subset).unassigned_keys == (B, C)

    cosmetic = load_device_index(config_bytes(row("B"), row("A", RBindex="new")))
    diff = compare_devices(adjusted, cosmetic)
    assert diff.index_order_changed and diff.device_changes[0].kind == "display"
    assert diff.affected_ids["mapping"] == ()
    moved = load_device_index(config_bytes(row("B"), row("A", "other")))
    assert "KEY_OUTSIDE_LABEL" in codes(validate_model(compare_devices(adjusted, moved).working_copy).issues)
    removed = load_device_index(config_bytes(row("B")))
    assert compare_devices(adjusted, removed).device_changes[0].kind == "removed"

    adjusted.excluded_keys.append(ExcludedKey(plc=B.plc, tag=B.tag, reason="Standalone"))
    shared = load_device_index(config_bytes(row("A"), row("B"), row("A", "alias"), row("B", "alias")))
    diff = compare_devices(adjusted, shared)
    assert diff.affected_ids["mapping"] == ("m",)
    assert diff.affected_exclusions == (B,) and not diff.working_copy.excluded_keys
    assert diff.working_copy.mappings[0].selected_keys == [A]
    assert not build_graph(diff.working_copy, "permitted").graph.edges

    broken = adjusted.model_copy(deep=True)
    broken.device_index = []
    (directory / "draft.json").write_bytes(encode_document(broken))
    unavailable = store.open_draft("demo")
    assert "BASELINE_MISSING" in codes(unavailable.issues)
    assert not build_graph(unavailable.working_copy, "permitted").graph.edges
    with pytest.raises(TopologyError) as rejected:
        store.publish("demo", adjusted.revision, expected_device_sha256=DEMO_DIGEST)
    assert "BASELINE_MISSING" in codes(rejected.value.issues)


def test_T09_pure_order_all_alias_then_relabel_blocks_publish(demo):
    store, config, _ = demo
    original = draft_fixture()
    reordered = load_device_index(config_bytes(row("B"), row("A")))
    diff = compare_devices(original, reordered)
    assert diff.index_order_changed and diff.device_changes == ()
    assert not any(diff.affected_ids.values())
    assert diff.working_copy.mappings[0].review_status == "confirmed"

    alias = load_device_index(config_bytes(row("A"), row("B"), row("A", "alias")))
    diff = compare_devices(original, alias)
    assert diff.affected_ids["mapping"] == ("m",)
    assert resolve_mappings(diff.working_copy, alias).mapping_keys["m"] == (A, B)
    assert diff.working_copy.mappings[0].review_status == "draft"

    config.write_bytes(config_bytes(row("A", "new-label"), row("B", "new-label")))
    loaded = store.open_draft("demo")
    state = save(store, loaded.working_copy, loaded.device_sha256)
    assert "LABEL_MISSING" in codes(state.issues)
    with pytest.raises(TopologyError) as rejected:
        store.publish("demo", state.revision, expected_device_sha256=loaded.device_sha256)
    assert "LABEL_MISSING" in codes(rejected.value.issues)


def test_T09_validation_modes_use_trusted_baseline_and_require_current_publication_input():
    original = draft_fixture()
    edited = original.model_copy(deep=True)
    edited.edges[1].route_status = "allowed"
    edited.device_index = []
    saved = validate_model(edited, operation="save", original=original)
    assert saved.can_save and saved.model.device_index == original.device_index
    assert saved.model.edges[1].review_status == "draft"
    assert saved.permitted_edge_ids == ("e1",)
    assert build_graph(saved.model, "permitted").exclusions["e2"] == "outside_scope"
    current = load_device_index(config_bytes(row("A"), row("B"), row("C")))
    direct = validate_model(original, current, operation="publish", original=original)
    assert not direct.can_publish and "CONFIG_CHANGED" in codes(direct.issues)
    assert direct.model == original and not direct.permitted_edge_ids
    fresh = load_device_index(FIXTURES / "demo_device.json")
    unsaved = validate_model(edited, fresh, operation="publish", original=original)
    assert not unsaved.can_publish and "REVISION_CONFLICT" in codes(unsaved.issues)
    assert validate_model(original, fresh, operation="publish", original=original).can_publish
    assert not validate_model(original, operation="publish").can_publish
    assert codes(validate_model(original, operation="replay").issues) == {"FORMAT_INVALID"}
    release = parse_document((FIXTURES / "demo_release.json").read_bytes())
    assert codes(validate_model(release, operation="save").issues) == {"FORMAT_INVALID"}
    assert validate_model(release, current, operation="replay").can_publish


def test_T09_second_input_change_at_publication_boundary(demo, monkeypatch):
    store, config, directory = demo
    original = storage.os.fsync

    def change_source(fd):
        original(fd)
        config.write_bytes(config_bytes(row("A"), row("B"), row("C")))

    monkeypatch.setattr(storage.os, "fsync", change_source)
    with pytest.raises(TopologyError) as rejected:
        store.publish("demo", 4, expected_device_sha256=DEMO_DIGEST)
    assert "CONFIG_CHANGED" in codes(rejected.value.issues)
    assert not (directory / "releases" / "4.json").exists()


def test_T10_scope_closure_and_frozen_publication(demo):
    store, config, directory = demo
    for mutate, expected in (
        (lambda d: d.scope.node_ids.remove("t"), "SCOPE_OPEN"),
        (lambda d: d.scope.mapping_ids.remove("m"), "SCOPE_OPEN"),
        (lambda d: setattr(d.edges[0], "review_status", "draft"), "REVIEW_REQUIRED"),
    ):
        bad = draft_fixture()
        all_original = (directory / "draft.json").read_bytes()
        mutate(bad)
        (directory / "draft.json").write_bytes(encode_document(bad))
        with pytest.raises(TopologyError) as rejected:
            store.publish("demo", 4, expected_device_sha256=DEMO_DIGEST)
        assert expected in codes(rejected.value.issues)
        (directory / "draft.json").write_bytes(all_original)

    assert race("publish", store) == ["RELEASE_EXISTS", "success"]
    release_path = directory / "releases" / "4.json"
    source = release_path.read_bytes()
    config.unlink()
    valid = store.load_release("demo", 4)
    assert build_graph(valid, "permitted").adjacent("t", "in").node_ids == ("b",)
    for alter in (
        lambda doc: doc["mappings"][0]["resolved_keys"].pop(),
        lambda doc: doc["checklist"]["issues"].clear(),
        lambda doc: doc["checklist"]["unassigned_keys"].append(A.model_dump()),
    ):
        data = json.loads(source)
        alter(data)
        release_path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(TopologyError) as rejected:
            store.load_release("demo", 4)
        assert "RELEASE_INCONSISTENT" in codes(rejected.value.issues)
    release_path.write_bytes(source)
    assert store.load_release("demo", 4) == valid


def test_T10_replay_preserves_external_hints(demo):
    store, config, directory = demo
    original = store.open_draft("demo").working_copy
    original.layout.background = Background(path="missing/test.svg", visible=True, x=0, y=0, scale=1)
    config.write_bytes(config_bytes(row("A"), row("A", RBindex="ignored"), row("B")))
    new = load_device_index(config)
    saved = save(store, original, new.sha256)
    release = store.publish("demo", saved.revision, expected_device_sha256=new.sha256)
    config.unlink()
    bg = directory / "backgrounds" / "missing" / "test.svg"
    bg.parent.mkdir(parents=True)
    bg.write_text("test file", encoding="utf-8")
    replay = store.load_release("demo", saved.revision)
    assert replay.checklist == release.checklist
    assert codes(replay.checklist.issues) == {
        "BACKGROUND_MISSING", "DUPLICATE_SOURCE_ROW", "ROUTE_CONDITIONAL",
    }


def test_T11_binding_states_preserve_unknowns(demo):
    store, config, _ = demo
    model = draft_fixture()
    model.nodes[1].note = " "
    check = validate_model(model)
    assert "BINDING_INVALID" in codes(check.issues)
    model.nodes[1].binding_status, model.nodes[1].review_status = "pending", "draft"
    check = validate_model(model)
    assert not check.can_publish and "PENDING_BINDING" in codes(check.issues)
    assert check.resolution.node_point_counts["t"] is None

    model.scope.purpose = "candidate"
    model.scope.node_ids, model.scope.edge_ids, model.scope.mapping_ids = [], [], []
    assert validate_model(model).can_publish
    model.mappings.clear()
    assert "BINDING_INVALID" in codes(validate_model(model).issues)
    draft = draft_fixture()
    draft.mappings[0].mode, draft.mappings[0].selected_keys = "selected", [A]
    config.write_bytes(config_bytes(row("B")))
    diff = compare_devices(draft, load_device_index(config))
    saved = save(store, diff.working_copy, diff.current_sha256)
    assert "KEY_OUTSIDE_LABEL" in codes(saved.issues)
    assert store.open_draft("demo").working_copy.mappings[0].selected_keys == [A]


def test_T11_candidate_checklist_preserves_missing_review_diagnostics(demo):
    store, _, _ = demo
    draft = draft_fixture()
    draft.scope.purpose = "candidate"
    draft.scope.node_ids, draft.scope.edge_ids, draft.scope.mapping_ids = [], [], []
    draft.nodes[1].review_status = "draft"
    draft.nodes[1].owner = None
    draft.nodes[1].evidence = []
    checked = validate_model(draft)
    findings = [item for item in checked.issues if item.object_id == "t"]
    assert codes(findings) == {"REVIEW_REQUIRED", "EVIDENCE_MISSING"}
    assert {item.severity for item in findings} == {"review"}
    assert checked.can_publish
    state = save(store, draft)
    published = store.publish("demo", state.revision, expected_device_sha256=DEMO_DIGEST)
    assert any(item.object_id == "t" and item.code == "EVIDENCE_MISSING" and item.severity == "review"
               for item in published.checklist.issues)
    assert published == store.load_release("demo", state.revision)


@pytest.mark.parametrize("mutate, expected", [
    (lambda d: d.update(schema_version="9.9"), "VERSION_UNSUPPORTED"),
    (lambda d: d["scope"].update(as_of="2026-02-30"), "FORMAT_INVALID"),
    (lambda d: d.update(updated_at="2026-12-12T09:00:00+08:60"), "FORMAT_INVALID"),
    (lambda d: d.update(revision=True), "FORMAT_INVALID"),
    (lambda d: d.update(revision="4"), "FORMAT_INVALID"),
    (lambda d: d["layout"]["viewport"].update(x=float("inf")), "FORMAT_INVALID"),
    (lambda d: d["layout"]["nodes"]["b"].update(y="20"), "FORMAT_INVALID"),
    (lambda d: d.update(checklist={}), "FORMAT_INVALID"),
])
def test_T12_bad_data_does_not_overwrite_valid_file(demo, mutate, expected):
    store, _, directory = demo
    before = (directory / "draft.json").read_bytes()
    raw = json.loads(before)
    mutate(raw)
    with pytest.raises(TopologyError) as rejected:
        store.save_draft("demo", raw, expected_revision=4, expected_device_sha256=DEMO_DIGEST)
    assert expected in codes(rejected.value.issues)
    assert (directory / "draft.json").read_bytes() == before


def test_T12_strict_json_schema_and_path_confinement(demo, tmp_path):
    store, _, directory = demo
    schema = json.loads(files("psis.topology").joinpath("process_model.schema.json").read_text("utf-8"))
    assert schema == document_schema()
    assert schema["discriminator"]["propertyName"] == "document_type"
    before = (directory / "draft.json").read_bytes()
    for path in ("../secret.svg", "/secret.svg", r"..\secret.svg", r"X:\secret.svg"):
        draft = draft_fixture()
        draft.layout.background = Background.model_construct(path=path, visible=True, x=0, y=0, scale=1)
        with pytest.raises(TopologyError) as rejected:
            save(store, draft)
        assert codes(rejected.value.issues) == {"PATH_INVALID"}
    duplicate = before.replace(b'"schema_version": "1.0"', b'"schema_version":"1.0","schema_version":"1.0"')
    with pytest.raises(TopologyError) as rejected:
        store.save_draft("demo", duplicate, expected_revision=4, expected_device_sha256=DEMO_DIGEST)
    assert codes(rejected.value.issues) == {"FORMAT_INVALID"}
    escaped = store.create_draft("../escape", "Isolated", context="demo", as_of="2026-12-12",
                                expected_device_sha256=DEMO_DIGEST)
    assert escaped.working_copy.model_id == "../escape"
    assert store.model_directory("../escape").parent == store.root
    assert not (tmp_path / "escape").exists()
    assert (directory / "draft.json").read_bytes() == before
