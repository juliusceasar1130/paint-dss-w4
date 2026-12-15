"""Read the optional PLC display-name artifact (code -> group name).

Names are display metadata only: PLC codes remain the authoritative keys in
drafts, mappings, exports and comparisons. The artifact carries provenance
(source workbook, sheet, cross-check sheet, extraction date, row count) so a
stale or hand-edited copy is visible instead of silently trusted.
"""
from __future__ import annotations

from pathlib import Path

from psis.topology.model import TopologyError, issue, strict_json

from . import contracts as api


def _problem(code: str, path: str, message: str):
    return issue(code, "device", None, path, message,
                 "Correct the PLC name artifact or restart without --plc-names")


def read_plc_names(source: str | Path) -> api.PlcNames:
    path = Path(source)
    try:
        raw = strict_json(path.read_bytes())
    except (OSError, ValueError, RecursionError) as exc:
        code = "IO_FAILED" if isinstance(exc, OSError) else "FORMAT_INVALID"
        raise TopologyError([_problem(code, "", str(exc))]) from exc
    names = raw.get("names") if isinstance(raw, dict) else None
    provenance = raw.get("source") if isinstance(raw, dict) else None
    if not isinstance(names, dict) or any(
            not isinstance(code, str) or not isinstance(name, str) for code, name in names.items()):
        raise TopologyError([_problem("FORMAT_INVALID", "/names",
                                      "Expected an object of PLC code to name strings")])
    if not isinstance(provenance, dict) or not all(isinstance(provenance.get(key), str) for key in
                                                   ("file", "sheet", "extracted_at")) \
            or not isinstance(provenance.get("row_count"), int):
        raise TopologyError([_problem("FORMAT_INVALID", "/source",
                                      "Expected provenance file/sheet/extracted_at/row_count")])
    cross = provenance.get("cross_check_sheet")
    if cross is not None and not isinstance(cross, str):
        raise TopologyError([_problem("FORMAT_INVALID", "/source/cross_check_sheet",
                                      "Expected a sheet name or null")])
    if provenance.get("row_count") != len(names):
        raise TopologyError([_problem("FORMAT_INVALID", "/source/row_count",
                                      "row_count must equal the number of entries in names")])
    try:
        return api.PlcNames(
            source=api.PlcNamesSource(file=provenance["file"], sheet=provenance["sheet"],
                                      cross_check_sheet=cross,
                                      extracted_at=provenance["extracted_at"],
                                      row_count=provenance["row_count"]),
            names=names)
    except ValueError as exc:
        raise TopologyError([_problem("FORMAT_INVALID", "", str(exc))]) from exc