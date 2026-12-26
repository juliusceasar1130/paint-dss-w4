"""Reusable synthetic 2.0 model builders for offline B1-01..B1-12 acceptance tests."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import shutil
from typing import Any

from psis.topology import (
    DraftV2,
    ModelStore,
    encode_document,
    load_device_index,
    parse_document,
)


CTX = "baseline-A"
AS_OF = "2026-12-22"
EFF = "2026-12-01"
OWNER = "测试核对人"


def ev(locator: str, *, source: str = "离线合成工艺规范", version: str = "v1") -> dict[str, str]:
    return {"source": source, "version_or_date": version, "locator": locator}


def rev_fields(
    *,
    confirmed: bool = True,
    context: str | None = CTX,
    effective_from: str | None = EFF,
    owner: str | None = OWNER,
    locator: str = "item",
) -> dict[str, Any]:
    if not confirmed:
        return {
            "review_status": "draft",
            "owner": owner,
            "effective_from": effective_from,
            "context": context,
            "evidence": [ev(locator)] if locator else [],
        }
    return {
        "review_status": "confirmed",
        "owner": owner,
        "effective_from": effective_from,
        "context": context,
        "evidence": [ev(locator)],
    }


def make_device_config(rows: list[dict[str, Any]]) -> bytes:
    return json.dumps({"config": {"SYN": rows}}, ensure_ascii=False, indent=2).encode("utf-8")


def write_v2_model(
    root: Path, device_config: Path, draft: DraftV2 | dict[str, Any], *, reset: bool = True
) -> Path:
    model = draft if isinstance(draft, DraftV2) else parse_document(draft)
    directory = ModelStore(root, device_config).model_directory(model.model_id)
    if reset and directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "draft.json").write_bytes(encode_document(model))
    (directory / "revision.counter").write_bytes(f"{model.revision}\n".encode("ascii"))
    return directory


class V2Builder:
    """Fluent builder for structurally valid synthetic 2.0 drafts."""

    def __init__(
        self,
        model_id: str,
        device_bytes: bytes,
        *,
        context: str = CTX,
        as_of: str = AS_OF,
        revision: int = 1,
        name: str = "合成2.0模型",
    ):
        snap = load_device_index(device_bytes)
        self.context = context
        self.as_of = as_of
        self.doc: dict[str, Any] = {
            "schema_version": "2.0",
            "document_type": "draft",
            "model_id": model_id,
            "name": name,
            "revision": revision,
            "updated_at": "2026-12-22T00:00:00Z",
            "device_sha256": snap.sha256,
            "device_index": [r.model_dump() for r in snap.rows],
            "nodes": [],
            "edges": [],
            "groups": [],
            "mappings": [],
            "excluded_keys": [],
            "process_sections": [],
            "capabilities": [],
            "purpose_permissions": [],
            "production_sections": [],
            "baseline_roles": [],
            "production_relations": [],
            "pvc_oven_modes": [],
            "rule_applicability": [],
            "rules": [],
            "catalogs": [],
            "resources": [],
            "scope": {
                "purpose": "candidate",
                "context": context,
                "as_of": as_of,
                "node_ids": [],
                "edge_ids": [],
                "mapping_ids": [],
                "purpose_keys": [],
                "capability_ids": [],
                "production_section_ids": [],
                "baseline_role_ids": [],
                "production_relation_ids": [],
                "pvc_oven_node_ids": [],
                "rule_applicability_ids": [],
                "rule_refs": [],
                "catalog_refs": [],
                "resource_refs": [],
            },
            "baseline": {
                "pre_start_ids": [],
                "spray_ids": [],
                "stopped_spray_ids": [],
                "conditional_edge_ids": [],
                "conditional_purposes": [],
            },
            "layout": {
                "nodes": {},
                "groups": {},
                "viewport": {"x": 0.0, "y": 0.0, "zoom": 1.0},
                "background": None,
            },
            "migration": None,
            "baseline_boundary": {
                "context": context,
                "as_of": as_of,
                "source_revision": None,
                "verification": "verified",
                "entries": [],
            },
        }
        self._ra_counter = 0

    def add_section(self, section_id: str, kind: str, name: str | None = None) -> V2Builder:
        self.doc["process_sections"].append({
            "section_id": section_id,
            "name": name or section_id,
            "kind": kind,
        })
        return self

    def add_node(
        self,
        node_id: str,
        *,
        kind: str = "process",
        line: str | None = None,
        binding_status: str = "not_required",
        note: str = "合成逻辑节点",
        process_section_id: str | None = None,
        confirmed: bool = True,
        x: float = 0.0,
        y: float = 0.0,
    ) -> V2Builder:
        self.doc["nodes"].append({
            "node_id": node_id,
            "name": node_id,
            "kind": kind,
            "group_id": None,
            "line": line,
            "binding_status": binding_status,
            "note": note,
            "process_section_id": process_section_id,
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"node:{node_id}"),
        })
        self.doc["layout"]["nodes"][node_id] = {"x": x, "y": y}
        return self

    def add_mapping(
        self,
        mapping_id: str,
        node_id: str,
        process_area: str,
        *,
        mode: str = "all",
        selected_keys: list[dict[str, str]] | None = None,
        confirmed: bool = True,
    ) -> V2Builder:
        self.doc["mappings"].append({
            "mapping_id": mapping_id,
            "node_id": node_id,
            "process_area": process_area,
            "mode": mode,
            "selected_keys": selected_keys or [],
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"mapping:{mapping_id}"),
        })
        return self

    def add_capability(
        self,
        capability_id: str,
        node_id: str,
        kind: str,
        *,
        operation: str | None = None,
        step_codes: list[str] | None = None,
        exit_paths: list[dict[str, Any]] | None = None,
        confirmed: bool = True,
    ) -> V2Builder:
        self.doc["capabilities"].append({
            "capability_id": capability_id,
            "node_id": node_id,
            "kind": kind,
            "operation": operation,
            "step_codes": step_codes or [],
            "rule_applicability_ids": [],
            "resource_refs": [],
            "exit_paths": exit_paths or [],
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"cap:{capability_id}"),
        })
        return self

    def add_edge(
        self,
        edge_id: str,
        from_id: str,
        to_id: str,
        *,
        kind: str = "forward",
        route_status: str = "purpose_restricted",
        prod_caps: list[str] | None = None,
        stor_caps: list[str] | None = None,
        trans_caps: list[str] | None = None,
        channel_identity: dict[str, Any] | None = None,
        confirmed: bool = True,
        note: str = "",
    ) -> V2Builder:
        self.doc["edges"].append({
            "edge_id": edge_id,
            "from_id": from_id,
            "to_id": to_id,
            "kind": kind,
            "route_status": route_status,
            "note": note,
            "rule_applicability_ids": [],
            "resource_refs": [],
            "production_capability_ids": prod_caps or [],
            "storage_capability_ids": stor_caps or [],
            "transit_capability_ids": trans_caps or [],
            "channel_identity": channel_identity,
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"edge:{edge_id}"),
        })
        return self

    def add_purpose(
        self,
        edge_id: str,
        purpose: str,
        route_status: str,
        *,
        capability_ids: list[str] | None = None,
        confirmed: bool = True,
    ) -> V2Builder:
        self.doc["purpose_permissions"].append({
            "edge_id": edge_id,
            "purpose": purpose,
            "route_status": route_status,
            "capability_ids": capability_ids or [],
            "rule_applicability_ids": [],
            "resource_refs": [],
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"pp:{edge_id}:{purpose}"),
        })
        return self

    def add_production_section(
        self,
        production_section_id: str,
        process_section_id: str,
        operation: str,
        step_codes: list[str],
        *,
        line_policy: str = "same_line",
        confirmed: bool = True,
    ) -> V2Builder:
        self.doc["production_sections"].append({
            "production_section_id": production_section_id,
            "process_section_id": process_section_id,
            "operation": operation,
            "step_codes": step_codes,
            "line_policy": line_policy,
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"ps:{production_section_id}"),
        })
        return self

    def add_role(
        self,
        role_id: str,
        kind: str,
        node_id: str,
        *,
        production_section_id: str | None = None,
        edge_id: str | None = None,
        mapping_ids: list[str] | None = None,
        confirmed: bool = True,
        evidence_list: list[dict[str, str]] | None = None,
    ) -> V2Builder:
        rf = rev_fields(confirmed=confirmed, context=self.context, locator=f"role:{role_id}")
        if evidence_list is not None:
            rf["evidence"] = evidence_list
        self.doc["baseline_roles"].append({
            "role_id": role_id,
            "kind": kind,
            "production_section_id": production_section_id,
            "node_id": node_id,
            "edge_id": edge_id,
            "mapping_ids": mapping_ids or [],
            **rf,
        })
        return self

    def add_relation(
        self,
        relation_id: str,
        production_section_id: str,
        edge_id: str,
        kind: str = "forward",
        *,
        confirmed: bool = True,
    ) -> V2Builder:
        self.doc["production_relations"].append({
            "relation_id": relation_id,
            "production_section_id": production_section_id,
            "edge_id": edge_id,
            "kind": kind,
            "rule_applicability_ids": [],
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"rel:{relation_id}"),
        })
        return self

    def add_pvc_oven(
        self,
        node_id: str,
        configuration: str,
        *,
        exit_paths: list[dict[str, Any]] | None = None,
        confirmed: bool = True,
    ) -> V2Builder:
        self.doc["pvc_oven_modes"].append({
            "node_id": node_id,
            "configuration": configuration,
            "rule_applicability_ids": [],
            "exit_paths": exit_paths or [],
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"pvc:{node_id}:{configuration}"),
        })
        return self

    def add_catalog(
        self,
        catalog_id: str,
        version: int,
        kind: str,
        items: list[dict[str, Any]],
        *,
        confirmed: bool = True,
    ) -> V2Builder:
        self.doc["catalogs"].append({
            "catalog_id": catalog_id,
            "version": version,
            "kind": kind,
            "source": ev(f"cat-src:{catalog_id}:v{version}"),
            "items": items,
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"cat:{catalog_id}:v{version}"),
        })
        return self

    def add_set_rule(
        self,
        rule_id: str,
        version: int,
        dimension: str,
        declaration: str = "all_allowed_confirmed",
        *,
        codes: list[Any] | None = None,
        complete: bool = False,
        unlisted_denied: bool = False,
        coverage: dict[str, Any] | None = None,
        source_kind: str = "shared",
        confirmed: bool = True,
    ) -> V2Builder:
        self.doc["rules"].append({
            "rule_id": rule_id,
            "version": version,
            "source_kind": source_kind,
            "source": ev(f"rule-src:{rule_id}:v{version}"),
            "kind": "set",
            "definition": {
                "dimension": dimension,
                "declaration": declaration,
                "codes": codes or [],
                "complete": complete,
                "unlisted_denied": unlisted_denied,
                "coverage": coverage,
            },
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"rule:{rule_id}:v{version}"),
        })
        return self

    def add_condition_rule(
        self,
        rule_id: str,
        version: int,
        condition_key: str,
        statement: str,
        required_inputs: list[str] | None = None,
        *,
        source_kind: str = "local",
        confirmed: bool = True,
    ) -> V2Builder:
        self.doc["rules"].append({
            "rule_id": rule_id,
            "version": version,
            "source_kind": source_kind,
            "source": ev(f"rule-src:{rule_id}:v{version}"),
            "kind": "condition",
            "definition": {
                "condition_key": condition_key,
                "statement": statement,
                "required_inputs": required_inputs or [],
            },
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"rule:{rule_id}:v{version}"),
        })
        return self

    def attach_ra(
        self,
        target: dict[str, Any],
        condition_key: str,
        *,
        status: str = "applicable",
        rule_ref: dict[str, Any] | None = None,
        applicability_id: str | None = None,
        process_section_id: str | None = None,
        production_section_id: str | None = None,
        operation: str | None = None,
        step_codes: list[str] | None = None,
        confirmed: bool = True,
        exit_path_index: int | None = None,
    ) -> str:
        self._ra_counter += 1
        raid = applicability_id or f"ra-{self._ra_counter}"
        self.doc["rule_applicability"].append({
            "applicability_id": raid,
            "target": target,
            "process_section_id": process_section_id,
            "production_section_id": production_section_id,
            "operation": operation,
            "step_codes": step_codes or [],
            "condition_key": condition_key,
            "status": status,
            "rule_ref": rule_ref,
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"ra:{raid}"),
        })
        # Maintain bidirectional reverse reference
        t = target["type"]
        if t == "capability":
            obj = next(c for c in self.doc["capabilities"] if c["capability_id"] == target["id"])
            if exit_path_index is not None:
                obj["exit_paths"][exit_path_index]["rule_applicability_ids"].append(raid)
            else:
                obj["rule_applicability_ids"].append(raid)
        elif t == "pvc_oven_mode":
            obj = next(m for m in self.doc["pvc_oven_modes"] if m["node_id"] == target["id"])
            if exit_path_index is not None:
                obj["exit_paths"][exit_path_index]["rule_applicability_ids"].append(raid)
            else:
                obj["rule_applicability_ids"].append(raid)
        elif t == "edge":
            obj = next(e for e in self.doc["edges"] if e["edge_id"] == target["id"])
            obj["rule_applicability_ids"].append(raid)
        elif t == "purpose_permission":
            obj = next(
                p for p in self.doc["purpose_permissions"]
                if p["edge_id"] == target["id"] and p["purpose"] == target["purpose"]
            )
            obj["rule_applicability_ids"].append(raid)
        elif t == "production_relation":
            obj = next(r for r in self.doc["production_relations"] if r["relation_id"] == target["id"])
            obj["rule_applicability_ids"].append(raid)
        elif t == "resource":
            obj = next(
                r for r in self.doc["resources"]
                if r["resource_id"] == target["id"] and r["version"] == target["version"]
            )
            obj["rule_applicability_ids"].append(raid)
        return raid

    def add_all_allowed_base_rules(self) -> V2Builder:
        """Add shared all_allowed_confirmed set rules for all 4 dimensions."""
        for dim in ("body_type", "color", "body_type_color", "carrier_type"):
            rid = f"r-all-{dim}"
            if not any(r["rule_id"] == rid and r["version"] == 1 for r in self.doc["rules"]):
                self.add_set_rule(rid, 1, dim, "all_allowed_confirmed")
        return self

    def attach_fit_rules(self, target: dict[str, Any], *, dims: tuple[str, ...] = ("body_type", "carrier_type")) -> list[str]:
        self.add_all_allowed_base_rules()
        return [
            self.attach_ra(target, dim, status="applicable", rule_ref={"id": f"r-all-{dim}", "version": 1})
            for dim in dims
        ]

    def add_resource(
        self,
        resource_id: str,
        version: int,
        kind: str,
        targets: list[dict[str, Any]],
        *,
        metering: dict[str, Any] | None = None,
        position_mapping_ids: list[str] | None = None,
        confirmed: bool = True,
        name: str | None = None,
    ) -> V2Builder:
        self.doc["resources"].append({
            "resource_id": resource_id,
            "version": version,
            "name": name or resource_id,
            "kind": kind,
            "targets": targets,
            "metering": metering,
            "rule_applicability_ids": [],
            "position_mapping_ids": position_mapping_ids or [],
            **rev_fields(confirmed=confirmed, context=self.context, locator=f"res:{resource_id}:v{version}"),
        })
        ref = {"id": resource_id, "version": version}
        for t in targets:
            if t["type"] == "edge":
                e = next(x for x in self.doc["edges"] if x["edge_id"] == t["id"])
                e["resource_refs"].append(ref)
            elif t["type"] == "capability":
                c = next(x for x in self.doc["capabilities"] if x["capability_id"] == t["id"])
                c["resource_refs"].append(ref)
            elif t["type"] == "purpose_permission":
                p = next(
                    x for x in self.doc["purpose_permissions"]
                    if x["edge_id"] == t["id"] and x["purpose"] == t["purpose"]
                )
                p["resource_refs"].append(ref)
        return self

    def select_all_confirmed(self) -> V2Builder:
        """Select every currently confirmed object in the document into scope."""
        s = self.doc["scope"]
        s["purpose"] = "confirmed"
        s["node_ids"] = [n["node_id"] for n in self.doc["nodes"] if n["review_status"] == "confirmed"]
        s["edge_ids"] = [e["edge_id"] for e in self.doc["edges"] if e["review_status"] == "confirmed"]
        s["mapping_ids"] = [m["mapping_id"] for m in self.doc["mappings"] if m["review_status"] == "confirmed"]
        s["purpose_keys"] = [
            {"edge_id": p["edge_id"], "purpose": p["purpose"]}
            for p in self.doc["purpose_permissions"]
            if p["review_status"] == "confirmed"
            and next(e for e in self.doc["edges"] if e["edge_id"] == p["edge_id"])["route_status"]
            == "purpose_restricted"
        ]
        s["capability_ids"] = [c["capability_id"] for c in self.doc["capabilities"] if c["review_status"] == "confirmed"]
        s["production_section_ids"] = [
            ps["production_section_id"]
            for ps in self.doc["production_sections"]
            if ps["review_status"] == "confirmed"
        ]
        s["baseline_role_ids"] = [r["role_id"] for r in self.doc["baseline_roles"] if r["review_status"] == "confirmed"]
        s["production_relation_ids"] = [
            r["relation_id"] for r in self.doc["production_relations"] if r["review_status"] == "confirmed"
        ]
        s["pvc_oven_node_ids"] = [m["node_id"] for m in self.doc["pvc_oven_modes"] if m["review_status"] == "confirmed"]
        s["rule_applicability_ids"] = [
            ra["applicability_id"]
            for ra in self.doc["rule_applicability"]
            if ra["review_status"] == "confirmed"
        ]
        s["rule_refs"] = [
            {"id": r["rule_id"], "version": r["version"]}
            for r in self.doc["rules"]
            if r["review_status"] == "confirmed"
        ]
        s["catalog_refs"] = [
            {"id": c["catalog_id"], "version": c["version"]}
            for c in self.doc["catalogs"]
            if c["review_status"] == "confirmed"
        ]
        s["resource_refs"] = [
            {"id": r["resource_id"], "version": r["version"]}
            for r in self.doc["resources"]
            if r["review_status"] == "confirmed"
        ]
        return self

    def build(self) -> DraftV2:
        doc = parse_document(self.doc)
        assert isinstance(doc, DraftV2)
        return doc


def dir_digest_map(directory: Path) -> dict[str, str]:
    """Return sorted relative_path -> sha256 map for every file in a directory."""
    if not directory.exists():
        return {}
    return {
        str(p.relative_to(directory)).replace("\\", "/"): sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


def assert_all_four_permits_empty(val) -> None:
    """Assert permitted/production/storage/transit views all have empty nodes & edges."""
    assert len(val.permits) == 4
    assert [pv.view for pv in val.permits] == ["permitted", "production", "storage", "transit"]
    for pv in val.permits:
        assert pv.node_ids == [], f"{pv.view} node_ids not empty: {pv.node_ids}"
        assert pv.edge_ids == [], f"{pv.view} edge_ids not empty: {pv.edge_ids}"


_FIXTURES_DIR = Path(__file__).parent / "fixtures" / "topology"


def demo_v2_dict(device_bytes: bytes | None = None, *, model_id: str = "demo", revision: int = 4) -> dict[str, Any]:
    """2.0 counterpart of demo_draft.json preserving exact nodes/edges/groups/mappings/layout."""
    raw_dev = device_bytes if device_bytes is not None else (_FIXTURES_DIR / "demo_device.json").read_bytes()
    b = V2Builder(model_id, raw_dev, context="demo", as_of="2026-12-12", revision=revision, name="脱敏交接")
    b.add_section("sec-demo", "other", "样例区")
    b.add_node("b", kind="buffer", line="2", binding_status="mapped", note="", process_section_id="sec-demo", x=10, y=20)
    b.doc["nodes"][0]["name"] = "样例缓存"
    b.doc["nodes"][0]["group_id"] = "b"
    b.add_node("t", kind="boundary", line="2", binding_status="not_required", note="仅标记交付边界",
               process_section_id="sec-demo", x=250, y=20)
    b.doc["nodes"][1]["name"] = "样例交接"
    b.add_mapping("m", "b", "DEMO 缓存区")
    b.add_capability("cap_t_tr", "t", "transport")
    b.attach_fit_rules({"type": "capability", "id": "cap_t_tr"})
    b.add_edge(
        "e1", "b", "t", kind="forward", route_status="purpose_restricted", note="演示直达",
        channel_identity={"channel_id": "ch-demo-1", "station_sequence": ["D1"], "evidence": ev("e1-ch")},
    )
    b.add_purpose("e1", "transit", "allowed", capability_ids=["cap_t_tr"])
    b.add_edge(
        "e2", "b", "t", kind="bypass", route_status="conditional", note="待核放行时窗",
        channel_identity={"channel_id": "ch-demo-2", "station_sequence": ["D2"], "evidence": ev("e2-ch")},
    )
    b.doc["groups"] = [{"group_id": "b", "name": "样例组", "parent_group_id": None}]
    b.doc["layout"]["groups"] = {"b": {"x": 0, "y": 0, "width": 200, "height": 120, "collapsed": False}}
    b.select_all_confirmed()
    return b.doc


def topcoat_v2_dict(device_bytes: bytes | None = None, *, model_id: str = "topcoat-demo", revision: int = 4) -> dict[str, Any]:
    """2.0 counterpart of topcoat_draft.json preserving all 16 nodes, 24 edges, 3 mappings and stopped spray3."""
    raw_dev = device_bytes if device_bytes is not None else (_FIXTURES_DIR / "topcoat_device.json").read_bytes()
    b = V2Builder(model_id, raw_dev, context="demo", as_of="2026-12-12", revision=revision, name="脱敏面漆局部图")
    b.add_section("sec-tc", "topcoat_main", "面漆主线")
    b.add_section("sec-post", "other", "面漆后缓存与交接")
    b.add_node("hub", kind="transfer", line=None, binding_status="not_required", note="仅标记交付边界",
               process_section_id="sec-post")
    b.add_capability("cap_hub_tr", "hub", "transport")
    b.attach_fit_rules({"type": "capability", "id": "cap_hub_tr"})
    b.add_production_section("ps_tc", "sec-tc", "spray", ["main_color"], line_policy="same_line")

    for line in ("1", "2", "3"):
        b.add_node(f"prep{line}", kind="process", line=line, binding_status="not_required",
                   note="仅标记交付边界", process_section_id="sec-tc")
        b.add_node(f"sort{line}", kind="transfer", line=line, binding_status="not_required",
                   note="仅标记交付边界", process_section_id="sec-tc")
        b.add_node(f"spray{line}", kind="process", line=line, binding_status="not_required",
                   note="仅标记交付边界", process_section_id="sec-tc")
        b.add_node(f"buffer{line}", kind="buffer", line=line, binding_status="mapped",
                   note="", process_section_id="sec-post")
        b.add_node(f"handover{line}", kind="boundary", line=line, binding_status="not_required",
                   note="仅标记交付边界", process_section_id="sec-post")
        b.add_mapping(f"m{line}", f"buffer{line}", f"synthetic-buffer-{line}")

        b.add_capability(f"cap_sort{line}", f"sort{line}", "transport")
        b.attach_fit_rules({"type": "capability", "id": f"cap_sort{line}"})
        b.add_capability(f"cap_spray{line}", f"spray{line}", "operation", operation="spray", step_codes=["main_color"])
        b.attach_fit_rules({"type": "capability", "id": f"cap_spray{line}"},
                           dims=("body_type", "color", "body_type_color"))
        b.add_capability(f"cap_buf{line}_tr", f"buffer{line}", "transport")
        b.attach_fit_rules({"type": "capability", "id": f"cap_buf{line}_tr"})
        b.add_capability(f"cap_ho{line}_tr", f"handover{line}", "transport")
        b.attach_fit_rules({"type": "capability", "id": f"cap_ho{line}_tr"})
        b.add_role(f"r_start{line}", "production_start", f"prep{line}", production_section_id="ps_tc")

        b.add_edge(f"sort{line}in", f"prep{line}", f"sort{line}", kind="forward", route_status="purpose_restricted")
        b.add_purpose(f"sort{line}in", "production", "allowed", capability_ids=[f"cap_sort{line}"])
        b.add_relation(f"rel_sort{line}in", "ps_tc", f"sort{line}in", "forward")

        b.add_edge(f"sort{line}loop", f"sort{line}", f"sort{line}", kind="sequencing", route_status="purpose_restricted")
        b.add_purpose(f"sort{line}loop", "production", "allowed", capability_ids=[f"cap_sort{line}"])
        b.add_relation(f"rel_sort{line}loop", "ps_tc", f"sort{line}loop", "sequencing")

        if line != "3":
            b.add_edge(f"spray{line}in", f"sort{line}", f"spray{line}", kind="forward", route_status="purpose_restricted")
            b.add_purpose(f"spray{line}in", "production", "allowed", capability_ids=[f"cap_spray{line}"])
            b.add_role(f"r_entry{line}", "spray_production_entry", f"spray{line}",
                       production_section_id="ps_tc", edge_id=f"spray{line}in")
            b.add_relation(f"rel_spray{line}in", "ps_tc", f"spray{line}in", "forward")
        else:
            b.add_edge("spray3in", "sort3", "spray3", kind="forward", route_status="blocked")
            b.add_relation("rel_spray3in", "ps_tc", "spray3in", "forward")

        b.add_edge(f"spray{line}out", f"spray{line}", f"buffer{line}", kind="forward", route_status="purpose_restricted")
        b.add_purpose(f"spray{line}out", "transit", "allowed", capability_ids=[f"cap_buf{line}_tr"])

        b.add_edge(f"buffer{line}hub", f"buffer{line}", "hub", kind="bypass", route_status="conditional")
        b.add_edge(f"hub{line}out", "hub", f"handover{line}", kind="bypass", route_status="conditional")

        ci = (
            {"channel_id": "ch-direct3", "station_sequence": ["D3-MAIN"], "evidence": ev("direct3")}
            if line == "3" else None
        )
        b.add_edge(f"direct{line}", f"buffer{line}", f"handover{line}", kind="forward",
                   route_status="purpose_restricted", channel_identity=ci)
        b.add_purpose(f"direct{line}", "transit", "allowed", capability_ids=[f"cap_ho{line}_tr"])

    b.add_edge("cross", "sort1", "sort2", kind="cross_line", route_status="blocked")
    b.add_edge(
        "conditional-parallel", "buffer3", "handover3", kind="bypass", route_status="conditional",
        channel_identity={"channel_id": "ch-cond3", "station_sequence": ["D3-ALT"], "evidence": ev("cond3")},
    )
    b.add_edge("return", "handover3", "buffer3", kind="rework", route_status="blocked")
    b.doc["baseline"] = {
        "pre_start_ids": ["prep1", "prep2", "prep3"],
        "spray_ids": ["spray1", "spray2", "spray3"],
        "stopped_spray_ids": ["spray3"],
        "conditional_edge_ids": ["buffer1hub", "buffer2hub", "buffer3hub", "hub1out", "hub2out", "hub3out"],
        "conditional_purposes": [],
    }
    b.select_all_confirmed()
    return b.doc
