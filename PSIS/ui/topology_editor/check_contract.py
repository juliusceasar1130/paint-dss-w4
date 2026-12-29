"""Regenerate or compare the front-end types with E1 and the editor's OpenAPI."""

import argparse
from collections import deque
import json
from pathlib import Path

from psis.topology_editor.app import create_app


HERE = Path(__file__).resolve().parent
PSIS = HERE.parents[1]
SCHEMA = PSIS / "src/psis/topology/process_model.schema.json"
SCHEMA_V2 = PSIS / "src/psis/topology/process_model_v2.schema.json"
OUTPUT = HERE / "src/contracts.generated.ts"
DOC_TYPES = ("Draft", "DraftV2", "Release", "ReleaseV2", "Scope", "ScopeV2")
API_TYPES = (
    "BackgroundUpload", "CatalogPreviewRequest", "CatalogPreviewResponse", "Comparison",
    "Confirm", "Conflict", "CreateModel", "DraftState",
    "EditModel", "ErrorState", "ExportPreview", "ExportReceipt", "ExportRequest", "Issue",
    "IssueV2", "LabelPage", "ModelList", "ObjectChange", "PermitView", "PlcNames",
    "PointPage", "RecoveryRequest", "RecoveryState", "ReleaseState", "ReviewResult",
    "RulePreviewRequest", "RulePreviewResponse",
    "SaveModel", "UpgradeApplyRequest", "UpgradeApplyResponse", "UpgradeBinding",
    "UpgradePreviewRequest", "UpgradePreviewResponse", "ValidationState",
)
# True request-entry models: fields not in `required` stay omittable (`?`).
# Every other type (documents, response envelopes, data types) is always
# fully serialized by FastAPI, so its fields are never optional -- except the
# explicitly listed response fields that the server omits when unset.
REQUEST_TYPES = {
    "CatalogPreviewRequest", "Confirm", "CreateModel", "EditModel", "ExportRequest", "RecoveryRequest",
    "RulePreviewRequest", "RuleValues", "SaveModel", "UpgradeApplyRequest", "UpgradePreviewRequest",
}
OMITTED_RESPONSE_FIELDS = {
    "ErrorState": {"conflict"},
    "FreezeV2": {"admission"},
    "Conflict": {
        "model_id", "expected_revision", "current_revision",
        "expected_device_sha256", "current_device_sha256", "comparison", "working_copy",
    },
}
_OBJECT_KEY_SCHEMA = {
    "anyOf": [
        {"$ref": "#/components/schemas/PlainObjectKey"},
        {"$ref": "#/components/schemas/PurposePermissionKey"},
        {"$ref": "#/components/schemas/VersionedObjectKey"},
    ]
}


