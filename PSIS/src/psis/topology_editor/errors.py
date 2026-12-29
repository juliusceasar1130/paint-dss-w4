"""Errors crossing the local HTTP boundary (1.0 & 2.0)."""

from __future__ import annotations

from collections.abc import Iterable
import re

from fastapi.responses import JSONResponse

from psis.topology.model import Issue, Release, TopologyError, issue, sorted_issues
from psis.topology.model_v2 import IssueV2, ReleaseV2, issue_v2, sorted_issues_v2

from .contracts import Conflict, ErrorState


# Diagnostics in these categories can interpolate an exception or source value.
_PUBLIC_MESSAGES = {
    "FORMAT_INVALID": "The indicated value does not match the expected format",
    "VERSION_UNSUPPORTED": "This model format version is unsupported",
    "PATH_INVALID": "Path is invalid or redirects outside the controlled directory",
    "IO_FAILED": "Required local input or storage is unavailable",
    "KEY_SHAPE": "The indicated device key or selection is invalid",
    "LABEL_MISSING": "The exact source label is unavailable",
    "KEY_OUTSIDE_LABEL": "The selected key is not available under this source label",
    "SOURCE_ALIAS": "The key appears under multiple source labels",
    "REF_MISSING": "The indicated reference does not identify an existing object",
    "ID_DUPLICATE": "This object ID appears more than once",
}


_PUBLIC_SUGGESTIONS = {
    "FORMAT_INVALID": "Correct the indicated value and retry",
    "VERSION_UNSUPPORTED": "Use a supported model format version",
    "PATH_INVALID": "Use a path inside the controlled directory",
    "IO_FAILED": "Check local model and device access before retrying",
    "KEY_SHAPE": "Select a valid device key or object",
    "LABEL_MISSING": "Refresh and select an available source label",
    "KEY_OUTSIDE_LABEL": "Select a key available under the chosen source label",
    "SOURCE_ALIAS": "Choose a source label that identifies the key uniquely",
    "REF_MISSING": "Select an existing object in this draft",
    "ID_DUPLICATE": "Use a unique object ID",
}

_POSIX_ROOT = r"/(?:home|Users|tmp|var|etc|opt|private|root|usr|mnt|srv|proc|sys|dev|bin|sbin)(?:/|$)"
_DRIVE = re.compile(r"[A-Za-z]:[/\\]")
_URL = re.compile(r"file://|https?://|ftp://", re.IGNORECASE)
_FILE_SUFFIX = r"\.(?:json|csv|py|txt|log|yaml|yml|env|ini|cfg|db|sql|xml|xlsx|xls|pdf|pem|key)"
_FILE_EXT = re.compile(rf"{_FILE_SUFFIX}$", re.IGNORECASE)
_INDEXED_PATH_SEGMENT = re.compile(r"(/[0-9]+/)(?:[A-Za-z]:\\|~1)[^/]*")
_CREDENTIAL = re.compile(
    r"(?:password|secret|api[_-]?key|credential|token)\s*[:=]", re.IGNORECASE)
_HTML_TAG = re.compile(r"<\s*[A-Za-z]")
_FREE_TEXT_DANGEROUS = re.compile(
    rf"[A-Za-z]:[/\\]|\\\\|file://|https?://|ftp://|<\s*[A-Za-z]|{_POSIX_ROOT}|"
    rf"(?<![A-Za-z0-9_])/(?:[A-Za-z0-9._-]+/)+[A-Za-z0-9._-]+{_FILE_SUFFIX}\b|"
    r"(?:password|secret|api[_-]?key|credential|token)\s*[:=]",
    re.IGNORECASE,
)


def _is_free_text_dangerous(text: str) -> bool:
    return bool(_FREE_TEXT_DANGEROUS.search(text))


