"""Offline HTTP acceptance for B3-A, with a replacement PostgreSQL driver."""

from copy import deepcopy
import json
import sys
from types import SimpleNamespace

import pytest

from psis.topology import TopologyError
from psis.topology_editor import catalog_source
from test_topology_editor import editor
from test_topology_v2_remediation import LINE_DEV, line_builder
from topology_v2_helpers import write_v2_model


PREVIEW = "/api/model/catalogs/preview"
HEADER = "kind,code,label\n"
EVIDENCE = {"source": "Plant check", "version_or_date": "2026-12-28", "locator": "vehicle list"}


def target(kind="body_type", mode="new", catalog_id="body"):
    return {kind: {"mode": mode, "catalog_id": catalog_id}}


def csv_request(editor, rows, targets=None):
    return {"edit": editor.edit(), "targets": targets or target(),
            "input": {"kind": "csv", "text": rows}}


def pg_request(editor, targets=None):
    return {"edit": editor.edit(), "targets": targets or {
        **target(), **target("color", catalog_id="colors"),
    }, "input": {"kind": "pg"}}


def manual_request(editor, intent, code, label):
    return {"edit": editor.edit(), "targets": target(mode="existing"), "input": {
        "kind": "manual", "catalog_kind": "body_type", "code": code, "label": label,
        "intent": intent, "evidence": EVIDENCE,
    }}


def preview(editor, request):
    status, result = editor.http("POST", PREVIEW, request)
    assert status == 200, result
    assert result["validation"]["can_save"], result["validation"]
    return result


def save_candidate(editor, request, result):
    status, saved = editor.save({**request["edit"], "working_copy": result["candidate"]})
    assert status == 200, saved
    return saved


def stored(editor):
    directory = editor.root / "demo"
    return tuple((directory / name).read_bytes() for name in ("draft.json", "revision.counter", "previous.json")
                 if (directory / name).exists())


def latest(payload, catalog_id="body"):
    return max((cat for cat in payload["catalogs"] if cat["catalog_id"] == catalog_id),
               key=lambda cat: cat["version"])


def by_code(catalog):
    return {item["code"]: item for item in catalog["items"]}


class FakePgError(Exception):
    pass


