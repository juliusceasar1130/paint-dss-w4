"""Persistent E1 document types and their JSON codec."""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    WithJsonSchema,
)

SCHEMA_VERSION = "1.0"


def nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("String must contain a non-whitespace character")
    return value


def local_date(value: str) -> str:
    date.fromisoformat(value)
    return value


def timestamp(value: str) -> str:
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
        value,
    ):
        raise ValueError("Expected an ISO 8601 timestamp with timezone")
    datetime.fromisoformat(value)
    return value


def background_path(value: str) -> str:
    parts = value.replace("\\", "/").split("/")
    if any(not part or part.endswith((".", " ")) or ":" in part or "\0" in part for part in parts):
        raise ValueError("Background path must stay inside the background directory")
    return value


Nonblank = Annotated[str, AfterValidator(nonblank), WithJsonSchema(
    {"type": "string", "pattern": "\\S"}
)]
ModelDate = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"),
                      AfterValidator(local_date)]
Timestamp = Annotated[str, AfterValidator(timestamp),
                      WithJsonSchema({"type": "string", "format": "date-time"})]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
PositiveNumber = Annotated[float, Field(gt=0)]
Severity = Literal["error", "review", "warning"]
ReviewStatus = Literal["draft", "confirmed"]
RouteStatus = Literal["unknown", "allowed", "blocked", "conditional"]
ObjectKind = Literal["node", "edge", "mapping"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Issue(Record):
    severity: Severity
    code: Nonblank
    object_type: Nonblank
    object_id: str | None
    path: str
    message: Nonblank
    suggestion: Nonblank
    related_ids: list[str] = Field(default_factory=list)
    keys: list[DeviceKey] = Field(default_factory=list)
    source_paths: list[str] = Field(default_factory=list)


class DeviceKey(Record):
    model_config = ConfigDict(frozen=True)
    plc: Nonblank
    tag: Nonblank


class DeviceRow(DeviceKey):
    process_area: Nonblank
    rb_index: str

    @property
    def key(self) -> DeviceKey:
        return DeviceKey(plc=self.plc, tag=self.tag)


class ExcludedKey(DeviceKey):
    reason: Nonblank

    @property
    def key(self) -> DeviceKey:
        return DeviceKey(plc=self.plc, tag=self.tag)


class Evidence(Record):
    source: Nonblank
    version_or_date: Nonblank
    locator: Nonblank


class Reviewed(Record):
    review_status: ReviewStatus
    evidence: list[Evidence]
    owner: str | None
    effective_from: ModelDate | None
    context: str | None


class Node(Reviewed):
    node_id: Nonblank
    name: Nonblank
    kind: Literal["process", "buffer", "transfer", "boundary"]
    group_id: Nonblank | None
    line: Nonblank | None
    binding_status: Literal["mapped", "not_required", "pending"]
    note: str


class Edge(Reviewed):
    edge_id: Nonblank
    from_id: Nonblank
    to_id: Nonblank
    kind: Literal["forward", "cross_line", "sequencing", "rework", "bypass"]
    route_status: RouteStatus
    note: str


class Mapping(Reviewed):
    mapping_id: Nonblank
    node_id: Nonblank
    process_area: Nonblank
    mode: Literal["all", "selected"]
    selected_keys: list[DeviceKey]


class ReleasedMapping(Mapping):
    resolved_keys: list[DeviceKey]


class Group(Record):
    group_id: Nonblank
    name: Nonblank
    parent_group_id: Nonblank | None


class Scope(Record):
    purpose: Literal["candidate", "confirmed"]
    context: Nonblank
    as_of: ModelDate
    node_ids: list[Nonblank]
    edge_ids: list[Nonblank]
    mapping_ids: list[Nonblank]


class Baseline(Record):
    pre_start_ids: list[Nonblank]
    spray_ids: list[Nonblank]
    stopped_spray_ids: list[Nonblank]
    conditional_edge_ids: list[Nonblank]


class Position(Record):
    x: float
    y: float


class GroupPosition(Position):
    width: PositiveNumber
    height: PositiveNumber
    collapsed: bool


class Viewport(Position):
    zoom: PositiveNumber


class Background(Position):
    path: Annotated[Nonblank, AfterValidator(background_path)]
    visible: bool
    scale: PositiveNumber


class Layout(Record):
    nodes: dict[Nonblank, Position]
    groups: dict[Nonblank, GroupPosition]
    viewport: Viewport
    background: Background | None


class ExcludedObject(Record):
    object_type: ObjectKind
    object_id: Nonblank
    reason: Nonblank


class Checklist(Record):
    issues: list[Issue]
    excluded: list[ExcludedObject]
    unassigned_keys: list[DeviceKey]


class ProcessModel(Record):
    schema_version: Literal["1.0"]
    model_id: Nonblank
    name: Nonblank
    revision: Annotated[int, Field(gt=0)]
    updated_at: Timestamp
    device_sha256: Digest
    device_index: list[DeviceRow]
    nodes: list[Node]
    edges: list[Edge]
    groups: list[Group]
    excluded_keys: list[ExcludedKey]
    scope: Scope
    baseline: Baseline
    layout: Layout


class Draft(ProcessModel):
    document_type: Literal["draft"]
    mappings: list[Mapping]


class Release(ProcessModel):
    document_type: Literal["release"]
    mappings: list[ReleasedMapping]
    published_at: Timestamp
    checklist: Checklist


Document = Annotated[Draft | Release, Field(discriminator="document_type")]
_DOCUMENT = TypeAdapter(Document)


def pointer(*parts: object) -> str:
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def issue(code: str, object_type: str, object_id: str | None, path: str,
          message: str, suggestion: str, *, severity: Severity = "error",
          **details) -> Issue:
    return Issue(severity=severity, code=code, object_type=object_type, object_id=object_id,
                 path=path, message=message, suggestion=suggestion, **details)


def sorted_issues(items: list[Issue]) -> list[Issue]:
    order = {"error": 0, "review": 1, "warning": 2}
    if any(hasattr(it, "witness_edge_ids") for it in items):
        from .model_v2 import sorted_issues_v2
        return sorted_issues_v2(items)  # type: ignore[return-value, arg-type]
    return sorted(items, key=lambda it: (
        order[it.severity], it.object_type, it.object_id or "", it.path, it.code,
    ))


class TopologyError(ValueError):
    """A rejected operation with structured diagnostics and optional preview data."""

    def __init__(self, issues: list[Issue], **details):
        self.issues = sorted_issues(issues)
        self.details = details
        super().__init__(" | ".join(f"{entry.code} {entry.path} {entry.message}"
                                      for entry in self.issues))


def error(code: str, path: str, message: str, suggestion: str, **details) -> TopologyError:
    return TopologyError([issue(code, "model", None, path, message, suggestion)], **details)


def _pairs(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON object key {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise ValueError(f"Non-finite JSON constant {value}")


def _parse_float(value: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        _reject_constant(value)
    return result


def _check_unicode(value: object) -> None:
    # json.loads accepts escaped lone surrogates that have no UTF-8 encoding.
    if isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, list):
        for item in value:
            _check_unicode(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            key.encode("utf-8")
            _check_unicode(item)


def strict_json(data: bytes) -> object:
    value = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_reject_constant,
                       parse_float=_parse_float)
    _check_unicode(value)
    return value


def _object_at(data, location):
    types = {"nodes": "node", "edges": "edge", "mappings": "mapping", "groups": "group"}
    if len(location) > 1 and isinstance(data, dict) and location[0] in types:
        collection, index = location[:2]
        rows = data.get(collection)
        if isinstance(rows, list) and isinstance(index, int) and index < len(rows):
            kind = types[collection]
            row = rows[index]
            identity = row.get(f"{kind}_id") if isinstance(row, dict) else None
            return kind, identity if isinstance(identity, str) and identity.strip() else None
    return "model", None


SUPPORTED_SCHEMA_VERSIONS = ("1.0", "2.0")


def parse_document(data: bytes | dict | Draft | Release | object):
    """Validate document shape with strict version dispatch before business decoding."""
    from .model_v2 import DraftV2, ReleaseV2, SCHEMA_VERSION_V2, parse_document_v2

    if isinstance(data, (Draft, Release)):
        data = data.model_dump(mode="python", warnings=False)
    elif isinstance(data, (DraftV2, ReleaseV2)):
        data = data.model_dump(mode="python", warnings=False)
    if isinstance(data, bytes):
        try:
            data = strict_json(data)
        except (ValueError, RecursionError) as exc:
            raise error("FORMAT_INVALID", "", str(exc), "Provide a strict UTF-8 JSON document") from exc
    if not isinstance(data, dict):
        raise error("FORMAT_INVALID", "", "Document root must be a JSON object",
                    "Provide a strict UTF-8 JSON document")
    if "schema_version" not in data:
        raise error("FORMAT_INVALID", "/schema_version", "Field required",
                    "Provide schema_version as '1.0' or '2.0'")
    version = data["schema_version"]
    if not isinstance(version, str):
        raise error("FORMAT_INVALID", "/schema_version",
                    f"schema_version must be a string, got {type(version).__name__}",
                    "Provide schema_version as '1.0' or '2.0'")
    if version == SCHEMA_VERSION_V2:
        return parse_document_v2(data)
    if version != SCHEMA_VERSION:
        raise error("VERSION_UNSUPPORTED", "/schema_version",
                    f"File version {version!r}; supported versions {SUPPORTED_SCHEMA_VERSIONS!r}",
                    "Use an explicit format conversion")
    try:
        return _DOCUMENT.validate_python(data)
    except ValidationError as exc:
        issues = []
        for entry in exc.errors(include_input=False, include_url=False):
            location = entry["loc"]
            if location and location[0] in ("draft", "release"):
                location = location[1:]
            code = "FORMAT_INVALID"
            if location[:2] == ("layout", "background") and location[-1] == "path":
                code = "PATH_INVALID"
            if any(part in ("selected_keys", "resolved_keys", "excluded_keys", "device_index")
                   for part in location) and location[-1] in ("plc", "tag"):
                code = "KEY_SHAPE"
            kind, identity = _object_at(data, location)
            issues.append(issue(code, kind, identity, pointer(*location), entry["msg"],
                                "Correct the indicated field"))
        raise TopologyError(issues) from exc


def document_schema(version: Literal["1.0", "2.0"] = "1.0") -> dict:
    if version == "1.0":
        return _DOCUMENT.json_schema()
    if version == "2.0":
        from .model_v2 import document_schema_v2
        return document_schema_v2()
    raise error("VERSION_UNSUPPORTED", "/schema_version",
                f"Schema version {version!r} is unsupported",
                "Select schema version '1.0' or '2.0'")


def encode_document(model: Draft | Release | object) -> bytes:
    from .model_v2 import DraftV2, ReleaseV2, encode_document_v2
    if isinstance(model, (DraftV2, ReleaseV2)):
        return encode_document_v2(model)
    return (model.model_dump_json(indent=2) + "\n").encode("utf-8")


def key_order(key: DeviceKey) -> tuple[str, str]:
    return key.plc, key.tag


# Issue references DeviceKey before its declaration.
Issue.model_rebuild()