def _safe_pointer(path: str) -> str:
    if (path.startswith(("\\", "//")) or _URL.search(path)
            or re.match(_POSIX_ROOT, path)):
        return ""
    if not path.startswith("/"):
        return "" if _DRIVE.search(path) or _HTML_TAG.search(path) or _CREDENTIAL.search(path) else path

    # A field name under a JSON array item can itself be a filesystem path.
    # Mask such single segments for whole-path detection, then redact them below.
    filesystem_candidate = _INDEXED_PATH_SEGMENT.sub(r"\1[redacted]", path)
    if _DRIVE.search(filesystem_candidate):
        return ""
    parent, _, leaf = filesystem_candidate.rpartition("/")
    if parent and _FILE_EXT.search(leaf):
        return ""

    def _clean_part(part: str) -> str:
        decoded = part.replace("~1", "/").replace("~0", "~")
        if (decoded.startswith(("/", "\\")) or _DRIVE.search(decoded)
                or _URL.search(decoded) or _HTML_TAG.search(decoded)
                or _CREDENTIAL.search(decoded)):
            return "[redacted]"
        return part

    return "/" + "/".join(_clean_part(part) for part in path[1:].split("/"))


def safe_issues(entries: Iterable[Issue | IssueV2]) -> list[Issue | IssueV2]:
    def _clean(entry):
        if entry.code in _PUBLIC_MESSAGES:
            message = _PUBLIC_MESSAGES[entry.code]
            suggestion = _PUBLIC_SUGGESTIONS.get(entry.code, "Correct the indicated value and retry")
        else:
            message = "The indicated value is invalid" if _is_free_text_dangerous(entry.message) else entry.message
            suggestion = (
                "Review the indicated object and correct the value"
                if _is_free_text_dangerous(entry.suggestion) else entry.suggestion
            )
        return entry.model_copy(update={
            "message": message,
            "suggestion": suggestion,
            "path": _safe_pointer(entry.path),
            "source_paths": [_safe_pointer(path) for path in entry.source_paths],
        })
    items = [_clean(entry) for entry in entries]
    if any(isinstance(it, IssueV2) for it in items):
        return sorted_issues_v2(items)  # type: ignore[return-value, arg-type]
    return sorted_issues(items)  # type: ignore[arg-type]


def safe_release_checklist(release: Release | ReleaseV2):
    """Project historic external warnings with only trusted display fields."""
    frozen_keys = {row.key for row in release.device_index}
    is_v2 = isinstance(release, ReleaseV2)
    findings = []
    for entry in release.checklist.issues:
        if entry.code == "BACKGROUND_MISSING":
            if is_v2:
                entry = issue_v2(
                    "BACKGROUND_MISSING",
                    "layout",
                    None,
                    "/layout/background/path",
                    "Referenced background was unavailable at publication",
                    "Review the retained background reference",
                    severity="warning",
                    reason="background_missing",
                )
            else:
                entry = issue(
                    "BACKGROUND_MISSING",
                    "layout",
                    None,
                    "/layout/background/path",
                    "Referenced background was unavailable at publication",
                    "Review the retained background reference",
                    severity="warning",
                )
        elif entry.code == "DUPLICATE_SOURCE_ROW":
            keys = [key for key in entry.keys if key in frozen_keys]
            if is_v2:
                entry = issue_v2(
                    "DUPLICATE_SOURCE_ROW",
                    "device",
                    None,
                    "/device_index",
                    "The source contained a duplicate key under one label",
                    "Review the frozen device index",
                    severity="warning",
                    keys=keys,
                    reason="duplicate_source_row",
                )
            else:
                entry = issue(
                    "DUPLICATE_SOURCE_ROW",
                    "device",
                    None,
                    "/device_index",
                    "The source contained a duplicate key under one label",
                    "Review the frozen device index",
                    severity="warning",
                    keys=keys,
                )
        findings.append(entry)
    return release.checklist.model_copy(update={"issues": safe_issues(findings)})


def _safe_permit_view(view):
    decisions = [
        decision.model_copy(update={"reasons": safe_issues(decision.reasons)})
        for decision in view.decisions
    ]
    storage_exits = [
        entry.model_copy(update={"reasons": safe_issues(entry.reasons)})
        for entry in view.storage_exits
    ]
    return view.model_copy(update={"decisions": decisions, "storage_exits": storage_exits})


def _safe_permits(permits):
    if permits is None:
        return None
    return [_safe_permit_view(view) for view in permits]


def _safe_review_result(result):
    if result is None:
        return None
    return result.model_copy(update={
        "issues": safe_issues(result.issues),
        "permit_before": _safe_permits(result.permit_before),
        "permit_after": _safe_permits(result.permit_after),
    })


def _safe_comparison(comparison):
    if comparison is None:
        return None
    return comparison.model_copy(update={"issues": safe_issues(comparison.issues)})


