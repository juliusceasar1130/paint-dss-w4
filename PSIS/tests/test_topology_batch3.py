"""Offline rule, resource, admission and replay coverage for PSIS batch 3."""

from copy import deepcopy
from hashlib import sha256
import json

import pytest

from psis.topology import ModelStore, TopologyError, parse_document, validate_model
from psis.topology.boundary_v2 import _rule_expanded
from psis.topology.catalog_update import missing_code_issues
from psis.topology.model_v2 import (
    RuleApplicabilityTargetResourceKey, VersionedObjectKey, clear_scope_v2, compute_release_v2_content_sha256, issue_v2,
)
from psis.topology.rule_sets import RuleValues, evaluate_condition, intersect_conditions
from psis.topology.structure_v2 import build_index_v2, resource_crossing_key, structural_issues_v2
from test_topology_editor import FIXTURES, editor, running_editor
from test_topology_v2_remediation import LINE_DEV, line_builder, recontext, _store
from topology_v2_helpers import write_v2_model


RULE_PREVIEW = "/api/model/rules/preview"


def seed_lines(editor, builder):
    editor.config.write_bytes(LINE_DEV)
    write_v2_model(editor.root, editor.config, builder.doc)


def find_rule(model, identity="r_deny_bt"):
    return next(rule for rule in model.rules if rule.rule_id == identity)


@pytest.mark.parametrize(("declaration", "codes", "complete", "strict", "value", "result", "reason"), [
    ("pending", [], False, False, "A", "pending", "declaration_pending"),
    ("all_allowed_confirmed", [], False, False, "NEW", "passed", "all_allowed"),
    ("allow_list", ["A"], False, False, "A", "passed", "listed_allowed"),
    ("allow_list", ["A"], False, False, "NEW", "pending", "unlisted"),
    ("allow_list", ["A"], True, True, "NEW", "blocked", "unlisted_denied"),
    ("deny_list", ["SUV"], False, False, "SUV", "blocked", "listed_denied"),
    ("deny_list", ["SUV"], False, False, "SEDAN", "passed", "covered_complement"),
    ("deny_list", ["SUV"], False, False, "NEW", "pending", "unlisted"),
])
def test_B3_09_set_declarations(declaration, codes, complete, strict, value, result, reason):
    builder = line_builder(deny_rule=True)
    model = builder.build()
    rule = find_rule(model)
    ra = next(row for row in model.rule_applicability if row.applicability_id == builder.deny_ra)
    rule.definition = rule.definition.model_copy(update={
        "declaration": declaration, "codes": codes, "complete": complete, "unlisted_denied": strict,
    })
    options = {"applicability_confirmed": True, "rule_confirmed": True, "coverage_confirmed": True}
    evaluated = evaluate_condition(ra, rule, RuleValues(body_type=value), **options)
    assert (evaluated.result, evaluated.reason) == (result, reason)
    missing = evaluate_condition(ra, rule, RuleValues(), **options)
    assert missing.result == "pending" and missing.missing_fields == ["body_type"]
    assert intersect_conditions([evaluated, missing]) == ("blocked" if result == "blocked" else "pending")


def test_B3_09_pair_complement_uses_explicit_pairs_only():
    builder = line_builder(deny_rule=True)
    builder.add_catalog("colors", 1, "color", [
        {"code": color, "label": color, "source_kind": "source", "source_missing": False}
        for color in ["black", "white"]
    ])
    builder.add_set_rule("combo", 1, "body_type_color", "deny_list", coverage={
        "catalog_refs": [{"id": "cat_bt", "version": 1}, {"id": "colors", "version": 1}],
        "codes": [{"body_type": "SUV", "color": "black"}, {"body_type": "SEDAN", "color": "white"}],
    })
    identity = builder.attach_ra({"type": "capability", "id": "cap_sp1"}, "body_type_color",
                                 rule_ref={"id": "combo", "version": 1})
    draft = builder.build()
    ra = next(row for row in draft.rule_applicability if row.applicability_id == identity)
    rule = find_rule(draft, "combo")
    for color, coverage_confirmed, expected in [
        ("black", True, "passed"), ("white", True, "pending"), ("black", False, "pending"),
    ]:
        outcome = evaluate_condition(
            ra, rule, RuleValues(body_type="SUV", color=color), applicability_confirmed=True,
            rule_confirmed=True, coverage_confirmed=coverage_confirmed,
        )
        assert outcome.result == expected


