"""Evaluate one rule applicability against example values without executing expressions."""

from typing import Literal

from .model import Nonblank, Record
from .model_v2 import BodyTypeColorCode, Rule, RuleApplicability, SetDeclaration, VersionedObjectKey

ConditionResult = Literal["passed", "blocked", "pending", "not_applicable"]


class RuleValues(Record):
    body_type: Nonblank | None = None
    color: Nonblank | None = None
    carrier_type: Nonblank | None = None


class RuleConditionResult(Record):
    applicability_id: Nonblank
    rule_key: VersionedObjectKey | None
    result: ConditionResult
    missing_fields: list[str]
    matched_code: str | BodyTypeColorCode | None
    reason: str
    declaration: SetDeclaration | None


def evaluate_condition(
    applicability: RuleApplicability,
    rule: Rule | None,
    values: RuleValues,
    *,
    applicability_confirmed: bool,
    rule_confirmed: bool,
    coverage_confirmed: bool,
) -> RuleConditionResult:
    key = applicability.rule_ref
    definition = rule.definition if rule is not None and rule.kind == "set" else None
    supplied = values.model_dump()
    fields = []
    if applicability.condition_key == "body_type_color":
        fields = ["body_type", "color"]
    elif applicability.condition_key in supplied:
        fields = [applicability.condition_key]
    elif rule is not None and rule.kind == "condition":
        fields = rule.definition.required_inputs
    missing = [field for field in fields if supplied.get(field) is None]

    def result(status, reason, matched=None, *, missing_fields=missing):
        return RuleConditionResult(
            applicability_id=applicability.applicability_id,
            rule_key=VersionedObjectKey(type="rule", id=key.id, version=key.version) if key else None,
            result=status, missing_fields=missing_fields, matched_code=matched, reason=reason,
            declaration=definition.declaration if definition is not None else None,
        )

    if not applicability_confirmed or applicability.status == "pending":
        return result("pending", "applicability_pending")
    if applicability.status == "not_applicable":
        return result("not_applicable", "not_applicable", missing_fields=[])
    if not rule_confirmed:
        return result("pending", "rule_pending")
    if missing:
        return result("pending", "missing_input")
    if definition is None:
        return result("pending", "condition_requires_evidence")

    value = (
        BodyTypeColorCode(body_type=values.body_type, color=values.color)
        if definition.dimension == "body_type_color" else supplied[definition.dimension]
    )
    if definition.declaration == "pending":
        return result("pending", "declaration_pending")
    if definition.declaration == "all_allowed_confirmed":
        return result("passed", "all_allowed")
    if definition.declaration == "allow_list":
        if value in definition.codes:
            return result("passed", "listed_allowed", value)
        if definition.complete and definition.unlisted_denied:
            return result("blocked", "unlisted_denied")
    else:
        if value in definition.codes:
            return result("blocked", "listed_denied", value)
        if coverage_confirmed and definition.coverage is not None and value in definition.coverage.codes:
            return result("passed", "covered_complement", value)
    return result("pending", "unlisted")


def intersect_conditions(conditions: list[RuleConditionResult]) -> ConditionResult:
    for result in ("blocked", "pending", "passed"):
        if any(condition.result == result for condition in conditions):
            return result
    return "not_applicable"