def safe_draft_state(state):
    return state.model_copy(update={
        "issues": safe_issues(state.issues),
        "resolved_issues": safe_issues(state.resolved_issues),
        "comparison": _safe_comparison(state.comparison),
        "review_result": _safe_review_result(state.review_result),
        "permits": _safe_permits(state.permits),
    })


def safe_validation_state(state):
    return state.model_copy(update={
        "checklist": state.checklist.model_copy(
            update={"issues": safe_issues(state.checklist.issues)}),
        "review_result": _safe_review_result(state.review_result),
        "permits": _safe_permits(state.permits),
    })


def safe_recovery_state(state):
    return state.model_copy(update={
        "backup": safe_draft_state(state.backup) if state.backup is not None else None,
        "rebuild_preview": (
            safe_draft_state(state.rebuild_preview) if state.rebuild_preview is not None else None
        ),
        "issues": safe_issues(state.issues),
    })


def safe_export_preview(state):
    return state.model_copy(update={
        "checklist": state.checklist.model_copy(
            update={"issues": safe_issues(state.checklist.issues)}),
        "permits": _safe_permits(state.permits),
    })


def safe_release_state(state):
    if not isinstance(state.release_view, ReleaseV2):
        return state
    safe_permits = _safe_permits(list(state.release_view.freeze.permits))
    freeze = state.release_view.freeze.model_copy(update={"permits": safe_permits})
    return state.model_copy(update={
        "release_view": state.release_view.model_copy(update={"freeze": freeze}),
        "permits": safe_permits,
    })


class ApiError(Exception):
    def __init__(self, status: int, issues: Iterable[Issue | IssueV2], conflict: Conflict | None = None):
        self.status = status
        self.issues = list(issues)
        self.conflict = conflict

    def response(self) -> JSONResponse:
        conflict = self.conflict
        if conflict is not None and conflict.comparison is not None:
            conflict = conflict.model_copy(update={"comparison": _safe_comparison(conflict.comparison)})
        payload = ErrorState(issues=safe_issues(self.issues), conflict=conflict)
        content = payload.model_dump(mode="json", exclude={"conflict"})
        if payload.conflict is not None:
            content["conflict"] = payload.conflict.model_dump(
                mode="json",
                include={
                    name
                    for name in payload.conflict.model_fields_set
                    if getattr(payload.conflict, name) is not None
                },
            )
        return JSONResponse(
            content,
            status_code=self.status,
            headers={"Cache-Control": "no-store"},
        )


def problem(
    status: int,
    code: str,
    path: str,
    message: str,
    suggestion: str,
    *,
    object_type: str = "model",
    conflict: Conflict | None = None,
) -> ApiError:
    return ApiError(status, [issue(code, object_type, None, path, message, suggestion)], conflict)


def topology_error(
    exc: TopologyError,
    *,
    missing: int | None = None,
    model_id: str | None = None,
) -> ApiError:
    codes = {entry.code for entry in exc.issues}
    conflict = None
    if "IO_FAILED" in codes or exc.details.get("device_unavailable"):
        status = 503
    elif "NOT_FOUND" in codes:
        status = 404
    elif codes & {"VERSION_UNSUPPORTED", "PATH_INVALID", "FORMAT_INVALID", "RELEASE_INCONSISTENT"}:
        status = 422
    elif codes & {
        "REVISION_CONFLICT",
        "CONFIG_CHANGED",
        "BASELINE_MISSING",
        "RELEASE_EXISTS",
        "TARGET_EXISTS",
        "MODEL_READ_ONLY",
    }:
        status = 409
        if missing and codes == {"BASELINE_MISSING"} and all(not entry.path for entry in exc.issues):
            status = missing
        if status == 409:
            allowed = (
                "expected_revision",
                "current_revision",
                "expected_device_sha256",
                "current_device_sha256",
            )
            fields = {key: exc.details[key] for key in allowed if key in exc.details}
            conflict = Conflict(model_id=model_id, **fields)
    else:
        status = 422
    return ApiError(status, exc.issues, conflict)


def catalog_source_unavailable() -> ApiError:
    return problem(503, "CATALOG_SOURCE_UNAVAILABLE", "/input/pg",
                   "Vehicle catalog source is unavailable", "Check the local PG configuration and retry")