def test_B3_08_preview_hard_denial_and_independent_missing_input(editor):
    builder = line_builder(deny_rule=True)
    seed_lines(editor, builder)
    request = {
        "edit": editor.edit("lines"), "applicability_ids": builder.fit_ids["cap_b3_stor"],
        "values": {"body_type": "SUV"},
    }
    status, result = editor.http("POST", RULE_PREVIEW, request)
    assert status == 200, result
    assert result["result"] == "blocked"
    denial, incomplete = result["conditions"]
    assert denial["matched_code"] == "SUV"
    assert denial["rule_key"] == {"type": "rule", "id": "r_deny_bt", "version": 1}
    assert incomplete["missing_fields"] == ["carrier_type"]
    outside = {**request, "applicability_ids": [builder.deny_ra, builder.fit_ids["cap_sp1"][0]]}
    assert editor.http("POST", RULE_PREVIEW, outside)[0] == 422
    stale = {**request, "edit": {**request["edit"], "expected_revision": 2}}
    assert editor.http("POST", RULE_PREVIEW, stale)[0] == 409


def test_B3_08_confirmed_not_applicable_skips_only_that_condition():
    model = line_builder(deny_rule=True).build()
    ra = next(row for row in model.rule_applicability if row.condition_key == "body_type")
    skipped = evaluate_condition(
        ra.model_copy(update={"status": "not_applicable", "rule_ref": None}), None, RuleValues(),
        applicability_confirmed=True, rule_confirmed=False, coverage_confirmed=False,
    )
    assert skipped.result == "not_applicable" and skipped.missing_fields == []
    pending = evaluate_condition(
        ra.model_copy(update={"status": "pending", "rule_ref": None}), None, RuleValues(),
        applicability_confirmed=False, rule_confirmed=False, coverage_confirmed=False,
    )
    assert pending.missing_fields == ["body_type"]
    assert intersect_conditions([skipped, pending]) == "pending"


def test_B3_10_storage_target_cannot_claim_a_spraying_operation(editor):
    builder = line_builder(deny_rule=True)
    seed_lines(editor, builder)
    edit = editor.edit("lines")
    row = next(ra for ra in edit["working_copy"]["rule_applicability"] if ra["applicability_id"] == builder.deny_ra)
    row.update(operation="spray", step_codes=["main_color"])
    status, failure = editor.save(edit)
    assert status == 422, failure
    assert any(issue["reason"] == "target_operation_mismatch" for issue in failure["issues"])


def test_B3_10_operation_cannot_claim_another_production_section(editor):
    builder = line_builder()
    builder.add_section("other-topcoat", "topcoat_main")
    builder.add_production_section("other-spray", "other-topcoat", "spray", ["main_color"], line_policy="same_line")
    seed_lines(editor, builder)
    edit = editor.edit("lines")
    row = next(ra for ra in edit["working_copy"]["rule_applicability"]
               if ra["applicability_id"] == builder.fit_ids["cap_sp1"][0])
    row.update(production_section_id="other-spray", process_section_id=None, operation="spray", step_codes=["main_color"])
    status, failure = editor.save(edit)
    assert status == 422, failure
    assert any(issue["reason"] == "target_section_mismatch" for issue in failure["issues"])


def test_B3_10_production_start_role_does_not_establish_section_membership(editor):
    builder = line_builder()
    builder.add_production_section("other-spray", "sec-tc", "spray", ["main_color"], line_policy="same_line")
    seed_lines(editor, builder)
    edit = editor.edit("lines")
    builder.add_role("new-start", "production_start", "sp1", production_section_id="other-spray")
    edit["working_copy"]["baseline_roles"].append(builder.doc["baseline_roles"][-1])
    row = next(ra for ra in edit["working_copy"]["rule_applicability"]
               if ra["applicability_id"] == builder.fit_ids["cap_sp1"][0])
    row.update(production_section_id="other-spray", operation="spray", step_codes=["main_color"])
    status, failure = editor.save(edit)
    assert status == 422, failure
    assert any(issue["reason"] == "target_section_mismatch" and issue["object_id"] == row["applicability_id"]
               for issue in failure["issues"])


@pytest.mark.parametrize("return_relation", [False, True])
def test_B3_10_reassigned_production_relation_invalidates_unchanged_applicability(editor, return_relation):
    builder = line_builder()
    builder.add_production_section("other-spray", "sec-tc", "spray", ["main_color"], line_policy="same_line")
    if return_relation:
        builder.add_relation("rel_1sp_return", "ps_tc", "e1_sp", "return_or_transfer")
    identity = builder.fit_ids["cap_sp1"][0]
    row = next(ra for ra in builder.doc["rule_applicability"] if ra["applicability_id"] == identity)
    row.update(production_section_id="ps_tc", operation="spray", step_codes=["main_color"], review_status="draft")
    builder.select_all_confirmed()
    seed_lines(editor, builder)
    edit = editor.edit("lines")
    moved = deepcopy(edit["working_copy"])
    next(rel for rel in moved["production_relations"] if rel["relation_id"] == "rel_1sp")[
        "production_section_id"
    ] = "other-spray"
    assert not structural_issues_v2(parse_document(edit["working_copy"]))
    status, failure = editor.save({**edit, "working_copy": moved})
    assert status == 422, failure
    assert any(issue["reason"] == "target_section_mismatch" and issue["object_id"] == identity
               for issue in failure["issues"])

    write_v2_model(editor.root, editor.config, moved)
    edit.pop("working_copy")
    status, failure = editor.save({**edit, "confirm_keys": [{"type": "rule_applicability", "id": identity}]})
    assert status == 422, failure
    assert any(issue["reason"] == "target_section_mismatch" and issue["object_id"] == identity
               for issue in failure["issues"])


