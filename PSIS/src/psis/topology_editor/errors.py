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


_ABSOLUTE = re.compile(r"^(?:[/\\]|[A-Za-z]:[/\\]|file://)", re.IGNORECASE)


def _safe_pointer(path: str) -> str:
    if path.startswith("/") and not path.startswith("//"):
        return "/".join(
            "[redacted]" if _ABSOLUTE.match(part.replace("~1", "/").replace("~0", "~")) else part
            for part in path.split("/")
        )
    return "" if _ABSOLUTE.match(path) else path


def safe_issues(entries: Iterable[Issue | IssueV2]) -> list[Issue | IssueV2]:
    items = [
        entry.model_copy(update={
            "message": _PUBLIC_MESSAGES.get(entry.code, entry.message),
            "path": _safe_pointer(entry.path),
            "source_paths": [_safe_pointer(path) for path in entry.source_paths],
        })
        for entry in entries
    ]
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


class ApiError(Exception):
    def __init__(self, status: int, issues: Iterable[Issue | IssueV2], conflict: Conflict | None = None):
        self.status = status
        self.issues = list(issues)
        self.conflict = conflict

    def response(self) -> JSONResponse:
        payload = ErrorState(issues=safe_issues(self.issues), conflict=self.conflict)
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
