"""Referential constraints shared by draft editing, publication and replay."""

from .model import Draft, Issue, Release, issue, pointer, sorted_issues

_COLLECTIONS = {"node": "nodes", "edge": "edges", "mapping": "mappings", "group": "groups"}


def objects_by_id(model: Draft | Release, kind: str):
    return {getattr(obj, f"{kind}_id"): (idx, obj)
            for idx, obj in enumerate(getattr(model, _COLLECTIONS[kind]))}


def structural_issues(model: Draft | Release) -> list[Issue]:
    issues = []
    indexes = {}

    def problem(code, kind, identity, path, message):
        issues.append(issue(code, kind, identity, path, message,
                            "Correct the identified value or remove the reference explicitly"))

    def unique(values, kind, identity, path, code="ID_DUPLICATE"):
        seen = set()
        for index, value in enumerate(values):
            if value in seen:
                problem(code, kind, identity, f"{path}/{index}", f"Repeated value {value!s}")
            seen.add(value)

    for kind, collection in _COLLECTIONS.items():
        indexes[kind] = objects_by_id(model, kind)
        seen = set()
        for index, obj in enumerate(getattr(model, collection)):
            oid = getattr(obj, f"{kind}_id")
            if oid in seen:
                problem("ID_DUPLICATE", kind, oid, pointer(collection, index, f"{kind}_id"),
                        f"Duplicate {kind} ID {oid!r}")
            seen.add(oid)

    def reference(kind, identity, path, target_kind, target):
        if target is not None and target not in indexes[target_kind]:
            problem("REF_MISSING", kind, identity, path, f"Missing {target_kind} {target!r}")

    for index, node in enumerate(model.nodes):
        reference("node", node.node_id, pointer("nodes", index, "group_id"), "group", node.group_id)
    for index, edge in enumerate(model.edges):
        for field in ("from_id", "to_id"):
            reference("edge", edge.edge_id, pointer("edges", index, field), "node", getattr(edge, field))
    for index, mapping in enumerate(model.mappings):
        path = pointer("mappings", index)
        reference("mapping", mapping.mapping_id, f"{path}/node_id", "node", mapping.node_id)
        if (mapping.mode == "all") == bool(mapping.selected_keys):
            problem("KEY_SHAPE", "mapping", mapping.mapping_id, f"{path}/selected_keys",
                    "Whole-label mapping needs an empty selection; subset mapping needs selected keys")
        unique(mapping.selected_keys, "mapping", mapping.mapping_id, f"{path}/selected_keys", "KEY_SHAPE")
        if isinstance(model, Release):
            unique(mapping.resolved_keys, "mapping", mapping.mapping_id, f"{path}/resolved_keys", "KEY_SHAPE")

    groups = indexes["group"]
    checked_groups = set()
    for index, group in enumerate(model.groups):
        reference("group", group.group_id, pointer("groups", index, "parent_group_id"),
                  "group", group.parent_group_id)
        current = group.group_id
        trail = set()
        while current in groups and current not in checked_groups:
            if current in trail:
                row, _ = groups[current]
                problem("GROUP_CYCLE", "group", current, pointer("groups", row, "parent_group_id"),
                        "Parent group chain contains a cycle")
                break
            trail.add(current)
            current = groups[current][1].parent_group_id
        checked_groups.update(trail)

    for kind in ("node", "group"):
        for identity in getattr(model.layout, _COLLECTIONS[kind]):
            reference(kind, identity, pointer("layout", _COLLECTIONS[kind], identity), kind, identity)
    for kind in ("node", "edge", "mapping"):
        field = f"{kind}_ids"
        ids = getattr(model.scope, field)
        unique(ids, "scope", None, f"/scope/{field}")
        for index, identity in enumerate(ids):
            reference("scope", None, pointer("scope", field, index), kind, identity)
    for field, kind in (("pre_start_ids", "node"), ("spray_ids", "node"),
                        ("stopped_spray_ids", "node"), ("conditional_edge_ids", "edge")):
        ids = getattr(model.baseline, field)
        unique(ids, "baseline", None, f"/baseline/{field}")
        for index, identity in enumerate(ids):
            reference("baseline", None, pointer("baseline", field, index), kind, identity)

    unique((row.key for row in model.excluded_keys), "device", None, "/excluded_keys", "KEY_SHAPE")
    unique(((row.process_area, row.key) for row in model.device_index),
           "device", None, "/device_index", "KEY_SHAPE")
    return sorted_issues(issues)