def test_B3_10_production_purpose_rejects_wrong_process_section_without_interval(editor):
    builder = line_builder()
    identity = builder.attach_ra(
        {"type": "purpose_permission", "id": "e1_sp", "purpose": "production"},
        "body_type", rule_ref={"id": "r-all-body_type", "version": 1}, confirmed=False,
        process_section_id="sec-tc", operation="spray", step_codes=["main_color"],
    )
    seed_lines(editor, builder)
    edit = editor.edit("lines")
    row = next(ra for ra in edit["working_copy"]["rule_applicability"] if ra["applicability_id"] == identity)
    assert row["production_section_id"] is None
    row["process_section_id"] = "sec-other"
    status, failure = editor.save({**edit, "confirm_keys": [{"type": "rule_applicability", "id": identity}]})
    assert status == 422, failure
    assert any(issue["reason"] == "target_section_mismatch" and issue["object_id"] == identity
               and issue["path"].endswith("/process_section_id") for issue in failure["issues"])


@pytest.mark.parametrize("purpose", ["storage", "transit"])
def test_B3_10_physical_purpose_rejects_wrong_process_section_on_confirm_and_publish(editor, purpose):
    builder = line_builder()
    identity = builder.attach_ra(
        {"type": "purpose_permission", "id": "e3", "purpose": purpose},
        "body_type", rule_ref={"id": "r-all-body_type", "version": 1}, process_section_id="sec-other",
    )
    row = next(ra for ra in builder.doc["rule_applicability"] if ra["applicability_id"] == identity)
    row["review_status"] = "draft"
    builder.select_all_confirmed()
    seed_lines(editor, builder)
    publication = editor.publish_request("lines")
    edit = editor.edit("lines")
    draft = edit["working_copy"]
    ra = next(ra for ra in draft["rule_applicability"] if ra["applicability_id"] == identity)
    assert ra["production_section_id"] is None
    assert not structural_issues_v2(parse_document(draft))
    ra["process_section_id"] = "sec-tc"

    def assert_section_mismatch(response):
        status, failure = response
        assert status == 422, failure
        assert any(issue["reason"] == "target_section_mismatch" and issue["object_id"] == identity
                   and issue["path"].endswith("/process_section_id") for issue in failure["issues"])

    assert_section_mismatch(editor.save({**edit, "confirm_keys": [{"type": "rule_applicability", "id": identity}]}))
    # Exercise direct publication of an already-confirmed entry in a stored draft.
    ra["review_status"] = "confirmed"
    draft["scope"]["rule_applicability_ids"].append(identity)
    write_v2_model(editor.root, editor.config, draft)
    assert_section_mismatch(editor.publish(publication))


def mark_missing(builder):
    old = next(cat for cat in builder.doc["catalogs"] if cat["catalog_id"] == "cat_bt")
    latest = deepcopy(old)
    latest.update(version=2, review_status="draft")
    next(item for item in latest["items"] if item["code"] == "MPV")["source_missing"] = True
    builder.doc["catalogs"].append(latest)


def test_B3_06_missing_rule_blocks_direct_publish_and_demotes_only_dependents(editor):
    builder = line_builder(deny_rule=True)
    mark_missing(builder)
    seed_lines(editor, builder)
    status, failure = editor.publish(editor.publish_request("lines"))
    assert status == 422, failure
    assert any(row["code"] == "SOURCE_CODE_MISSING" and row["severity"] == "error"
               and any(key.get("id") == "cat_bt" for key in row["related_objects"])
               for row in failure["issues"])

    saved_status, saved = editor.save(editor.edit("lines"))
    assert saved_status == 200, saved
    assert find_rule(parse_document(saved["working_copy"])).review_status == "draft"
    assert next(cap for cap in saved["working_copy"]["capabilities"] if cap["capability_id"] == "cap_sp1")[
        "review_status"
    ] == "confirmed"
    status, publication = editor.publish(editor.publish_request("lines"))
    assert status == 201, publication
    status, frozen = editor.release("lines", saved["revision"], download=True)
    assert status == 200
    assert json.loads(frozen)["freeze"]["admission"]["missing_code_blocks"] == []