class FakePg:
    def __init__(self, monkeypatch, *, timeout=False, tables=None):
        self.calls = []
        self.closed = False
        self.transaction_exit = None
        self.timeout = timeout
        self.tables = tables if tables is not None else {
            "body_type": [(" Ab ", " Model ")], "color": [("007", " Blue ")],
        }
        monkeypatch.setitem(sys.modules, "psycopg2", SimpleNamespace(connect=self.connect, Error=FakePgError))
        monkeypatch.setattr(catalog_source, "_DOTENV_PATH", None)
        for key in ("DSS_DB_PORT", "DSS_DB_CONNECT_TIMEOUT", "DSS_DB_QUERY_TIMEOUT"):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv("DSS_DB_HOST", "internal.example")
        monkeypatch.setenv("DSS_DB_PASSWORD", "secret-credential")

    def connect(self, **dsn):
        self.calls.append(("connect", dsn))
        return self

    def set_session(self, **options):
        self.calls.append(("session", options))

    def cursor(self):
        return Cursor(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.transaction_exit = exc_type

    def close(self):
        self.closed = True


class Cursor:
    def __init__(self, db):
        self.db = db
        self.rows = ()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def execute(self, sql, params=None):
        self.db.calls.append((sql, params))
        for kind, query in catalog_source.QUERIES.items():
            if sql == query:
                if kind == "color" and self.db.timeout:
                    raise FakePgError("SQL timeout on internal.example using secret-credential")
                self.rows = self.db.tables[kind]

    def __iter__(self):
        return iter(self.rows)


def test_B3_01_pg_snapshot_and_offline_boundary(editor, monkeypatch):
    pg = FakePg(monkeypatch)
    before = stored(editor)
    assert editor.validate(editor.edit())[0] == 200
    assert pg.calls == []
    request = pg_request(editor)
    for change in ({"expected_revision": request["edit"]["expected_revision"] + 1},
                   {"expected_device_sha256": "f" * 64}):
        stale = {**request, "edit": {**request["edit"], **change}}
        assert editor.http("POST", PREVIEW, stale)[0] == 409
    editor.put_fixture("demo", model_id="v1", version="1.0")
    assert editor.http("POST", PREVIEW, {**request, "edit": editor.edit("v1")})[0] == 409
    release_edit = deepcopy(request)
    release_edit["edit"]["working_copy"]["document_type"] = "release"
    assert editor.http("POST", PREVIEW, release_edit)[0] == 422
    assert pg.calls == []

    result = preview(editor, request)
    assert stored(editor) == before
    assert result["source"] == "pg" and result["collected_at"].endswith("+08:00")
    assert by_code(latest(result["candidate"]))["Ab"]["label"] == "Model"
    assert set(by_code(latest(result["candidate"], "colors"))) == {"007"}
    assert pg.closed and pg.transaction_exit is None
    dsn = pg.calls[0][1]
    assert dsn["connect_timeout"] == 10
    assert pg.calls[1:] == [
        ("session", {"isolation_level": "REPEATABLE READ", "readonly": True, "autocommit": False}),
        ("SET LOCAL TIME ZONE 'Asia/Shanghai'", None),
        ("SET LOCAL statement_timeout = %s", (30_000,)),
        ("SELECT body_type, type_name FROM ods.vehicle_body_types", None),
        ("SELECT color_code, color_name FROM ods.vehicle_color_codes", None),
    ]
    assert all(text not in json.dumps(result) for text in ("internal.example", "secret-credential", "SELECT"))
    calls = list(pg.calls)
    assert save_candidate(editor, request, result)["revision"] == request["edit"]["expected_revision"] + 1
    assert pg.calls == calls


def test_B3_01_pg_timeout_and_missing_driver(editor, monkeypatch):
    pg = FakePg(monkeypatch, timeout=True)
    request = pg_request(editor)
    before = stored(editor)
    status, payload = editor.http("POST", PREVIEW, request)
    assert status == 503 and stored(editor) == before
    assert pg.closed and pg.transaction_exit is FakePgError
    assert len(pg.calls) == 6
    assert all(text not in json.dumps(payload) for text in ("internal.example", "secret-credential", "SQL timeout"))
    monkeypatch.setitem(sys.modules, "psycopg2", None)
    assert editor.http("POST", PREVIEW, request)[0] == 503
    assert preview(editor, csv_request(editor, HEADER + "body_type,A,Name\n"))["source"] == "csv"
    assert stored(editor) == before


def test_B3_01_pg_timeout_settings(editor, monkeypatch, tmp_path):
    pg = FakePg(monkeypatch)
    config = tmp_path / "pg-config"
    config.write_text("DSS_DB_CONNECT_TIMEOUT=12\nDSS_DB_QUERY_TIMEOUT=40\n", encoding="utf-8")
    monkeypatch.setattr(catalog_source, "_DOTENV_PATH", config)
    monkeypatch.setenv("DSS_DB_QUERY_TIMEOUT", "28")
    request = pg_request(editor)
    preview(editor, request)
    assert pg.calls[0][1]["connect_timeout"] == 12
    assert ("SET LOCAL statement_timeout = %s", (28_000,)) in pg.calls
    monkeypatch.setenv("DSS_DB_QUERY_TIMEOUT", "-1")
    pg.calls.clear()
    assert editor.http("POST", PREVIEW, request)[0] == 503
    assert not pg.calls


@pytest.mark.parametrize("fault", ["encoding", "stat", "open"])
def test_B3_01_unreadable_pg_config_is_redacted(editor, monkeypatch, tmp_path, fault):
    pg = FakePg(monkeypatch)
    config = tmp_path / "private-pg-config"
    # stat/open cases must use decodable content so only the PermissionError path can fail.
    config.write_bytes(
        b"DSS_DB_HOST=private.invalid\nDSS_DB_PASSWORD=secret\xff\n"
        if fault == "encoding"
        else b"DSS_DB_HOST=private.invalid\nDSS_DB_PASSWORD=secret\n"
    )
    monkeypatch.setattr(catalog_source, "_DOTENV_PATH", config)
    if fault in {"stat", "open"}:
        original = getattr(type(config), fault)

        def denied(path, *args, **kwargs):
            if path == config:
                raise PermissionError(f"private.invalid secret file {config}")
            return original(path, *args, **kwargs)

        monkeypatch.setattr(type(config), fault, denied)
    before = stored(editor)
    status, result = editor.http("POST", PREVIEW, pg_request(editor))
    assert status == 503 and result["issues"][0]["code"] == "CATALOG_SOURCE_UNAVAILABLE"
    assert result["issues"][0]["path"] == "/input/pg"
    response = json.dumps(result)
    assert all(text not in response for text in (
        config.name, "private.invalid", "secret", "decode", "0xff",
    ))
    assert not pg.calls and stored(editor) == before


def test_B3_01_pg_timestamp_without_zoneinfo_data(editor, monkeypatch):
    pg = FakePg(monkeypatch)

    def no_zone_data(zone):
        assert zone == "Asia/Shanghai"
        raise catalog_source.ZoneInfoNotFoundError(zone)

    monkeypatch.setattr(catalog_source, "ZoneInfo", no_zone_data)
    result = preview(editor, pg_request(editor))
    assert result["source"] == "pg" and result["collected_at"].endswith("+08:00")
    assert by_code(latest(result["candidate"]))["Ab"]["label"] == "Model"
    assert pg.closed and pg.transaction_exit is None


def test_B3_02_pg_limit_counts_final_preview_response(editor, monkeypatch):
    label = "private-source-label-" + "a" * 1_050_000
    rows = {"body_type": [("A", label)], "color": [("001", "Blue")]}
    pg = FakePg(monkeypatch, tables=rows)
    assert len(json.dumps(rows).encode("utf-8")) < catalog_source.MAX_BYTES
    before = stored(editor)
    status, result = editor.http("POST", PREVIEW, pg_request(editor))
    assert status == 422 and result["issues"][0]["path"] == "/input/pg"
    assert "candidate" not in result and "private-source-label-" not in json.dumps(result)
    assert pg.closed and stored(editor) == before


@pytest.mark.parametrize("color", [[], [(None, "Blue")], [("a", "blue"), (" a ", "Blue")]])
def test_B3_02_invalid_second_pg_table_discards_snapshot(editor, monkeypatch, color):
    pg = FakePg(monkeypatch, tables={"body_type": [("A", "Model")], "color": color})
    before = stored(editor)
    status, result = editor.http("POST", PREVIEW, pg_request(editor))
    assert status == 422 and stored(editor) == before
    assert "candidate" not in result
    assert pg.closed and pg.transaction_exit is not None


def test_B3_02_manual_priority_missing_restoration_and_source_replacement(editor, monkeypatch):
    request = csv_request(editor, HEADER + "body_type,01,One\nbody_type,B,Last known\n")
    save_candidate(editor, request, preview(editor, request))
    request = manual_request(editor, "add", " X ", " Manual name ")
    result = preview(editor, request)
    assert latest(result["candidate"])["source"] == EVIDENCE
    save_candidate(editor, request, result)

    request = csv_request(editor, HEADER + "body_type,01,One\nbody_type,X,Source name\n", target(mode="existing"))
    result = preview(editor, request)
    assert [(c["code"], c["category"]) for c in result["changes"]] == [
        (None, "source_changed"), ("B", "source_missing"), ("X", "manual_conflict"),
    ]
    conflict = result["changes"][2]
    assert conflict["before"]["label"] == "Manual name"
    assert conflict["after"]["label"] == "Source name"
    assert conflict["catalog_key"] == {"type": "catalog", "id": "body", "version": 3}
    assert by_code(latest(result["candidate"]))["B"] == {
        "code": "B", "label": "Last known", "source_kind": "source", "source_missing": True,
    }
    save_candidate(editor, request, result)

    request = csv_request(editor, HEADER + "body_type,01,One\nbody_type,B,Returned\n", target(mode="existing"))
    result = preview(editor, request)
    assert any(c["category"] == "source_restored" for c in result["changes"])
    save_candidate(editor, request, result)
    pg = FakePg(monkeypatch)
    request = pg_request(editor, {**target(mode="existing"), **target("color", catalog_id="colors")})
    result = preview(editor, request)
    assert any(c["category"] == "source_replaced" and c["kind"] == "body_type" for c in result["changes"])
    assert pg.closed
    save_candidate(editor, request, result)
    request = manual_request(editor, "convert_to_manual", "B", "Confirmed on site")
    request["input"]["evidence"] = {**EVIDENCE, "locator": "line walk"}
    result = preview(editor, request)
    assert by_code(latest(result["candidate"]))["B"] == {
        "code": "B", "label": "Confirmed on site", "source_kind": "manual", "source_missing": False,
    }
    save_candidate(editor, request, result)
    request = manual_request(editor, "rename", "B", "Confirmed name")
    result = preview(editor, request)
    assert latest(result["candidate"])["source"] == EVIDENCE
    save_candidate(editor, request, result)


def test_B3_05_manual_label_change_reuses_existing_evidence(editor):
    request = csv_request(editor, HEADER + "body_type,A,One\n")
    save_candidate(editor, request, preview(editor, request))
    request = manual_request(editor, "add", "M", "Original")
    initial = save_candidate(editor, request, preview(editor, request))
    previous = latest(initial["working_copy"])

    request = manual_request(editor, "rename", "M", "Updated")
    result = preview(editor, request)
    assert [change["category"] for change in result["changes"]] == ["renamed"]
    saved = save_candidate(editor, request, result)
    updated = latest(saved["working_copy"])
    assert updated["version"] == previous["version"] + 1
    assert updated["source"] == previous["source"] == EVIDENCE
    assert by_code(updated)["M"]["label"] == "Updated"
    assert previous in saved["working_copy"]["catalogs"]


@pytest.mark.parametrize(("csv_text", "location"), [
    ("", "/input/text"),
    (HEADER, "/input/text"),
    ("kind,code,label,unknown\nbody_type,01,A,x\n", "/input/text/1"),
    (HEADER + 'body_type,A,"broken\n', "/input/text/2/label"),
    (HEADER + 'body_type,co"de,Model\n', "/input/text/2/code"),
    (HEADER + "body_type,A,Model\nbody_type, A ,Other\n", "/input/text/3/code"),
    (HEADER + "body_type, ,Model\n", "/input/text/2/code"),
    (HEADER + "body_type,A, \n", "/input/text/2/label"),
    (HEADER + "carrier_type,A,Model\n", "/input/text/2/kind"),
    pytest.param(HEADER + "body_type,A,\ud800\n", "", id="invalid-json-unicode"),
    pytest.param(HEADER + "body_type,A," + "a" * (2 * 1024 * 1024) + "\n", "/input/text", id="byte-limit"),
    pytest.param(HEADER + "".join(f"body_type,{index},Name\n" for index in range(20_001)),
                 "/input/text/20002", id="row-limit"),
])
def test_B3_03_invalid_csv_is_atomic(editor, csv_text, location):
    before = stored(editor)
    status, result = editor.http("POST", PREVIEW, csv_request(editor, csv_text))
    assert status == 422 and stored(editor) == before
    assert result["issues"][0]["path"] == location


def test_B3_03_bom_and_csv_strings(editor):
    request = csv_request(editor, '\ufeff' + HEADER + 'body_type, 01a ,"Name, ""A"""\r\n'
                          'body_type,01A,"Name\nB"\r\ncolor,009,Green\r\n',
                          {**target(), **target("color", catalog_id="colors")})
    result = preview(editor, request)
    assert [(c["kind"], c["code"]) for c in result["changes"]] == [
        ("body_type", None), ("body_type", "01A"), ("body_type", "01a"),
        ("color", None), ("color", "009"),
    ]
    assert by_code(latest(result["candidate"]))["01a"]["label"] == 'Name, "A"'
    assert by_code(latest(result["candidate"]))["01A"]["label"] == "Name\nB"


def test_B3_03_decoded_csv_with_invalid_unicode_reports_field():
    with pytest.raises(TopologyError) as failure:
        catalog_source.parse_csv(HEADER + "body_type,A,\ud800\n")
    assert failure.value.issues[0].path == "/input/text"


def test_B3_03_csv_source_path_is_not_accepted(editor):
    request = csv_request(editor, HEADER + "body_type,01,Name\n")
    request["input"]["path"] = "catalog.csv"
    assert editor.http("POST", PREVIEW, request)[0] == 422


@pytest.mark.parametrize("drift", ["revision", "configuration"])
def test_B3_04_catalog_preview_rechecks_binding_after_collection(editor, monkeypatch, drift):
    request = pg_request(editor)

    def reader():
        if drift == "revision":
            edit = editor.edit()
            edit["working_copy"]["name"] = "Concurrent edit"
            assert editor.save(edit)[0] == 200
        else:
            editor.config.write_bytes(editor.config.read_bytes() + b"\n")
        return {"body_type": {"a": "A"}, "color": {"b": "B"}}, "2026-12-28T08:00:00+08:00"

    monkeypatch.setattr(catalog_source, "read_pg_snapshot", reader)
    status, result = editor.http("POST", PREVIEW, request)
    assert status == 409 and "candidate" not in result
    assert editor.open()["working_copy"]["catalogs"] == request["edit"]["working_copy"]["catalogs"]


def test_B3_04_large_device_conflict_respects_pg_response_limit(editor, monkeypatch):
    request = pg_request(editor)
    request["edit"]["working_copy"]["name"] = "private-draft-" + "x" * catalog_source.MAX_BYTES
    before = stored(editor)
    calls = []

    def reader():
        calls.append(True)
        editor.config.write_bytes(editor.config.read_bytes() + b"\n")
        return {"body_type": {"a": "private-source"}, "color": {"b": "B"}}, "2026-12-28T08:00:00+08:00"

    monkeypatch.setattr(catalog_source, "read_pg_snapshot", reader)
    status, result = editor.http("POST", PREVIEW, request)
    assert calls == [True] and stored(editor) == before
    assert status == 422 and result["issues"][0]["path"] == "/input/pg"
    response = json.dumps(result)
    assert len(response.encode("utf-8")) <= catalog_source.MAX_BYTES
    assert "private-draft-" not in response and "private-source" not in response


def test_B3_05_same_snapshot_idempotent_and_display_version(editor):
    request = csv_request(editor, HEADER + "body_type,B,Two\nbody_type,A,One\n")
    saved = save_candidate(editor, request, preview(editor, request))
    target_existing = target(mode="existing")
    request = csv_request(editor, HEADER + "body_type, A , One \nbody_type,B,Two\n", target_existing)
    before = stored(editor)
    result = preview(editor, request)
    assert result["changes"] == [] and result["candidate"] == request["edit"]["working_copy"]
    result["candidate"]["catalogs"][-1]["items"].reverse()
    assert save_candidate(editor, request, result)["revision"] == saved["revision"]
    assert stored(editor) == before

    request = csv_request(editor, HEADER + "body_type,A,Renamed\nbody_type,B,Two\n", target_existing)
    result = preview(editor, request)
    assert [change["category"] for change in result["changes"]] == ["renamed"]
    renamed = save_candidate(editor, request, result)
    assert renamed["revision"] == saved["revision"] + 1
    assert renamed["working_copy"]["catalogs"][-2] == saved["working_copy"]["catalogs"][-1]
    assert latest(renamed["working_copy"])["review_status"] == "draft"
    assert renamed["permits"] == saved["permits"]


def test_B3_05_multiple_unsaved_versions_use_highest_candidate_version(editor):
    request = csv_request(editor, HEADER + "body_type,A,One\n")
    initial = preview(editor, request)
    next_request = {
        **request, "edit": {**request["edit"], "working_copy": initial["candidate"]},
        "targets": target(mode="existing"),
        "input": {"kind": "csv", "text": HEADER + "body_type,A,Renamed\nbody_type,B,Two\n"},
    }
    result = preview(editor, next_request)
    assert {c["catalog_key"]["version"] for c in result["changes"]} == {2}
    assert [c["version"] for c in save_candidate(editor, next_request, result)["working_copy"]["catalogs"]
            if c["catalog_id"] == "body"] == [1, 2]


def test_B3_05_unreferenced_code_preserves_review_permits_and_release(editor):
    builder = line_builder(deny_rule=True)
    catalog = next(cat for cat in builder.doc["catalogs"] if cat["catalog_id"] == "cat_bt")
    catalog["source"] = {"source": "csv:vehicle-catalogs", "version_or_date": "1", "locator": "body_type"}
    editor.config.write_bytes(LINE_DEV)
    write_v2_model(editor.root, editor.config, builder.build())
    status, publication = editor.publish(editor.publish_request("lines"))
    assert status == 201, publication
    release_bytes = editor.release("lines", 1, download=True)
    release_view = editor.release("lines", 1)
    assert release_bytes[0] == release_view[0] == 200

    before = editor.open("lines")
    edit = editor.edit("lines")
    rows = "".join(f"body_type,{item['code']},{item['label']}\n" for item in catalog["items"])
    request = {"edit": edit, "targets": target(mode="existing", catalog_id="cat_bt"),
               "input": {"kind": "csv", "text": HEADER + rows + "body_type,NEW,Unreferenced\n"}}
    result = preview(editor, request)
    assert [(change["code"], change["category"]) for change in result["changes"]] == [("NEW", "added")]
    saved = save_candidate(editor, request, result)
    assert saved["revision"] == before["revision"] + 1 and saved["review_result"]["demoted_keys"] == []
    assert {view["view"] for view in before["permits"]} == {"production", "storage", "transit", "permitted"}
    assert saved["permits"] == before["permits"]
    prior_model, updated_model = before["working_copy"], saved["working_copy"]
    for field in ("scope", "rules", "rule_applicability"):
        assert updated_model[field] == prior_model[field]
    prior_catalog = latest(prior_model, "cat_bt")
    assert prior_catalog["review_status"] == "confirmed" and prior_catalog in updated_model["catalogs"]
    updated_catalog = latest(updated_model, "cat_bt")
    assert updated_catalog["version"] == prior_catalog["version"] + 1
    assert "NEW" in by_code(updated_catalog)
    assert latest(editor.open("lines")["working_copy"], "cat_bt") == updated_catalog
    assert editor.release("lines", 1, download=True) == release_bytes
    assert editor.release("lines", 1) == release_view


def test_catalog_target_collision_and_missing_manual_evidence(editor):
    request = csv_request(editor, HEADER + "body_type,A,One\n")
    save_candidate(editor, request, preview(editor, request))
    before = stored(editor)
    duplicate = csv_request(editor, HEADER + "color,C,Blue\n", target("color", catalog_id="body"))
    assert editor.http("POST", PREVIEW, duplicate)[0] == 409
    manual = manual_request(editor, "add", "M", "Manual")
    del manual["input"]["evidence"]
    assert editor.http("POST", PREVIEW, manual)[0] == 422
    assert stored(editor) == before


@pytest.mark.parametrize("mutate", ["rewrite", "delete_version", "hard_delete", "change_kind",
                                    "skip_version", "restore_without_evidence", "manual_without_evidence"])
def test_HTTP_legacy_and_forged_catalog_versions_rejected(editor, mutate):
    request = csv_request(editor, HEADER + "body_type,A,One\nbody_type,B,Two\n")
    save_candidate(editor, request, preview(editor, request))
    request = csv_request(editor, HEADER + "body_type,A,One\n", target(mode="existing"))
    save_candidate(editor, request, preview(editor, request))
    edit = editor.edit()
    draft = edit["working_copy"]
    before = stored(editor)
    cat = latest(draft)
    next_cat = {**deepcopy(cat), "version": cat["version"] + 1}
    if mutate == "rewrite":
        by_code(cat)["A"]["label"] = "In-place rename"
    elif mutate == "delete_version":
        draft["catalogs"].remove(cat)
    else:
        draft["catalogs"].append(next_cat)
        if mutate == "hard_delete":
            next_cat["items"] = [by_code(next_cat)["A"]]
        elif mutate == "change_kind":
            next_cat["kind"] = "color"
        elif mutate == "skip_version":
            next_cat["version"] += 1
        else:
            by_code(next_cat)["B"]["source_missing"] = False
            if mutate == "manual_without_evidence":
                by_code(next_cat)["B"]["source_kind"] = "manual"
    status, result = editor.save(edit)
    assert status == 422 and "candidate" not in result
    assert stored(editor) == before