def references(schema):
    if isinstance(schema, dict):
        if "$ref" in schema:
            yield schema["$ref"].rsplit("/", 1)[-1]
        for value in schema.values():
            yield from references(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from references(value)


def annotation(schema):
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if "const" in schema:
        return json.dumps(schema["const"], ensure_ascii=False)
    if "enum" in schema:
        return " | ".join(json.dumps(value, ensure_ascii=False) for value in schema["enum"])
    if "anyOf" in schema:
        return " | ".join(annotation(part) for part in schema["anyOf"])
    if "oneOf" in schema:
        return " | ".join(annotation(part) for part in schema["oneOf"])
    match schema.get("type"):
        case "string" | "boolean" | "null":
            return schema["type"]
        case "integer" | "number":
            return "number"
        case "array":
            return f"Array<{annotation(schema['items'])}>"
        case "object":
            patterns = schema.get("patternProperties")
            if patterns and len(patterns) == 1:
                return f"Record<string, {annotation(next(iter(patterns.values())))}>"
            value = schema.get("additionalProperties", True)
            if value is True:
                return "Record<string, unknown>"
            if isinstance(value, dict):
                if schema.get("propertyNames", {}).get("enum"):
                    keys = annotation(schema["propertyNames"])
                    return f"Partial<Record<{keys}, {annotation(value)}>>"
                return f"Record<string, {annotation(value)}>"
            if "properties" in schema:
                return "Record<string, unknown>"
        case None if not schema:
            return "unknown"
        case None if "properties" in schema:
            return "Record<string, unknown>"
    raise ValueError(f"Unsupported schema: {schema}")


def normalize_schema(schema):
    """Canonical form for cross-source structural comparison.

    Drops schema-metadata `title`/`description` only at schema levels;
    inside a `properties` dict, property names (including fields literally
    named `title`/`description`) are preserved and only their sub-schemas
    are normalized recursively.
    """
    if isinstance(schema, dict):
        if "properties" in schema and isinstance(schema["properties"], dict):
            return {
                key: normalize_schema(value) for key, value in schema.items()
                if key not in ("title", "description", "properties")
            } | {
                "properties": {
                    prop: normalize_schema(sub) for prop, sub in schema["properties"].items()
                }
            }
        return {key: normalize_schema(value) for key, value in schema.items()
                if key not in ("title", "description")}
    if isinstance(schema, list):
        return [normalize_schema(value) for value in schema]
    if isinstance(schema, str) and schema.startswith(("#/$defs/", "#/components/schemas/")):
        return "#/" + schema.rsplit("/", 1)[-1]
    return schema


def assert_structurally_equivalent(name, first, second, *, source_a, source_b):
    if normalize_schema(first) != normalize_schema(second):
        raise ValueError(
            f"Definition {name!r} differs between {source_a} and {source_b}; "
            "refuse to silently overwrite")


def generate():
    offline = PSIS / "tests/fixtures/topology"
    openapi = create_app(offline, offline / "demo_device.json").openapi()
    definitions = openapi["components"]["schemas"]
    for route, type_prefix in (("catalogs", "Catalog"), ("rules", "Rule")):
        preview = openapi["paths"][f"/api/model/{route}/preview"]
        if set(preview) != {"post"}:
            raise ValueError(f"{type_prefix} preview must be a POST route")
        operation = preview["post"]
        for entry, name in (
            (operation["requestBody"], f"{type_prefix}PreviewRequest"),
            (operation["responses"]["200"], f"{type_prefix}PreviewResponse"),
        ):
            if entry["content"]["application/json"]["schema"] != {"$ref": f"#/components/schemas/{name}"}:
                raise ValueError(f"{type_prefix} preview must reference {name}")
    e1 = json.loads(SCHEMA.read_text(encoding="utf-8"))["$defs"]
    e2 = json.loads(SCHEMA_V2.read_text(encoding="utf-8"))["$defs"]
    sources = {"e1": e1, "e2": e2, "api": definitions}
    # Same-name definitions across sources must be structurally equivalent;
    # never silently overwrite one with another.
    for name in sorted(set(e1) & set(e2)):
        assert_structurally_equivalent(name, e1[name], e2[name], source_a="e1", source_b="e2")
    for name in sorted(set(e1) | set(e2)):
        if name in definitions:
            doc_schema = e1.get(name, e2.get(name))
            assert_structurally_equivalent(
                name, doc_schema, definitions[name], source_a="e1/e2", source_b="openapi")
    doc_source = {name: ("e1" if name in e1 else "e2") for name in DOC_TYPES}

    def lookup(name, kind):
        if name in sources[kind]:
            return sources[kind][name]
        for other in ("e1", "e2", "api"):
            if name in sources[other]:
                return sources[other][name]
        raise KeyError(name)

    # Stage 1: document types and their $defs from E1/E2 only. Stage 2:
    # API request/response types from OpenAPI.
    stages = [
        deque((name, doc_source[name]) for name in DOC_TYPES),
        deque((name, "api") for name in API_TYPES) + deque([("ObjectKey", "api")]),
    ]
    emitted = {}
    for pending in stages:
        while pending:
            name, kind = pending.popleft()
            if name in emitted:
                continue
            schema = _OBJECT_KEY_SCHEMA if name == "ObjectKey" else lookup(name, kind)
            pending.extend((target, kind) for target in references(schema))
            if "properties" not in schema:
                emitted[name] = f"export type {name} = {annotation(schema)}"
                continue
            required = set(schema.get("required", []))
            fields = []
            for key, part in schema["properties"].items():
                optional = "?" if (
                    key not in required
                    and ((kind == "api" and name in REQUEST_TYPES)
                         or key in OMITTED_RESPONSE_FIELDS.get(name, set()))
                ) else ""
                fields.append(f"  {key}{optional}: {annotation(part)}")
            emitted[name] = "\n".join([f"export type {name} = {{", *fields, "}"])
    return "// Generated by check_contract.py.\n\n" + "\n\n".join(emitted[name] for name in sorted(emitted)) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Write the generated TypeScript types")
    args = parser.parse_args()
    generated = generate()
    if args.write:
        OUTPUT.write_text(generated, encoding="utf-8", newline="\n")
    elif not OUTPUT.is_file() or OUTPUT.read_text(encoding="utf-8") != generated:
        parser.exit(1, "Generated types differ from E1/E2 schemas or OpenAPI. Run check_contract.py --write.\n")
    else:
        print("Generated TypeScript matches E1/E2 schemas and OpenAPI.")


if __name__ == "__main__":
    main()