def test_B3_06_single_catalog_side_can_witness_missing_pair_and_ambiguity():
    builder = line_builder(deny_rule=True)
    mark_missing(builder)
    builder.add_catalog("another-body", 1, "body_type", [
        {"code": "MPV", "label": "MPV", "source_kind": "source", "source_missing": False},
    ])
    builder.add_set_rule("pair", 1, "body_type_color", "allow_list",
                         codes=[{"body_type": "MPV", "color": "brand-new-color"}])
    model = builder.build()
    findings = missing_code_issues(model, build_index_v2(model))
    pair, = findings[VersionedObjectKey(type="rule", id="pair", version=1)]
    assert pair.reason == "catalog_source_code_ambiguous"
    assert {key.id for key in pair.related_objects} == {"pair", "cat_bt", "another-body"}
    pinned, = findings[VersionedObjectKey(type="rule", id="r_deny_bt", version=1)]
    assert pinned.reason == "catalog_source_code_missing"
    assert {key.id for key in pinned.related_objects} == {"r_deny_bt", "cat_bt"}


def test_B3_06_http_save_cannot_restore_code_without_evidence(editor):
    builder = line_builder(deny_rule=True)
    mark_missing(builder)
    seed_lines(editor, builder)
    draft_path = editor.root / "lines" / "draft.json"
    before = draft_path.read_bytes()
    edit = editor.edit("lines")
    catalogs = edit["working_copy"]["catalogs"]
    restored = deepcopy(next(cat for cat in catalogs if cat["version"] == 2))
    restored["version"] += 1
    next(item for item in restored["items"] if item["code"] == "MPV")["source_missing"] = False
    catalogs.append(restored)
    status, failure = editor.save(edit)
    assert status == 422, failure
    assert any(issue["path"].endswith("/source") for issue in failure["issues"])
    assert draft_path.read_bytes() == before
    store = ModelStore(editor.root, editor.config)
    assert any(issue.code == "SOURCE_CODE_MISSING" for issue in store.open_draft("lines").issues)


def test_B3_06_same_version_catalog_label_edit_is_restricted_only_over_http(editor):
    seed_lines(editor, line_builder(deny_rule=True))
    edit = editor.edit("lines")
    catalog = next(cat for cat in edit["working_copy"]["catalogs"] if cat["catalog_id"] == "cat_bt")
    catalog["items"][0]["label"] = "Updated label"
    draft_path = editor.root / "lines" / "draft.json"
    before = draft_path.read_bytes()
    status, failure = editor.save(edit)
    assert status == 422, failure
    assert draft_path.read_bytes() == before

    saved = ModelStore(editor.root, editor.config).save_draft(
        "lines", parse_document(edit["working_copy"]), expected_revision=edit["expected_revision"],
        expected_device_sha256=edit["expected_device_sha256"],
    )
    persisted = next(cat for cat in saved.working_copy.catalogs if cat.catalog_id == "cat_bt")
    assert persisted.version == catalog["version"] and persisted.items[0].label == "Updated label"


def test_B3_07_deny_to_allow_cannot_admit_coverage_outsiders():
    previous = find_rule(line_builder(deny_rule=True).build())
    current = previous.model_copy(deep=True)
    current.definition.declaration = "allow_list"
    current.definition.coverage = None
    current.definition.complete = current.definition.unlisted_denied = True
    current.definition.codes = ["SEDAN"]
    assert not _rule_expanded(previous, current)
    current.definition.codes.append("OUTSIDE")
    assert _rule_expanded(previous, current)
    assert not _rule_expanded(previous, current, current_admission=False)


def test_B3_07_d3_compares_allowed_and_denied_domains():
    baseline = find_rule(line_builder(deny_rule=True).build())
    baseline.definition.coverage.codes = ["MPV", "SEDAN"]
    equivalent = baseline.model_copy(deep=True)
    equivalent.definition.coverage.codes.append("SUV")
    assert not _rule_expanded(baseline, equivalent)
    assert _rule_expanded(baseline, equivalent, current_admission=False)
    equivalent.definition.coverage.codes.append("NEW")
    assert _rule_expanded(baseline, equivalent)

    allow = baseline.model_copy(deep=True)
    allow.definition.declaration = "allow_list"
    allow.definition.codes = ["SEDAN"]
    allow.definition.complete = True
    assert not _rule_expanded(allow, baseline)
    assert not _rule_expanded(baseline, allow.model_copy(update={
        "definition": allow.definition.model_copy(update={"unlisted_denied": True}),
    }))
    flag_only = allow.model_copy(deep=True)
    flag_only.definition.complete = False
    assert not _rule_expanded(allow, flag_only)
    strict = allow.model_copy(deep=True)
    strict.definition.unlisted_denied = True
    assert _rule_expanded(strict, allow)


