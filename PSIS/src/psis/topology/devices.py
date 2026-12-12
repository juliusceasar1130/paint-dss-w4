"""Read and index the complete editor device configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from psis.cache_query.config import PointKeyError, parse_point

from .model import DeviceKey, DeviceRow, Issue, TopologyError, issue, pointer, sorted_issues, strict_json


@dataclass(frozen=True)
class DeviceSnapshot:
    sha256: str
    rows: tuple[DeviceRow, ...]
    issues: tuple[Issue, ...] = ()
    by_label: Mapping[str, tuple[DeviceKey, ...]] = field(init=False, repr=False, compare=False)
    by_key: Mapping[DeviceKey, tuple[str, ...]] = field(init=False, repr=False, compare=False)
    index_paths: Mapping[tuple[str, DeviceKey], str] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        by_label = {}
        by_key = {}
        paths = {}
        for index, row in enumerate(self.rows):
            key = row.key
            by_label.setdefault(row.process_area, []).append(key)
            by_key.setdefault(key, []).append(row.process_area)
            paths[row.process_area, key] = pointer("device_index", index)
        object.__setattr__(self, "by_label", MappingProxyType({
            label: tuple(keys) for label, keys in by_label.items()
        }))
        object.__setattr__(self, "by_key", MappingProxyType({
            key: tuple(sorted(labels)) for key, labels in by_key.items()
        }))
        object.__setattr__(self, "index_paths", MappingProxyType(paths))

    def keys_for(self, label: str) -> tuple[DeviceKey, ...] | None:
        return self.by_label.get(label)

    def labels_for(self, key: DeviceKey) -> tuple[str, ...]:
        return self.by_key.get(key, ())

    @property
    def key_count(self) -> int:
        return len(self.by_key)


def load_device_index(source: str | Path | bytes) -> DeviceSnapshot:
    """Read once. Reject incomplete indexes with all independently located bad rows."""
    issues = []

    def problem(code, path, message):
        issues.append(issue(code, "device", None, path, message,
                            "Correct the source configuration and reload it"))

    try:
        data = source if isinstance(source, bytes) else Path(source).read_bytes()
        raw = strict_json(data)
    except (OSError, ValueError, RecursionError) as exc:
        problem("IO_FAILED" if isinstance(exc, OSError) else "FORMAT_INVALID", "", str(exc))
        raise TopologyError(issues) from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("config"), dict):
        problem("FORMAT_INVALID", "/config", "Expected a configuration object")
        raise TopologyError(issues)

    rows = []
    first_paths = {}
    for section, entries in raw["config"].items():
        if not isinstance(entries, list):
            problem("FORMAT_INVALID", pointer("config", section), "Expected an array")
            continue
        for index, entry in enumerate(entries):
            path = pointer("config", section, index)
            if not isinstance(entry, dict):
                problem("FORMAT_INVALID", path, "Expected a device row object")
                continue
            label = entry.get("process_area")
            valid_label = isinstance(label, str) and bool(label.strip())
            if not valid_label:
                problem("FORMAT_INVALID", f"{path}/process_area", "Expected a nonblank source label")
            try:
                point = parse_point(section, entry, path)
            except PointKeyError as exc:
                problem("KEY_SHAPE", f"{path}/{exc.field}", str(exc))
                continue
            if not valid_label:
                continue
            row = DeviceRow(process_area=label, plc=point.plc, tag=point.tag,
                            rb_index=str(point.rb_index))
            identity = label, row.key
            if identity in first_paths:
                issues.append(issue("DUPLICATE_SOURCE_ROW", "device", None, path,
                                    "Duplicate key under the same source label",
                                    "The first row is used for display", severity="warning",
                                    keys=[row.key], source_paths=[first_paths[identity], path]))
                continue
            first_paths[identity] = path
            rows.append(row)
    if any(item.severity == "error" for item in issues):
        raise TopologyError(issues)
    return DeviceSnapshot(sha256(data).hexdigest(), tuple(rows), tuple(sorted_issues(issues)))
