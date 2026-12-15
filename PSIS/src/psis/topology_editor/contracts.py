"""Typed editor API envelopes. The document itself uses the E1 contract."""

from typing import Annotated, Literal

from pydantic import Field

from psis.topology.model import (
    Checklist, DeviceKey, Digest, Draft, Issue, ModelDate, Nonblank, Record, Release, Scope, Timestamp,
)


class CreateModel(Record):
    model_id: Nonblank
    name: Nonblank
    context: Nonblank
    as_of: ModelDate
    expected_device_sha256: Digest


class EditModel(Record):
    model_id: Nonblank
    # Shape errors inside this object are returned as model diagnostics by preview.
    working_copy: dict
    expected_revision: Annotated[int, Field(gt=0)]
    expected_device_sha256: Digest


class Confirm(Record):
    mapping: list[Nonblank] = Field(default_factory=list)
    node: list[Nonblank] = Field(default_factory=list)
    edge: list[Nonblank] = Field(default_factory=list)


class SaveModel(EditModel):
    confirm: Confirm = Field(default_factory=Confirm)


class Versioned(Record):
    api_version: Literal[1] = 1


class DeviceChange(Record):
    key: DeviceKey
    before: dict[str, str]
    after: dict[str, str]
    kind: str


class ObjectChange(Record):
    object_type: Literal["mapping", "node", "edge"]
    object_id: str
    before: dict | None
    after: dict | None


class Comparison(Record):
    previous_sha256: Digest
    current_sha256: Digest
    device_changes: list[DeviceChange]
    index_order_changed: bool
    summary_only: bool
    scope_changed: bool
    affected_ids: dict[str, list[str]]
    affected_exclusions: list[DeviceKey]
    object_changes: list[ObjectChange]
    issues: list[Issue]


class Conflict(Record):
    model_id: str | None = None
    expected_revision: int | None = None
    current_revision: int | None = None
    expected_device_sha256: Digest | None = None
    current_device_sha256: Digest | None = None
    comparison: Comparison | None = None
    working_copy: Draft | None = None


class ErrorState(Versioned):
    issues: list[Issue]
    conflict: Conflict | None = None


class DraftState(Versioned):
    working_copy: Draft
    revision: int
    device_sha256: Digest | None
    issues: list[Issue]
    comparison: Comparison | None
    needs_reconcile: bool
    resolved_issues: list[Issue] = Field(default_factory=list)


class ModelListItem(Record):
    model_id: str
    name: str
    revision: int


class ModelList(Versioned):
    models: list[ModelListItem]
    issues: list[Issue]


class PlcCount(Record):
    plc: str
    point_count: int


class DeviceLabel(Record):
    process_area: str
    point_count: int
    plc_counts: list[PlcCount]


class DevicePoint(DeviceKey):
    rb_index: str


class DevicePage(Versioned):
    device_sha256: Digest
    total: int
    issues: list[Issue]


class LabelPage(DevicePage):
    items: list[DeviceLabel]


class PointPage(DevicePage):
    process_area: str
    items: list[DevicePoint]


class PlcNamesSource(Record):
    file: str
    sheet: str
    cross_check_sheet: str | None = None
    extracted_at: str
    row_count: int


class PlcNames(Versioned):
    source: PlcNamesSource
    names: dict[str, str]


class MappingKeys(Record):
    mapping_id: str
    keys: list[DeviceKey]
    valid: bool


class NodeCount(Record):
    node_id: str
    point_count: int | None


class Owners(Record):
    key: DeviceKey
    mapping_ids: list[str]


class LabelCount(Record):
    process_area: str
    bound_count: int
    total_count: int


class MappingSummary(Record):
    mappings: list[MappingKeys]
    nodes: list[NodeCount]
    owners: list[Owners]
    unassigned_keys: list[DeviceKey]
    excluded_keys: list[DeviceKey]
    label_counts: list[LabelCount]


class EdgeExclusion(Record):
    edge_id: str
    reason: str


class Permission(Record):
    state: Literal["valid", "candidate", "invalid"]
    node_ids: list[str] = Field(default_factory=list)
    edge_ids: list[str] = Field(default_factory=list)
    exclusions: list[EdgeExclusion] = Field(default_factory=list)


class ValidationState(Versioned):
    model_id: str
    revision: int
    device_sha256: Digest
    validated_draft: Draft | None
    checklist: Checklist
    can_save: bool
    mapping_summary: MappingSummary | None
    permission: Permission


class RecoveryRequest(Record):
    model_id: Nonblank
    restore_token: Nonblank


class RecoveryState(Versioned):
    model_id: str
    action: Literal["restore_backup", "rebuild_baseline"]
    backup: DraftState | None
    rebuild_preview: DraftState | None
    issues: list[Issue]
    restore_token: str | None


class ExportRequest(Record):
    model_id: Nonblank
    expected_revision: Annotated[int, Field(gt=0)]
    expected_device_sha256: Digest


class ExportPreview(Versioned):
    model_id: str
    revision: int
    device_sha256: Digest
    scope: Scope
    checklist: Checklist
    can_publish: bool
    permission: Permission


class ExportReceipt(Versioned):
    model_id: str
    revision: int
    device_sha256: Digest
    scope: Scope
    published_at: Timestamp
    checklist: Checklist


class ReleaseState(Versioned):
    release_view: Release
    permission: Permission


class BackgroundUpload(Versioned):
    path: str
    width: int
    height: int