def test_B3_07_d3_detects_expansion_in_incomparable_domains():
    baseline = find_rule(line_builder(deny_rule=True).build())
    baseline.definition.coverage.codes = ["MPV", "SEDAN"]
    allow = baseline.model_copy(deep=True)
    allow.definition.declaration = "allow_list"
    allow.definition.coverage = None
    allow.definition.codes = ["MPV"]
    assert _rule_expanded(allow, baseline)

    moved_coverage = baseline.model_copy(deep=True)
    moved_coverage.definition.coverage.codes = ["MPV", "OTHER"]
    assert _rule_expanded(baseline, moved_coverage)

    swapped_denials = baseline.model_copy(deep=True)
    swapped_denials.definition.coverage = None
    baseline.definition.coverage = None
    swapped_denials.definition.codes = ["SUV", "OTHER"]
    assert _rule_expanded(baseline, swapped_denials)


def test_B3_07_versioned_rule_migration_and_no_in_place_rewrite(editor):
    builder = line_builder(deny_rule=True)
    seed_lines(editor, builder)
    edit = editor.edit("lines")
    draft = edit["working_copy"]
    original = next(rule for rule in draft["rules"] if rule["rule_id"] == "r_deny_bt")
    original["definition"]["codes"] = ["SUV"]
    assert editor.save(edit)[0] == 422
    edit = editor.edit("lines")
    draft = edit["working_copy"]
    original = next(rule for rule in draft["rules"] if rule["rule_id"] == "r_deny_bt")
    newer = deepcopy(original)
    newer.update(version=2, review_status="draft")
    newer["definition"]["codes"] = ["SUV", "MPV", "SEDAN"]
    draft["rules"].append(newer)
    ra = next(row for row in draft["rule_applicability"] if row["applicability_id"] == builder.deny_ra)
    ra["rule_ref"]["version"] = 2
    status, saved = editor.save(edit)
    assert status == 200, saved
    assert original in saved["working_copy"]["rules"]
    assert next(row for row in saved["working_copy"]["rule_applicability"]
                if row["applicability_id"] == builder.deny_ra)["review_status"] == "draft"


def test_B3_07_local_rule_versions_cannot_attach_to_different_targets(editor):
    builder = line_builder()
    builder.add_set_rule("local-fit", 1, "body_type", source_kind="local")
    builder.attach_ra({"type": "capability", "id": "cap_sp1"}, "body_type",
                      rule_ref={"id": "local-fit", "version": 1})
    seed_lines(editor, builder)
    builder.add_set_rule("local-fit", 2, "body_type", source_kind="local", confirmed=False)
    builder.attach_ra({"type": "capability", "id": "cap_sp2"}, "body_type",
                      rule_ref={"id": "local-fit", "version": 2}, confirmed=False)
    edit = editor.edit("lines")
    edit["working_copy"] = builder.doc
    status, failure = editor.save(edit)
    assert status == 422, failure
    assert any(issue["reason"] == "local_rule_multiple_targets" for issue in failure["issues"])


def test_B3_11_B3_12_resource_version_is_atomic_and_confirm_checks_metering(editor):
    builder = line_builder()
    seed_lines(editor, builder)
    edit = editor.edit("lines")
    draft = edit["working_copy"]
    resource = draft["resources"][0]
    resource["version"] = 2
    resource["metering"]["node_id"] = "buf3"
    draft["scope"]["resource_refs"] = []
    path = editor.root / "lines" / "draft.json"
    before = path.read_bytes()
    assert editor.save(edit)[0] == 422 and path.read_bytes() == before
    for row in draft["purpose_permissions"]:
        for ref in row["resource_refs"]:
            ref["version"] = 2
    status, saved = editor.save(edit)
    assert status == 200, saved
    assert [res["version"] for res in saved["working_copy"]["resources"]] == [2]
    assert saved["working_copy"]["resources"][0]["review_status"] == "draft"
    request = editor.edit("lines")
    request.pop("working_copy")
    request["confirm_keys"] = [{"type": "resource", "id": "res1", "version": 2}]
    status, reviewed = editor.save(request)
    assert status == 200, reviewed
    assert request["confirm_keys"][0] in reviewed["review_result"]["rejected_confirm_keys"]
    assert any(i["reason"] == "boundary_resource_expansion" for i in reviewed["issues"])


