"""Persistent 2.0 process model document types, object keys, diagnostics and codec."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError

from .canonical import canonical_sha256
from .model import (
    DeviceKey,
    DeviceRow,
    Digest,
    Evidence,
    ExcludedKey,
    Group,
    Layout,
    Mapping,
    ModelDate,
    Nonblank,
    Record,
    ReleasedMapping,
    ReviewStatus,
    Severity,
    Timestamp,
    TopologyError,
    error,
    pointer,
    strict_json,
)

SCHEMA_VERSION_V2 = "2.0"

PositiveInt = Annotated[int, Field(gt=0)]
UuidLower = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"),
]

Purpose = Literal["production", "storage", "transit"]
RouteStatusV2 = Literal["unknown", "allowed", "blocked", "conditional", "purpose_restricted"]
PurposeRouteStatus = Literal["unknown", "conditional", "blocked", "allowed"]
ProcessSectionKind = Literal[
    "pretreatment_e_coat", "pvc", "topcoat_main", "topcoat_bypass_41", "other"
]
CapabilityKind = Literal["operation", "storage", "transport"]
OperationKind = Literal["electrocoat", "spray", "dry", "sand"]
StepCode = Literal[
    "electrocoat", "dry", "sand", "pvc_seal", "main_color", "blacktop", "respray"
]
LinePolicy = Literal["same_line", "local"]
BaselineRoleKind = Literal["production_start", "spray_production_entry", "delivery_point"]
ProductionRelationKind = Literal["forward", "sequencing", "same_round", "return_or_transfer"]
PvcOvenConfig = Literal["normal", "C", "D"]
RuleSourceKind = Literal["local", "shared"]
RuleKind = Literal["set", "condition"]
SetDimension = Literal["body_type", "color", "body_type_color", "carrier_type"]
SetDeclaration = Literal["pending", "all_allowed_confirmed", "allow_list", "deny_list"]
NonSetConditionKey = Literal[
    "supply",
    "storage_exit",
    "physical_fit",
    "interlock",
    "operation_prerequisite",
    "line_lock",
    "reentry",
]
ConditionKey = Literal[
    "supply",
    "storage_exit",
    "physical_fit",
    "interlock",
    "operation_prerequisite",
    "line_lock",
    "reentry",
    "body_type",
    "color",
    "body_type_color",
    "carrier_type",
]
ApplicabilityStatus = Literal["applicable", "not_applicable", "pending"]
CatalogKind = Literal["body_type", "color", "carrier_type"]
CatalogItemSourceKind = Literal["source", "manual"]
ResourceKind = Literal["equipment", "positions", "throughput"]
MeteringKind = Literal["node", "in_edges", "out_edges"]
BoundaryVerification = Literal["verified", "review_required"]
BoundaryLimitKind = Literal[
    "route",
    "stopped_spray",
    "capability",
    "role",
    "pvc_oven_mode",
    "resource",
    "rule",
    "rule_applicability",
]
PermitViewName = Literal["permitted", "production", "storage", "transit"]
DecisionResult = Literal["excluded", "blocked", "review_required", "passed"]
StorageExitState = Literal["review_required", "confirmed"]
MigrationCategory = Literal["carried", "review_required", "mismatch", "added"]

STEP_CODES_BY_OPERATION: dict[str, frozenset[str]] = {
    "electrocoat": frozenset({"electrocoat"}),
    "dry": frozenset({"dry"}),
    "sand": frozenset({"sand"}),
    "spray": frozenset({"pvc_seal", "main_color", "blacktop", "respray"}),
}
SET_DIMENSIONS: frozenset[str] = frozenset({"body_type", "color", "body_type_color", "carrier_type"})
NON_SET_CONDITION_KEYS: frozenset[str] = frozenset({
    "supply",
    "storage_exit",
    "physical_fit",
    "interlock",
    "operation_prerequisite",
    "line_lock",
    "reentry",
})
PERMIT_VIEW_ORDER: tuple[PermitViewName, ...] = ("permitted", "production", "storage", "transit")
PURPOSES: tuple[Purpose, ...] = ("production", "storage", "transit")


class FrozenRecord(Record):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)


class VersionRef(FrozenRecord):
    id: Nonblank
    version: PositiveInt


class PurposeKey(FrozenRecord):
    edge_id: Nonblank
    purpose: Purpose


PlainObjectType = Literal[
    "node",
    "edge",
    "mapping",
    "capability",
    "production_section",
    "baseline_role",
    "production_relation",
    "pvc_oven_mode",
    "rule_applicability",
]
VersionedObjectType = Literal["rule", "catalog", "resource"]


class PlainObjectKey(FrozenRecord):
    type: PlainObjectType
    id: Nonblank


class PurposePermissionKey(FrozenRecord):
    type: Literal["purpose_permission"]
    id: Nonblank
    purpose: Purpose


class VersionedObjectKey(FrozenRecord):
    type: VersionedObjectType
    id: Nonblank
    version: PositiveInt


ObjectKey = Annotated[
    PlainObjectKey | PurposePermissionKey | VersionedObjectKey,
    Field(discriminator="type"),
]

RuleApplicabilityTargetPlainType = Literal[
    "capability", "edge", "baseline_role", "production_relation", "pvc_oven_mode"
]


class RuleApplicabilityTargetPlainKey(FrozenRecord):
    type: RuleApplicabilityTargetPlainType
    id: Nonblank


class RuleApplicabilityTargetResourceKey(FrozenRecord):
    type: Literal["resource"]
    id: Nonblank
    version: PositiveInt


RuleApplicabilityTargetKey = Annotated[
    RuleApplicabilityTargetPlainKey | PurposePermissionKey | RuleApplicabilityTargetResourceKey,
    Field(discriminator="type"),
]


class ResourceTargetPlainKey(FrozenRecord):
    type: Literal["node", "edge", "capability"]
    id: Nonblank


ResourceTargetKey = Annotated[
    ResourceTargetPlainKey | PurposePermissionKey,
    Field(discriminator="type"),
]


class StorageExitOwnerKey(FrozenRecord):
    type: Literal["capability", "pvc_oven_mode"]
    id: Nonblank


class StorageExitEntryEdgeKey(FrozenRecord):
    type: Literal["edge"]
    id: Nonblank


StorageExitEntryKey = Annotated[
    StorageExitEntryEdgeKey | PurposePermissionKey,
    Field(discriminator="type"),
]


def make_object_key(
    obj_type: str,
    obj_id: str,
    *,
    purpose: Purpose | None = None,
    version: int | None = None,
) -> ObjectKey:
    if obj_type == "purpose_permission":
        if purpose is None:
            raise ValueError("purpose_permission key requires purpose")
        return PurposePermissionKey(type="purpose_permission", id=obj_id, purpose=purpose)
    if obj_type in ("rule", "catalog", "resource"):
        if version is None:
            raise ValueError(f"{obj_type} key requires version")
        return VersionedObjectKey(type=obj_type, id=obj_id, version=version)  # type: ignore[arg-type]
    return PlainObjectKey(type=obj_type, id=obj_id)  # type: ignore[arg-type]


def normalize_object_key(key: Any) -> ObjectKey:
    """Convert any narrowed ObjectKey subtype (target/owner/entry) into canonical ObjectKey."""
    if isinstance(key, (PlainObjectKey, PurposePermissionKey, VersionedObjectKey)):
        return key
    obj_type = key.type
    if obj_type == "purpose_permission":
        return PurposePermissionKey(type="purpose_permission", id=key.id, purpose=key.purpose)
    if obj_type in ("rule", "catalog", "resource"):
        return VersionedObjectKey(type=obj_type, id=key.id, version=key.version)
    return PlainObjectKey(type=obj_type, id=key.id)


def object_key_order(key: Any) -> tuple[str, str, str, int]:
    return (
        key.type,
        key.id,
        getattr(key, "purpose", None) or "",
        getattr(key, "version", None) or 0,
    )


def version_ref_order(ref: VersionRef) -> tuple[str, int]:
    return (ref.id, ref.version)


def purpose_key_order(key: PurposeKey) -> tuple[str, str]:
    return (key.edge_id, key.purpose)


class IssueV2(Record):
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
    purpose: Purpose | None = None
    version: PositiveInt | None = None
    related_objects: list[ObjectKey] = Field(default_factory=list)
    witness_edge_ids: list[Nonblank] = Field(default_factory=list)
    reason: Nonblank | None = None


def issue_v2(
    code: str,
    object_type: str,
    object_id: str | None,
    path: str,
    message: str,
    suggestion: str,
    *,
    severity: Severity = "error",
    related_ids: list[str] | None = None,
    keys: list[DeviceKey] | None = None,
    source_paths: list[str] | None = None,
    purpose: Purpose | None = None,
    version: int | None = None,
    related_objects: list[ObjectKey] | None = None,
    witness_edge_ids: list[str] | None = None,
    reason: str | None = None,
) -> IssueV2:
    seen_rel: set[ObjectKey] = set()
    rel_objs: list[ObjectKey] = []
    for item in (related_objects or []):
        nk = normalize_object_key(item)
        if nk not in seen_rel:
            seen_rel.add(nk)
            rel_objs.append(nk)
    return IssueV2(
        severity=severity,
        code=code,
        object_type=object_type,
        object_id=object_id,
        path=path,
        message=message,
        suggestion=suggestion,
        related_ids=list(related_ids or []),
        keys=list(keys or []),
        source_paths=list(source_paths or []),
        purpose=purpose,
        version=version,
        related_objects=rel_objs,
        witness_edge_ids=list(witness_edge_ids or []),
        reason=reason,
    )


def upgrade_issue_to_v2(item: Any) -> IssueV2:
    if isinstance(item, IssueV2):
        return item
    return IssueV2(
        severity=item.severity,
        code=item.code,
        object_type=item.object_type,
        object_id=item.object_id,
        path=item.path,
        message=item.message,
        suggestion=item.suggestion,
        related_ids=list(item.related_ids),
        keys=list(item.keys),
        source_paths=list(item.source_paths),
        purpose=None,
        version=None,
        related_objects=[],
        witness_edge_ids=[],
        reason=None,
    )


def issue_v2_sort_key(it: IssueV2) -> tuple:
    order = {"error": 0, "review": 1, "warning": 2}
    return (
        order[it.severity],
        it.object_type,
        it.object_id or "",
        it.path,
        it.code,
        it.purpose or "",
        it.version or 0,
        it.reason or "",
        tuple(it.witness_edge_ids),
        tuple(object_key_order(obj) for obj in it.related_objects),
    )


def sorted_issues_v2(items: list[IssueV2]) -> list[IssueV2]:
    return sorted((upgrade_issue_to_v2(it) for it in items), key=issue_v2_sort_key)


class ReviewedV2(Record):
    review_status: ReviewStatus
    evidence: list[Evidence]
    owner: str | None
    effective_from: ModelDate | None
    context: str | None


class ProcessSection(Record):
    section_id: Nonblank
    name: Nonblank
    kind: ProcessSectionKind


class NodeV2(ReviewedV2):
    node_id: Nonblank
    name: Nonblank
    kind: Literal["process", "buffer", "transfer", "boundary"]
    group_id: Nonblank | None
    line: Nonblank | None
    binding_status: Literal["mapped", "not_required", "pending"]
    note: str
    process_section_id: Nonblank | None


class ExitPath(Record):
    edge_ids: Annotated[list[Nonblank], Field(min_length=1)]
    purpose: Purpose
    rule_applicability_ids: list[Nonblank]
    existing_stock_evidence: Evidence | None


class Capability(ReviewedV2):
    capability_id: Nonblank
    node_id: Nonblank
    kind: CapabilityKind
    operation: OperationKind | None
    step_codes: list[StepCode]
    rule_applicability_ids: list[Nonblank]
    resource_refs: list[VersionRef]
    exit_paths: list[ExitPath]


class ChannelIdentity(Record):
    channel_id: Nonblank
    station_sequence: list[Nonblank]
    evidence: Evidence


class EdgeV2(ReviewedV2):
    edge_id: Nonblank
    from_id: Nonblank
    to_id: Nonblank
    kind: Literal["forward", "cross_line", "sequencing", "rework", "bypass"]
    route_status: RouteStatusV2
    note: str
    rule_applicability_ids: list[Nonblank]
    resource_refs: list[VersionRef]
    production_capability_ids: list[Nonblank]
    storage_capability_ids: list[Nonblank]
    transit_capability_ids: list[Nonblank]
    channel_identity: ChannelIdentity | None


class PurposePermission(ReviewedV2):
    edge_id: Nonblank
    purpose: Purpose
    route_status: PurposeRouteStatus
    capability_ids: list[Nonblank]
    rule_applicability_ids: list[Nonblank]
    resource_refs: list[VersionRef]


class ProductionSection(ReviewedV2):
    production_section_id: Nonblank
    process_section_id: Nonblank
    operation: OperationKind | None
    step_codes: list[StepCode]
    line_policy: LinePolicy


class BaselineRole(ReviewedV2):
    role_id: Nonblank
    kind: BaselineRoleKind
    production_section_id: Nonblank | None
    node_id: Nonblank
    edge_id: Nonblank | None
    mapping_ids: list[Nonblank]


class ProductionRelation(ReviewedV2):
    relation_id: Nonblank
    production_section_id: Nonblank
    edge_id: Nonblank
    kind: ProductionRelationKind
    rule_applicability_ids: list[Nonblank]


class BaselineV2(Record):
    pre_start_ids: list[Nonblank]
    spray_ids: list[Nonblank]
    stopped_spray_ids: list[Nonblank]
    conditional_edge_ids: list[Nonblank]
    conditional_purposes: list[PurposeKey]


class PvcOvenMode(ReviewedV2):
    node_id: Nonblank
    configuration: PvcOvenConfig
    rule_applicability_ids: list[Nonblank]
    exit_paths: list[ExitPath]


class BodyTypeColorCode(FrozenRecord):
    body_type: Nonblank
    color: Nonblank


class SingleSetCoverage(Record):
    catalog_refs: Annotated[list[VersionRef], Field(min_length=1)]
    codes: Annotated[list[Nonblank], Field(min_length=1)]


class PairSetCoverage(Record):
    catalog_refs: Annotated[list[VersionRef], Field(min_length=1)]
    codes: Annotated[list[BodyTypeColorCode], Field(min_length=1)]


class SingleSetDefinition(Record):
    dimension: Literal["body_type", "color", "carrier_type"]
    declaration: SetDeclaration
    codes: list[Nonblank]
    complete: bool
    unlisted_denied: bool
    coverage: SingleSetCoverage | None


class PairSetDefinition(Record):
    dimension: Literal["body_type_color"]
    declaration: SetDeclaration
    codes: list[BodyTypeColorCode]
    complete: bool
    unlisted_denied: bool
    coverage: PairSetCoverage | None


SetRuleDefinition = Annotated[
    SingleSetDefinition | PairSetDefinition,
    Field(discriminator="dimension"),
]


class ConditionRuleDefinition(Record):
    condition_key: NonSetConditionKey
    statement: Nonblank
    required_inputs: list[Nonblank]


class SetRule(ReviewedV2):
    rule_id: Nonblank
    version: PositiveInt
    source_kind: RuleSourceKind
    source: Evidence | None
    kind: Literal["set"]
    definition: SetRuleDefinition


class ConditionRule(ReviewedV2):
    rule_id: Nonblank
    version: PositiveInt
    source_kind: RuleSourceKind
    source: Evidence | None
    kind: Literal["condition"]
    definition: ConditionRuleDefinition


Rule = Annotated[SetRule | ConditionRule, Field(discriminator="kind")]


class RuleApplicability(ReviewedV2):
    applicability_id: Nonblank
    target: RuleApplicabilityTargetKey
    process_section_id: Nonblank | None
    production_section_id: Nonblank | None
    operation: OperationKind | None
    step_codes: list[StepCode]
    condition_key: ConditionKey
    status: ApplicabilityStatus
    rule_ref: VersionRef | None


class CatalogItem(Record):
    code: Nonblank
    label: Nonblank
    source_kind: CatalogItemSourceKind
    source_missing: bool


class Catalog(ReviewedV2):
    catalog_id: Nonblank
    version: PositiveInt
    kind: CatalogKind
    source: Evidence | None
    items: list[CatalogItem]


class ResourceMetering(Record):
    kind: MeteringKind
    node_id: Nonblank
    edge_ids: list[Nonblank]


class Resource(ReviewedV2):
    resource_id: Nonblank
    version: PositiveInt
    name: Nonblank
    kind: ResourceKind
    targets: list[ResourceTargetKey]
    metering: ResourceMetering | None
    rule_applicability_ids: list[Nonblank]
    position_mapping_ids: list[Nonblank]


class ScopeV2(Record):
    purpose: Literal["candidate", "confirmed"]
    context: Nonblank
    as_of: ModelDate
    node_ids: list[Nonblank]
    edge_ids: list[Nonblank]
    mapping_ids: list[Nonblank]
    purpose_keys: list[PurposeKey]
    capability_ids: list[Nonblank]
    production_section_ids: list[Nonblank]
    baseline_role_ids: list[Nonblank]
    production_relation_ids: list[Nonblank]
    pvc_oven_node_ids: list[Nonblank]
    rule_applicability_ids: list[Nonblank]
    rule_refs: list[VersionRef]
    catalog_refs: list[VersionRef]
    resource_refs: list[VersionRef]


class MigrationDifference(Record):
    category: MigrationCategory
    key: ObjectKey | None
    source_path: str | None
    target_path: str | None
    before: str | None
    after: str | None
    evidence: list[Evidence]
    reason: Nonblank


class Migration(Record):
    source_model_id: Nonblank
    source_kind: Literal["draft", "release"]
    source_revision: PositiveInt
    source_sha256: Digest
    request_id: UuidLower
    differences: list[MigrationDifference]


class BoundaryIdentity(Record):
    node_id: Nonblank | None
    device_keys: list[DeviceKey]
    from_id: Nonblank | None
    to_id: Nonblank | None
    from_device_keys: list[DeviceKey]
    to_device_keys: list[DeviceKey]
    channel_identity: ChannelIdentity | None


class RouteLimitValue(Record):
    route_status: RouteStatusV2
    purpose: Purpose | None


class RouteBoundaryLimit(Record):
    kind: Literal["route"]
    context: Nonblank
    as_of: ModelDate
    value: RouteLimitValue


class StoppedSprayBoundaryLimit(Record):
    kind: Literal["stopped_spray"]
    context: Nonblank
    as_of: ModelDate
    value: Literal[True]


class CapabilityBoundaryLimit(Record):
    kind: Literal["capability"]
    context: Nonblank
    as_of: ModelDate
    value: Capability


class RoleBoundaryLimit(Record):
    kind: Literal["role"]
    context: Nonblank
    as_of: ModelDate
    value: BaselineRole


class PvcOvenModeBoundaryLimit(Record):
    kind: Literal["pvc_oven_mode"]
    context: Nonblank
    as_of: ModelDate
    value: PvcOvenMode


class ResourceBoundaryLimit(Record):
    kind: Literal["resource"]
    context: Nonblank
    as_of: ModelDate
    value: Resource


class RuleBoundaryLimit(Record):
    kind: Literal["rule"]
    context: Nonblank
    as_of: ModelDate
    value: Rule


class RuleApplicabilityBoundaryLimit(Record):
    kind: Literal["rule_applicability"]
    context: Nonblank
    as_of: ModelDate
    value: RuleApplicability


BoundaryLimit = Annotated[
    RouteBoundaryLimit
    | StoppedSprayBoundaryLimit
    | CapabilityBoundaryLimit
    | RoleBoundaryLimit
    | PvcOvenModeBoundaryLimit
    | ResourceBoundaryLimit
    | RuleBoundaryLimit
    | RuleApplicabilityBoundaryLimit,
    Field(discriminator="kind"),
]


class BoundaryReplacement(Record):
    context: Nonblank
    as_of: ModelDate
    revision: PositiveInt
    key: ObjectKey
    purpose: Purpose | None


class BoundaryEntry(Record):
    subject: ObjectKey
    identity: BoundaryIdentity
    limit: BoundaryLimit
    evidence: list[Evidence]
    successor_keys: list[ObjectKey]
    replacements: list[BoundaryReplacement]


class BaselineBoundary(Record):
    context: Nonblank
    as_of: ModelDate
    source_revision: PositiveInt | None
    verification: BoundaryVerification
    entries: list[BoundaryEntry]


class ExcludedObjectV2(Record):
    key: ObjectKey
    reason: Nonblank


class ChecklistV2(Record):
    issues: list[IssueV2]
    excluded: list[ExcludedObjectV2]
    unassigned_keys: list[DeviceKey]


class PermitDecision(Record):
    key: ObjectKey
    result: DecisionResult
    reasons: list[IssueV2]


class StorageExitStatus(Record):
    owner_key: StorageExitOwnerKey
    entry_key: StorageExitEntryKey | None
    storage_exit_status: StorageExitState
    witness_edge_ids: list[Nonblank]
    reasons: list[IssueV2]


class PermitView(Record):
    view: PermitViewName
    node_ids: list[Nonblank]
    edge_ids: list[Nonblank]
    decisions: list[PermitDecision]
    storage_exits: list[StorageExitStatus]


class FreezeAdmission(Record):
    """Admission evidence frozen with a batch 3 release."""

    missing_code_blocks: list[IssueV2]
    boundary_vouchers: list[BoundaryReplacement]


class FreezeV2(Record):
    validation_version: Literal["2.0"]
    dependency_keys: list[ObjectKey]
    permits: Annotated[list[PermitView], Field(min_length=4, max_length=4)]
    admission: FreezeAdmission | None = Field(default=None, exclude_if=lambda value: value is None)
    content_sha256: Digest


class ProcessModelV2(Record):
    schema_version: Literal["2.0"]
    model_id: Nonblank
    name: Nonblank
    revision: PositiveInt
    updated_at: Timestamp
    device_sha256: Digest
    device_index: list[DeviceRow]
    nodes: list[NodeV2]
    edges: list[EdgeV2]
    groups: list[Group]
    excluded_keys: list[ExcludedKey]
    process_sections: list[ProcessSection]
    capabilities: list[Capability]
    purpose_permissions: list[PurposePermission]
    production_sections: list[ProductionSection]
    baseline_roles: list[BaselineRole]
    production_relations: list[ProductionRelation]
    pvc_oven_modes: list[PvcOvenMode]
    rule_applicability: list[RuleApplicability]
    rules: list[Rule]
    catalogs: list[Catalog]
    resources: list[Resource]
    scope: ScopeV2
    baseline: BaselineV2
    layout: Layout
    migration: Migration | None
    baseline_boundary: BaselineBoundary


class DraftV2(ProcessModelV2):
    document_type: Literal["draft"]
    mappings: list[Mapping]


class ReleaseV2(ProcessModelV2):
    document_type: Literal["release"]
    mappings: list[ReleasedMapping]
    published_at: Timestamp
    checklist: ChecklistV2
    freeze: FreezeV2


class ReviewResult(Record):
    confirmed_keys: list[ObjectKey]
    rejected_confirm_keys: list[ObjectKey]
    demoted_keys: list[ObjectKey]
    removed_scope_only_keys: list[ObjectKey]
    permit_before: list[PermitView]
    permit_after: list[PermitView]
    issues: list[IssueV2]


class UpgradeBinding(Record):
    source_model_id: Nonblank
    source_kind: Literal["draft", "release"]
    source_revision: PositiveInt
    source_sha256: Digest
    target_model_id: Nonblank
    request_id: UuidLower
    observed_device_sha256: Digest | None
    background_sha256: Digest | None
    differences_sha256: Digest


class UpgradePreview(Record):
    binding: UpgradeBinding
    preview_sha256: Digest
    differences: list[MigrationDifference]
    can_apply: bool
    issues: list[IssueV2] = Field(default_factory=list)


class UpgradeReceipt(Record):
    binding: UpgradeBinding
    preview_sha256: Digest
    initial_revision: Literal[1]
    initial_draft_sha256: Digest


class UpgradeResult(Record):
    target_model_id: Nonblank
    initial_revision: Literal[1]
    initial_draft_sha256: Digest
    current_revision: PositiveInt | None
    issues: list[IssueV2]


DocumentV2 = Annotated[DraftV2 | ReleaseV2, Field(discriminator="document_type")]
_DOCUMENT_V2 = TypeAdapter(DocumentV2)
_OBJECT_KEY_LIST = TypeAdapter(list[ObjectKey])


_DISCRIMINATOR_TAGS = frozenset({
    "draft",
    "release",
    "PlainObjectKey",
    "PurposePermissionKey",
    "VersionedObjectKey",
    "RuleApplicabilityTargetPlainKey",
    "RuleApplicabilityTargetResourceKey",
    "ResourceTargetPlainKey",
    "StorageExitEntryEdgeKey",
    "SetRule",
    "ConditionRule",
    "SingleSetDefinition",
    "PairSetDefinition",
    "RouteBoundaryLimit",
    "StoppedSprayBoundaryLimit",
    "CapabilityBoundaryLimit",
    "RoleBoundaryLimit",
    "PvcOvenModeBoundaryLimit",
    "ResourceBoundaryLimit",
    "RuleBoundaryLimit",
    "RuleApplicabilityBoundaryLimit",
    "node",
    "edge",
    "mapping",
    "capability",
    "purpose_permission",
    "production_section",
    "baseline_role",
    "production_relation",
    "pvc_oven_mode",
    "rule_applicability",
    "rule",
    "catalog",
    "resource",
    "set",
    "condition",
    "body_type",
    "color",
    "carrier_type",
    "body_type_color",
    "route",
    "stopped_spray",
    "role",
})


def _clean_pydantic_loc(loc: tuple[object, ...], root_data: Any) -> tuple[object, ...]:
    """Strip Pydantic discriminated-union variant tags from error locations."""
    if loc and loc[0] in ("draft", "release"):
        loc = loc[1:]
    cleaned: list[object] = []
    cur = root_data
    idx = 0
    while idx < len(loc):
        part = loc[idx]
        if isinstance(cur, dict):
            if part in cur:
                cleaned.append(part)
                cur = cur[part]
                idx += 1
                continue
            # Check if this is a union tag followed by an actual field or missing field.
            if isinstance(part, str) and part in _DISCRIMINATOR_TAGS and idx + 1 < len(loc):
                idx += 1
                continue
            cleaned.append(part)
            cur = None
            idx += 1
        elif isinstance(cur, list):
            if isinstance(part, int) and 0 <= part < len(cur):
                cleaned.append(part)
                cur = cur[part]
                idx += 1
                continue
            if isinstance(part, str) and part in _DISCRIMINATOR_TAGS and idx + 1 < len(loc):
                idx += 1
                continue
            cleaned.append(part)
            cur = None
            idx += 1
        else:
            if isinstance(part, str) and part in _DISCRIMINATOR_TAGS and idx + 1 < len(loc):
                idx += 1
                continue
            cleaned.append(part)
            idx += 1
    return tuple(cleaned)


def _object_at_v2(data: Any, location: tuple[object, ...]) -> tuple[str, str | None, Purpose | None, int | None]:
    collections = {
        "nodes": ("node", "node_id"),
        "edges": ("edge", "edge_id"),
        "mappings": ("mapping", "mapping_id"),
        "groups": ("group", "group_id"),
        "process_sections": ("process_section", "section_id"),
        "capabilities": ("capability", "capability_id"),
        "purpose_permissions": ("purpose_permission", "edge_id"),
        "production_sections": ("production_section", "production_section_id"),
        "baseline_roles": ("baseline_role", "role_id"),
        "production_relations": ("production_relation", "relation_id"),
        "pvc_oven_modes": ("pvc_oven_mode", "node_id"),
        "rule_applicability": ("rule_applicability", "applicability_id"),
        "rules": ("rule", "rule_id"),
        "catalogs": ("catalog", "catalog_id"),
        "resources": ("resource", "resource_id"),
    }
    if len(location) > 1 and isinstance(data, dict) and location[0] in collections:
        coll, index = location[0], location[1]
        rows = data.get(coll)
        if isinstance(rows, list) and isinstance(index, int) and 0 <= index < len(rows):
            kind, id_field = collections[coll]
            row = rows[index]
            if isinstance(row, dict):
                ident = row.get(id_field)
                oid = ident if isinstance(ident, str) and ident.strip() else None
                purpose = None
                version = None
                if kind == "purpose_permission":
                    raw_p = row.get("purpose")
                    if raw_p in PURPOSES:
                        purpose = raw_p
                elif kind in ("rule", "catalog", "resource"):
                    raw_v = row.get("version")
                    if type(raw_v) is int and raw_v > 0:
                        version = raw_v
                return kind, oid, purpose, version
    return "model", None, None, None


def parse_object_keys(raw: Any, *, field_name: str = "confirm_keys") -> list[ObjectKey]:
    """Strictly parse a list of ObjectKey dicts, reporting exact JSON Pointer errors."""
    if not isinstance(raw, list):
        raise TopologyError([
            issue_v2(
                "FORMAT_INVALID",
                "model",
                None,
                pointer(field_name),
                f"Expected a list of ObjectKey objects for {field_name}",
                "Provide a JSON array of valid ObjectKey objects",
                reason="invalid_object_key_list",
            )
        ])
    try:
        parsed = _OBJECT_KEY_LIST.validate_python(raw)
    except ValidationError as exc:
        issues: list[IssueV2] = []
        wrapper = {field_name: raw}
        for entry in exc.errors(include_input=False, include_url=False):
            loc = _clean_pydantic_loc((field_name, *entry["loc"]), wrapper)
            issues.append(
                issue_v2(
                    "FORMAT_INVALID",
                    "model",
                    None,
                    pointer(*loc),
                    entry["msg"],
                    "Provide a complete ObjectKey with the discriminator fields for its type",
                    reason="invalid_object_key",
                )
            )
        raise TopologyError(issues) from exc
    return parsed


def compute_release_v2_content_sha256(doc: ReleaseV2 | dict[str, Any]) -> str:
    """Compute freeze.content_sha256 by removing freeze.content_sha256 and canonicalizing."""
    raw = doc.model_dump(mode="python", warnings=False) if isinstance(doc, ReleaseV2) else dict(doc)
    freeze = raw.get("freeze")
    if not isinstance(freeze, dict):
        raise ValueError("Missing freeze block")
    payload = dict(raw)
    freeze_copy = {k: v for k, v in freeze.items() if k != "content_sha256"}
    payload["freeze"] = freeze_copy
    return canonical_sha256(payload)


def parse_document_v2(data: bytes | dict[str, Any] | DraftV2 | ReleaseV2) -> DraftV2 | ReleaseV2:
    """Strictly validate a 2.0 Draft or Release document."""
    if isinstance(data, (DraftV2, ReleaseV2)):
        data = data.model_dump(mode="python", warnings=False)
    if isinstance(data, bytes):
        try:
            data = strict_json(data)
        except (ValueError, RecursionError) as exc:
            raise error("FORMAT_INVALID", "", str(exc), "Provide a strict UTF-8 JSON document") from exc
    if not isinstance(data, dict):
        raise error("FORMAT_INVALID", "", "Document root must be a JSON object",
                    "Provide a strict UTF-8 JSON object")
    try:
        return _DOCUMENT_V2.validate_python(data)
    except ValidationError as exc:
        issues: list[IssueV2] = []
        for entry in exc.errors(include_input=False, include_url=False):
            location = _clean_pydantic_loc(entry["loc"], data)
            code = "FORMAT_INVALID"
            if location[:2] == ("layout", "background") and location[-1:] == ("path",):
                code = "PATH_INVALID"
            if any(part in ("selected_keys", "resolved_keys", "excluded_keys", "device_index")
                   for part in location) and location[-1:] in (("plc",), ("tag",)):
                code = "KEY_SHAPE"
            kind, oid, purpose, version = _object_at_v2(data, location)
            issues.append(
                issue_v2(
                    code,
                    kind,
                    oid,
                    pointer(*location),
                    entry["msg"],
                    "Correct the indicated field",
                    purpose=purpose,
                    version=version,
                )
            )
        raise TopologyError(issues) from exc


def document_schema_v2() -> dict[str, Any]:
    return _DOCUMENT_V2.json_schema()


def encode_document_v2(model: DraftV2 | ReleaseV2) -> bytes:
    return (model.model_dump_json(indent=2) + "\n").encode("utf-8")


def empty_scope_v2(context: str, as_of: str) -> ScopeV2:
    return ScopeV2(
        purpose="candidate",
        context=context,
        as_of=as_of,
        node_ids=[],
        edge_ids=[],
        mapping_ids=[],
        purpose_keys=[],
        capability_ids=[],
        production_section_ids=[],
        baseline_role_ids=[],
        production_relation_ids=[],
        pvc_oven_node_ids=[],
        rule_applicability_ids=[],
        rule_refs=[],
        catalog_refs=[],
        resource_refs=[],
    )


def empty_baseline_v2() -> BaselineV2:
    return BaselineV2(
        pre_start_ids=[],
        spray_ids=[],
        stopped_spray_ids=[],
        conditional_edge_ids=[],
        conditional_purposes=[],
    )


def empty_boundary_v2(context: str, as_of: str, *, source_revision: int | None = None) -> BaselineBoundary:
    return BaselineBoundary(
        context=context,
        as_of=as_of,
        source_revision=source_revision,
        verification="verified",
        entries=[],
    )


def scope_all_keys(scope: ScopeV2) -> set[ObjectKey]:
    """Return the deduplicated set of all ObjectKeys selected in a 2.0 Scope."""
    result: set[ObjectKey] = set()
    for nid in scope.node_ids:
        result.add(PlainObjectKey(type="node", id=nid))
    for eid in scope.edge_ids:
        result.add(PlainObjectKey(type="edge", id=eid))
    for mid in scope.mapping_ids:
        result.add(PlainObjectKey(type="mapping", id=mid))
    for pk in scope.purpose_keys:
        result.add(PurposePermissionKey(type="purpose_permission", id=pk.edge_id, purpose=pk.purpose))
    for cid in scope.capability_ids:
        result.add(PlainObjectKey(type="capability", id=cid))
    for psid in scope.production_section_ids:
        result.add(PlainObjectKey(type="production_section", id=psid))
    for rid in scope.baseline_role_ids:
        result.add(PlainObjectKey(type="baseline_role", id=rid))
    for rel_id in scope.production_relation_ids:
        result.add(PlainObjectKey(type="production_relation", id=rel_id))
    for nid in scope.pvc_oven_node_ids:
        result.add(PlainObjectKey(type="pvc_oven_mode", id=nid))
    for raid in scope.rule_applicability_ids:
        result.add(PlainObjectKey(type="rule_applicability", id=raid))
    for ref in scope.rule_refs:
        result.add(VersionedObjectKey(type="rule", id=ref.id, version=ref.version))
    for ref in scope.catalog_refs:
        result.add(VersionedObjectKey(type="catalog", id=ref.id, version=ref.version))
    for ref in scope.resource_refs:
        result.add(VersionedObjectKey(type="resource", id=ref.id, version=ref.version))
    return result


def is_scope_empty_v2(scope: ScopeV2) -> bool:
    return not (
        scope.node_ids
        or scope.edge_ids
        or scope.mapping_ids
        or scope.purpose_keys
        or scope.capability_ids
        or scope.production_section_ids
        or scope.baseline_role_ids
        or scope.production_relation_ids
        or scope.pvc_oven_node_ids
        or scope.rule_applicability_ids
        or scope.rule_refs
        or scope.catalog_refs
        or scope.resource_refs
    )


def clear_scope_v2(scope: ScopeV2) -> None:
    scope.purpose = "candidate"
    scope.node_ids = []
    scope.edge_ids = []
    scope.mapping_ids = []
    scope.purpose_keys = []
    scope.capability_ids = []
    scope.production_section_ids = []
    scope.baseline_role_ids = []
    scope.production_relation_ids = []
    scope.pvc_oven_node_ids = []
    scope.rule_applicability_ids = []
    scope.rule_refs = []
    scope.catalog_refs = []
    scope.resource_refs = []


def apply_keys_to_scope_v2(scope: ScopeV2, retained: set[ObjectKey]) -> None:
    """Filter existing scope lists in-place to retain only keys in `retained`."""
    scope.node_ids = [x for x in scope.node_ids if PlainObjectKey(type="node", id=x) in retained]
    scope.edge_ids = [x for x in scope.edge_ids if PlainObjectKey(type="edge", id=x) in retained]
    scope.mapping_ids = [x for x in scope.mapping_ids if PlainObjectKey(type="mapping", id=x) in retained]
    scope.purpose_keys = [
        x for x in scope.purpose_keys
        if PurposePermissionKey(type="purpose_permission", id=x.edge_id, purpose=x.purpose) in retained
    ]
    scope.capability_ids = [x for x in scope.capability_ids if PlainObjectKey(type="capability", id=x) in retained]
    scope.production_section_ids = [
        x for x in scope.production_section_ids if PlainObjectKey(type="production_section", id=x) in retained
    ]
    scope.baseline_role_ids = [
        x for x in scope.baseline_role_ids if PlainObjectKey(type="baseline_role", id=x) in retained
    ]
    scope.production_relation_ids = [
        x for x in scope.production_relation_ids if PlainObjectKey(type="production_relation", id=x) in retained
    ]
    scope.pvc_oven_node_ids = [
        x for x in scope.pvc_oven_node_ids if PlainObjectKey(type="pvc_oven_mode", id=x) in retained
    ]
    scope.rule_applicability_ids = [
        x for x in scope.rule_applicability_ids if PlainObjectKey(type="rule_applicability", id=x) in retained
    ]
    scope.rule_refs = [
        x for x in scope.rule_refs if VersionedObjectKey(type="rule", id=x.id, version=x.version) in retained
    ]
    scope.catalog_refs = [
        x for x in scope.catalog_refs if VersionedObjectKey(type="catalog", id=x.id, version=x.version) in retained
    ]
    scope.resource_refs = [
        x for x in scope.resource_refs if VersionedObjectKey(type="resource", id=x.id, version=x.version) in retained
    ]
    if scope.purpose == "confirmed" and not scope.node_ids:
        clear_scope_v2(scope)
