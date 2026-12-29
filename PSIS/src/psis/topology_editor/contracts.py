"""Typed editor API envelopes for 1.0 (read-only) and 2.0 models."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from psis.topology.model import (
    Checklist,
    DeviceKey,
    Digest,
    Draft,
    Evidence,
    Issue,
    ModelDate,
    Nonblank,
    Record,
    Release,
    Scope,
    Timestamp,
)
from psis.topology.model_v2 import (
    CatalogItem,
    ChecklistV2,
    DraftV2,
    IssueV2,
    MigrationDifference,
    ObjectKey,
    PermitView,
    ReleaseV2,
    ReviewResult,
    ScopeV2,
    UpgradeBinding,
    VersionedObjectKey,
)
from psis.topology.catalog_update import ChangeKind, ManualIntent, RefreshKind, SourceKind
from psis.topology.rule_sets import ConditionResult, RuleConditionResult, RuleValues


AnyIssue = IssueV2 | Issue
AnyDraft = DraftV2 | Draft
AnyRelease = ReleaseV2 | Release
AnyChecklist = ChecklistV2 | Checklist
AnyScope = ScopeV2 | Scope


class CreateModel(Record):
    model_id: Nonblank
    name: Nonblank
    context: Nonblank
    as_of: ModelDate
    expected_device_sha256: Digest
    schema_version: Literal["1.0", "2.0"] = "2.0"


class Confirm(Record):
    mapping: list[Nonblank] = Field(default_factory=list)
    node: list[Nonblank] = Field(default_factory=list)
    edge: list[Nonblank] = Field(default_factory=list)


class EditModel(Record):
    model_id: Nonblank
    # Shape errors inside this object are returned as model diagnostics by preview;
    # typed_openapi replaces its OpenAPI schema with AnyDraft | None.
    working_copy: dict[str, Any] | None = None
    expected_revision: Annotated[int, Field(gt=0)]
    expected_device_sha256: Digest
    confirm_keys: list[ObjectKey] | None = None
    withdraw_keys: list[ObjectKey] | None = None


class SaveModel(EditModel):
    confirm: Confirm | None = None


class Versioned(Record):
    api_version: Literal[1] = 1


class DeviceChange(Record):
    key: DeviceKey
    before: dict[str, str]
    after: dict[str, str]
    kind: str


class ObjectChange(Record):
    object_type: str
    object_id: str
    before: dict | None
    after: dict | None
    key: ObjectKey | None = None


class Comparison(Record):
    previous_sha256: Digest
    current_sha256: Digest
    device_changes: list[DeviceChange]
    index_order_changed: bool
    summary_only: bool
    scope_changed: bool
    affected_ids: dict[str, list[str]]
    affected_keys: list[ObjectKey] = Field(default_factory=list)
    affected_exclusions: list[DeviceKey]
    object_changes: list[ObjectChange]
    issues: list[AnyIssue]


class Conflict(Record):
    model_id: str | None = None
    expected_revision: int | None = None
    current_revision: int | None = None
    expected_device_sha256: Digest | None = None
    current_device_sha256: Digest | None = None
    comparison: Comparison | None = None
    working_copy: AnyDraft | None = None


class ErrorState(Versioned):
    issues: list[AnyIssue]
    conflict: Conflict | None = None


class DraftState(Versioned):
    working_copy: AnyDraft
    revision: int
    device_sha256: Digest | None
    issues: list[AnyIssue]
    comparison: Comparison | None
    needs_reconcile: bool
    resolved_issues: list[AnyIssue] = Field(default_factory=list)
    read_only: bool = False
    review_result: ReviewResult | None = None
    permits: list[PermitView] | None = None


class ModelListItem(Record):
    model_id: str
    name: str
    revision: int
    schema_version: Literal["1.0", "2.0"] = "1.0"
    read_only: bool = False


class ModelList(Versioned):
    models: list[ModelListItem]
    issues: list[AnyIssue]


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
    issues: list[AnyIssue]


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
    validated_draft: AnyDraft | None
    checklist: AnyChecklist
    can_save: bool
    mapping_summary: MappingSummary | None
    permission: Permission
    read_only: bool = False
    review_result: ReviewResult | None = None
    permits: list[PermitView] | None = None
    effective_review_keys: list[ObjectKey] | None = None


class CatalogTarget(Record):
    mode: Literal["existing", "new"]
    catalog_id: Nonblank


class CatalogPgInput(Record):
    kind: Literal["pg"]


class CatalogCsvInput(Record):
    kind: Literal["csv"]
    text: str


class CatalogManualInput(Record):
    kind: Literal["manual"]
    catalog_kind: RefreshKind
    code: Nonblank
    label: Nonblank
    intent: ManualIntent
    evidence: Evidence


class CatalogPreviewRequest(Record):
    edit: EditModel
    targets: Annotated[dict[RefreshKind, CatalogTarget], Field(min_length=1, max_length=2)]
    input: Annotated[CatalogPgInput | CatalogCsvInput | CatalogManualInput, Field(discriminator="kind")]


class CatalogChange(Record):
    kind: RefreshKind
    code: str | None
    category: ChangeKind
    catalog_key: VersionedObjectKey
    before: CatalogItem | Evidence | None
    after: CatalogItem | Evidence | None


class CatalogPreviewResponse(Versioned):
    candidate: DraftV2
    changes: list[CatalogChange]
    source: SourceKind
    collected_at: Timestamp | None
    validation: ValidationState


class RulePreviewRequest(Record):
    edit: EditModel
    applicability_ids: Annotated[list[Nonblank], Field(min_length=1)]
    values: RuleValues


class RulePreviewResponse(Versioned):
    model_id: Nonblank
    revision: int
    result: ConditionResult
    conditions: list[RuleConditionResult]


class RecoveryRequest(Record):
    model_id: Nonblank
    restore_token: Nonblank


class RecoveryState(Versioned):
    model_id: str
    action: Literal["restore_backup", "rebuild_baseline"]
    backup: DraftState | None
    rebuild_preview: DraftState | None
    issues: list[AnyIssue]
    restore_token: str | None
    read_only: bool = False


class ExportRequest(Record):
    model_id: Nonblank
    expected_revision: Annotated[int, Field(gt=0)]
    expected_device_sha256: Digest


class ExportPreview(Versioned):
    model_id: str
    revision: int
    device_sha256: Digest
    scope: AnyScope
    checklist: AnyChecklist
    can_publish: bool
    permission: Permission
    permits: list[PermitView] | None = None


class ExportReceipt(Versioned):
    model_id: str
    revision: int
    device_sha256: Digest
    scope: AnyScope
    published_at: Timestamp
    checklist: AnyChecklist


class ReleaseState(Versioned):
    release_view: AnyRelease
    permission: Permission
    permits: list[PermitView] | None = None
    effective_review_keys: list[ObjectKey] | None = None


class BackgroundUpload(Versioned):
    path: str
    width: int
    height: int


class UpgradePreviewRequest(Record):
    source_model_id: Nonblank
    source_kind: Literal["draft", "release"]
    source_revision: Annotated[int, Field(gt=0)]
    target_model_id: Nonblank
    request_id: Nonblank | None = None


class UpgradePreviewResponse(Versioned):
    binding: UpgradeBinding
    preview_sha256: Digest
    differences: list[MigrationDifference]
    can_apply: bool
    issues: list[IssueV2] = Field(default_factory=list)


class UpgradeApplyRequest(Record):
    binding: dict[str, Any]
    preview_sha256: str


class UpgradeApplyResponse(Versioned):
    target_model_id: Nonblank
    initial_revision: Literal[1]
    initial_draft_sha256: Digest
    current_revision: int | None
    issues: list[IssueV2] = Field(default_factory=list)