def test_B3_11_two_branches_share_metering_domain_and_edge_validation():
    builder = line_builder()
    builder.add_edge("other-in", "sand1", "buf3", route_status="blocked")
    resource = builder.doc["resources"][0]
    resource["targets"].append({"type": "edge", "id": "other-in"})
    builder.doc["edges"][-1]["resource_refs"].append({"id": "res1", "version": 1})
    resource["metering"] = {"kind": "in_edges", "node_id": "buf3", "edge_ids": ["e3", "other-in"]}
    draft = builder.build()
    assert not structural_issues_v2(draft)
    res = draft.resources[0]
    assert {resource_crossing_key(res, "crossing-1") for _ in res.metering.edge_ids} == {("res1", "crossing-1")}
    assert resource_crossing_key(res, "crossing-2") != resource_crossing_key(res, "crossing-1")
    res.metering.kind = "out_edges"
    assert "metering_edge_direction_mismatch" in {issue.reason for issue in structural_issues_v2(draft)}
    res.metering.edge_ids.clear()
    assert "metering_edges_required" in {issue.reason for issue in structural_issues_v2(draft)}


def test_B3_11_cannot_add_or_confirm_two_versions_of_new_resource_id(editor):
    builder = line_builder()
    seed_lines(editor, builder)
    for version in (1, 2):
        builder.add_resource("new-meter", version, "throughput", targets=[{"type": "node", "id": "hub3"}],
                             metering={"kind": "node", "node_id": "hub3", "edge_ids": []}, confirmed=False)
    edit = editor.edit("lines")
    edit["working_copy"] = builder.doc
    status, failure = editor.save(edit)
    assert status == 422 and any(issue["reason"] == "invalid_version_change" for issue in failure["issues"])
    assert all(res["resource_id"] != "new-meter" for res in editor.open("lines")["working_copy"]["resources"])
    seed_lines(editor, builder)
    request = editor.edit("lines")
    request.pop("working_copy")
    request["confirm_keys"] = [{"type": "resource", "id": "new-meter", "version": version} for version in (1, 2)]
    status, saved = editor.save(request)
    assert status == 200 and saved["review_result"]["confirmed_keys"] == []
    assert saved["review_result"]["rejected_confirm_keys"] == request["confirm_keys"]


def test_B3_12_reused_resource_applicability_preserves_all_prior_versions(tmp_path):
    store, root, config, digest = _store(tmp_path)

    def resource_version(version, codes):
        builder = line_builder()
        builder.doc["revision"] = version
        builder.doc["resources"][0]["version"] = version
        for row in builder.doc["purpose_permissions"]:
            for ref in row["resource_refs"]:
                ref["version"] = version
        rule_id = f"res-fit-{version}"
        builder.add_set_rule(rule_id, 1, "body_type", "allow_list", codes=codes)
        builder.attach_ra({"type": "resource", "id": "res1", "version": version}, "body_type",
                          rule_ref={"id": rule_id, "version": 1}, applicability_id="resource-fit")
        return builder.select_all_confirmed().build()

    for version, codes in [(1, ["A", "B"]), (2, ["A"])]:
        write_v2_model(root, config, resource_version(version, codes), reset=False)
        store.publish("lines", version, expected_device_sha256=digest)
    widened = resource_version(3, ["A", "B"])
    write_v2_model(root, config, widened, reset=False)
    reopened = ModelStore(root, config)
    with pytest.raises(TopologyError) as failure:
        reopened.publish("lines", 3, expected_device_sha256=digest)
    witnessed = [item for item in failure.value.issues if item.reason == "boundary_rule_applicability_expansion"]
    assert any(VersionedObjectKey(type="resource", id="res1", version=2) in item.related_objects
               for item in witnessed)

    clear_scope_v2(widened.scope)
    widened.resources[0].review_status = "draft"
    write_v2_model(root, config, widened, reset=False)
    key = VersionedObjectKey(type="resource", id="res1", version=3)
    declined = reopened.save_draft("lines", expected_revision=3, expected_device_sha256=digest, confirm_keys=[key])
    assert key in declined.review_result.rejected_confirm_keys
    assert any(item.reason == "boundary_rule_applicability_expansion" for item in declined.issues)


