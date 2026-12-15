"""Extract PLC group display names from the business xlsx into the editor artifact.

The artifact (``PSIS/data/plc_names.json``) is display metadata only: PLC codes
remain the authoritative keys in drafts, mappings, exports and comparisons, and
the editor falls back to the raw code for any code absent from the map.

Blocking validations run BEFORE anything is written: a failed refresh keeps the
previous artifact untouched and exits 1; a successful run replaces it atomically
(temp file + ``os.replace``). A running editor reads the artifact per request,
so a half-written or rejected refresh must never become visible.

Cross-check policy: unless ``--cross-check ''`` skips it explicitly, the cross
sheet must exist, carry the code and Chinese-name columns, and share at least
one code with the mapping table; otherwise the run is blocking and the
provenance never claims a check that did not happen.

Run inside the paint-dss conda environment (openpyxl lives there, not in the
editor runtime)::

    conda run --no-capture-output -n paint-dss python scripts/extract_plc_names.py ^
        --xlsx "C:\\Users\\julius\\Desktop\\作息\\PLC清单.xlsx"

Exit status: 0 = clean artifact written; 1 = blocking failure (duplicate code,
cross-sheet mismatch, cross-check not runnable, or bad source shape); the
previous artifact, if any, remains in place.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

import openpyxl

PSIS = Path(__file__).resolve().parents[1]
CODE = re.compile(r"^L3F[A-Za-z0-9]+$")


def _rows(wb, name):
    ws = wb[name]
    return [tuple("" if cell is None else str(cell).strip() for cell in row)
            for row in ws.iter_rows(values_only=True)]


def _header_index(header, *wanted):
    found = {}
    for want in wanted:
        for index, cell in enumerate(header):
            if cell.replace(" ", "") == want.replace(" ", ""):
                found[want] = index
                break
    return found


def extract(xlsx: Path, sheet: str, cross_sheet: str | None):
    """Return (names, cross_check_sheet, blocking, warnings); names is None when
    the source shape alone is unusable (missing sheet / missing columns)."""
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    blocking, warnings = [], []
    if sheet not in wb.sheetnames:
        return None, None, [f"sheet {sheet!r} not in workbook: {wb.sheetnames}"], warnings
    rows = _rows(wb, sheet)
    if not rows:
        return None, None, [f"sheet {sheet!r} is empty"], warnings
    columns = _header_index(rows[0], "PLC", "name")
    if len(columns) != 2:
        return None, None, [f"sheet {sheet!r} header must contain PLC and name columns: {rows[0]}"], warnings
    code_col, name_col = columns["PLC"], columns["name"]
    names = {}
    for row in rows[1:]:
        code = row[code_col] if len(row) > code_col else ""
        if not CODE.match(code):
            continue  # header repeats and stray rows; surplus columns are ignored
        name = row[name_col] if len(row) > name_col else ""
        if not name:
            warnings.append(f"{code}: blank name skipped")
        elif code in names:
            blocking.append(f"{code}: duplicate code carries a second name")
        else:
            names[code] = name
    checked = None
    if cross_sheet:
        if cross_sheet not in wb.sheetnames:
            blocking.append(f"cross-check sheet {cross_sheet!r} missing "
                            f"(pass --cross-check '' to skip it explicitly)")
        else:
            cross_rows = _rows(wb, cross_sheet)
            cross_columns = _header_index(cross_rows[0], "WBS Element Customer",
                                          "PLC group description Chinese") if cross_rows else {}
            code_index = cross_columns.get("WBS Element Customer")
            name_index = cross_columns.get("PLC group description Chinese")
            if code_index is None or name_index is None:
                blocking.append(f"cross-check sheet {cross_sheet!r} lacks the code or "
                                f"Chinese-name column: {cross_rows[0] if cross_rows else []}")
            else:
                mismatches, compared = [], 0
                for row in cross_rows[1:]:
                    code = row[code_index] if len(row) > code_index else ""
                    if code not in names:
                        continue
                    compared += 1
                    other = row[name_index] if len(row) > name_index else ""
                    if other != names[code]:
                        mismatches.append(f"{code}: mapping={names[code]!r} cross={other!r}")
                if compared == 0:
                    blocking.append(f"cross-check sheet {cross_sheet!r} shares no code "
                                    f"with the mapping table")
                else:
                    checked = cross_sheet
                    blocking.extend(mismatches)
    return names, checked, blocking, warnings


def coverage(names, config_path):
    """Informational gap report against the device configuration sections."""
    if not config_path or not Path(config_path).is_file():
        return [], []
    data = json.loads(Path(config_path).read_text(encoding="utf-8"))
    plcs = set(data.get("config", {}))
    return sorted(plcs - set(names)), sorted(set(names) - plcs)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--xlsx", required=True, type=Path)
    parser.add_argument("--sheet", default="对照表")
    parser.add_argument("--cross-check", default="durr",
                        help="second-name sheet for cross validation; empty string skips it")
    parser.add_argument("--device-config", default=PSIS / "data" / "deviceConfig.json", type=Path)
    parser.add_argument("--out", default=PSIS / "data" / "plc_names.json", type=Path)
    args = parser.parse_args()
    cross = args.cross_check or None
    names, checked, blocking, warnings = extract(args.xlsx, args.sheet, cross)
    if names is None:
        print("BLOCKED (source shape):", *blocking, sep="\n  ")
        print("previous artifact untouched")
        sys.exit(1)
    missing, extra = coverage(names, args.device_config)
    print(f"names={len(names)}; cross-check={'ran on ' + checked if checked else 'skipped'}")
    print(f"coverage: deviceConfig PLCs without a name: {', '.join(missing) or 'none'}; "
          f"names unused by deviceConfig: {', '.join(extra) or 'none'}")
    for warning in warnings:
        print(f"WARN {warning}")
    if blocking:
        print("BLOCKED:", *blocking, sep="\n  ")
        print("previous artifact untouched")
        sys.exit(1)
    payload = {"source": {"file": str(args.xlsx), "sheet": args.sheet,
                          "cross_check_sheet": checked, "extracted_at": date.today().isoformat(),
                          "row_count": len(names)},
               "names": {code: names[code] for code in sorted(names)}}
    temp = args.out.with_name(args.out.name + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8", newline="\n")
    os.replace(temp, args.out)
    print(f"wrote {args.out} atomically: {len(names)} names")


if __name__ == "__main__":
    main()