def test_B3_12_narrow_deny_complement_can_confirm_resource_with_empty_scope(tmp_path):
    store, root, cfg, digest = _store(tmp_path)
    builder = line_builder(deny_rule=True)
    builder.add_set_rule("resource-fit", 1, "body_type", "allow_list", codes=["SEDAN"])
    builder.attach_ra({"type": "resource", "id": "res1", "version": 1}, "body_type",
                      rule_ref={"id": "resource-fit", "version": 1})
    write_v2_model(root, cfg, builder.select_all_confirmed().build())
    store.publish("lines", 1, expected_device_sha256=digest)

    builder.add_set_rule("resource-fit", 2, "body_type", "deny_list", codes=["SUV", "MPV"],
                         coverage={"catalog_refs": [{"id": "cat_bt", "version": 1}],
                                   "codes": ["SUV", "MPV", "SEDAN"]})
    draft = builder.build()
    draft.revision = 2
    draft.resources[0].version = 2
    draft.resources[0].review_status = "draft"
    for row in draft.purpose_permissions:
        row.resource_refs = [ref.model_copy(update={"version": 2}) for ref in row.resource_refs]
    ra = next(row for row in draft.rule_applicability if row.target.type == "resource")
    key = VersionedObjectKey(type="resource", id="res1", version=2)
    ra.target = RuleApplicabilityTargetResourceKey(type="resource", id="res1", version=2)
    ra.rule_ref = ra.rule_ref.model_copy(update={"version": 2})
    clear_scope_v2(draft.scope)
    write_v2_model(root, cfg, draft, reset=False)
    saved = store.save_draft("lines", expected_revision=2, expected_device_sha256=digest, confirm_keys=[key])
    assert key in saved.review_result.confirmed_keys, saved.issues


def refresh_body_type_catalog(editor, model_id):
    edit = editor.edit(model_id)
    request = {
        "edit": edit, "targets": {"body_type": {"mode": "existing", "catalog_id": "cat_bt"}},
        "input": {"kind": "csv", "text": "kind,code,label\nbody_type,SUV,SUV\nbody_type,MPV,MPV\n"
                  "body_type,SEDAN,SEDAN\nbody_type,NEW,New\n"},
    }
    status, preview = editor.http("POST", "/api/model/catalogs/preview", request)
    assert status == 200, preview
    status, saved = editor.save({**edit, "working_copy": preview["candidate"]})
    assert status == 200, saved
    assert any(cat["catalog_id"] == "cat_bt" and cat["version"] == 2 for cat in saved["working_copy"]["catalogs"])


def migrate_deny_rule(draft, applicability_id):
    rule = deepcopy(next(rule for rule in draft["rules"] if rule["rule_id"] == "r_deny_bt"))
    rule["version"] = 2
    rule["definition"]["coverage"]["catalog_refs"][0]["version"] = 2
    draft["rules"].append(rule)
    ra = next(row for row in draft["rule_applicability"] if row["applicability_id"] == applicability_id)
    ra["rule_ref"]["version"] = 2


def test_B3_13_captured_legacy_projections_and_restart(editor, tmp_path):
    projections = json.loads((FIXTURES / "b3-legacy_projections.json").read_bytes())

    def assert_frozen_projection(server, model, payload, expected):
        status, replay_bytes = server.release(model.model_id, model.revision, download=True)
        assert (status, replay_bytes) == (200, payload)
        checked = validate_model(replay_bytes, operation="replay")
        assert checked.can_publish and checked.model is not None
        assert checked.checklist.model_dump(mode="json") == expected["checklist"]
        if model.schema_version == "2.0":
            assert "admission" not in checked.model.freeze.model_dump(mode="json")
            assert [view.model_dump(mode="json") for view in checked.permits] == expected["permits"]
            assert [key.model_dump(mode="json") for key in checked.dependency_keys] == expected["dependency_keys"]
        else:
            assert sorted(checked.permitted_edge_ids) == expected["permit"]["edges"]
            assert sorted(checked.permitted_node_ids) == expected["permit"]["nodes"]

    frozen = []
    editor.config.write_bytes(LINE_DEV)
    for filename, expected in projections.items():
        payload = (FIXTURES / filename).read_bytes()
        assert sha256(payload).hexdigest() == expected["sha256"]
        model = parse_document(payload)
        model_dir = editor.root / model.model_id / "releases"
        model_dir.mkdir(parents=True, exist_ok=True)
        (model_dir / f"{model.revision}.json").write_bytes(payload)
        frozen.append((model, payload, expected))
        assert_frozen_projection(editor, model, payload, expected)
        if model.schema_version == "2.0":
            builder = line_builder(deny_rule=True)
            builder.doc.update(model_id=model.model_id, revision=model.revision + 1)
            write_v2_model(editor.root, editor.config, builder.build(), reset=False)
            refresh_body_type_catalog(editor, model.model_id)
            assert_frozen_projection(editor, model, payload, expected)
            edit = editor.edit(model.model_id)
            draft = edit["working_copy"]
            migrate_deny_rule(draft, builder.deny_ra)
            assert draft["resources"][0]["metering"]["node_id"] != "buf3"
            draft["resources"][0].update(version=2, metering={"kind": "node", "node_id": "buf3", "edge_ids": []})
            draft["scope"]["resource_refs"] = []
            for purpose in draft["purpose_permissions"]:
                for ref in purpose["resource_refs"]:
                    ref["version"] = 2
            status, saved = editor.save(edit)
            assert status == 200, saved
            assert saved["revision"] > edit["expected_revision"]
            assert saved["working_copy"]["resources"][0]["metering"]["node_id"] == "buf3"
            assert next(row for row in saved["working_copy"]["rule_applicability"]
                        if row["applicability_id"] == builder.deny_ra)["rule_ref"]["version"] == 2
            assert_frozen_projection(editor, model, payload, expected)

    with running_editor(editor.root, tmp_path / "unused-device.json", tmp_path / "static") as restarted:
        for fixture in frozen:
            assert_frozen_projection(restarted, *fixture)


def test_B3_13_current_freeze_admission_is_recomputed(tmp_path):
    store, root, cfg, digest = _store(tmp_path)
    builder = line_builder()
    write_v2_model(root, cfg, builder.build())
    release = store.publish("lines", 1, expected_device_sha256=digest)
    assert release.freeze.admission is not None
    assert ModelStore(root, tmp_path / "absent-device.json").load_release("lines", 1) == release
    raw = release.model_dump(mode="json")
    raw["freeze"]["admission"]["missing_code_blocks"] = [
        issue_v2("SOURCE_CODE_MISSING", "rule", "fake", "/rules", "Unexpected code", "Check code").model_dump(mode="json"),
    ]
    raw["freeze"]["content_sha256"] = compute_release_v2_content_sha256(raw)
    assert any(issue.path == "/freeze/admission/missing_code_blocks"
               for issue in validate_model(raw, operation="replay").issues)


def test_B3_13_current_release_roundtrip_after_catalog_rule_and_metering_edits(editor, tmp_path):
    builder = line_builder(deny_rule=True)
    seed_lines(editor, builder)
    assert editor.publish(editor.publish_request("lines"))[0] == 201
    before = editor.release("lines", 1, download=True)
    initial = validate_model(before[1], operation="replay")
    assert before[0] == 200 and initial.can_publish
    refresh_body_type_catalog(editor, "lines")
    edit = editor.edit("lines")
    draft = edit["working_copy"]
    migrate_deny_rule(draft, builder.deny_ra)
    draft["resources"][0].update(version=2, metering={"kind": "node", "node_id": "buf3", "edge_ids": []})
    draft["scope"]["resource_refs"] = []
    for purpose in draft["purpose_permissions"]:
        for ref in purpose["resource_refs"]:
            ref["version"] = 2
    status, saved = editor.save(edit)
    assert status == 200, saved
    assert saved["working_copy"]["resources"][0]["metering"]["node_id"] == "buf3"
    assert next(row for row in saved["working_copy"]["rule_applicability"]
                if row["applicability_id"] == builder.deny_ra)["rule_ref"]["version"] == 2
    with running_editor(editor.root, tmp_path / "unused-device.json", tmp_path / "static") as restarted:
        assert restarted.release("lines", 1, download=True) == before
        replay = validate_model(restarted.release("lines", 1, download=True)[1], operation="replay")
        assert replay.can_publish and replay.checklist == initial.checklist
        assert replay.permits == initial.permits and len(replay.permits) == 4
        assert replay.dependency_keys == initial.dependency_keys


def test_B3_13_nonempty_boundary_vouchers_frozen_and_recomputed(tmp_path):
    store, root, cfg, digest = _store(tmp_path)
    builder = line_builder(deny_rule=True)
    write_v2_model(root, cfg, builder.build())
    store.publish("lines", 1, expected_device_sha256=digest)
    draft = store.open_draft("lines").working_copy.model_dump(mode="python")
    next(cap for cap in draft["capabilities"] if cap["capability_id"] == "cap_sp1")["step_codes"].append("blacktop")
    draft["revision"] = 2
    write_v2_model(root, cfg, recontext(draft, "ctx-B"), reset=False)
    release = store.publish("lines", 2, expected_device_sha256=digest)
    vouchers = release.freeze.admission.boundary_vouchers
    assert vouchers and any(voucher.key.id == "cap_sp1" for voucher in vouchers)
    assert ModelStore(root, tmp_path / "unused.json").load_release("lines", 2).freeze.admission.boundary_vouchers == vouchers
    altered = release.model_dump(mode="json")
    altered["freeze"]["admission"]["boundary_vouchers"] = []
    altered["freeze"]["content_sha256"] = compute_release_v2_content_sha256(altered)
    checked = validate_model(altered, operation="replay")
    assert not checked.can_publish
    assert any(issue.path == "/freeze/admission/boundary_vouchers" for issue in checked.issues)
