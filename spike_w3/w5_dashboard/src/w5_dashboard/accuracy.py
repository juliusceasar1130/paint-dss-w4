"""Match anchor frames and score each observation against settled output."""
from collections import Counter
from statistics import median

from .records import ANCHOR_TOL, PLAN_ANCHOR

DISPLAY_TOLERANCE = 0.10


def pick_anchor(key, frames, hour, as_of, official=None):
    shift_type = frames[0].shift.shift_type if frames else None
    expected = key.anchor(shift_type, hour) if key.kind == "mid" or shift_type else None
    candidates = [frame for frame in frames if frame.at <= as_of]
    if hour == 5 and official is not None:
        if official.reason == "anchor_missing":
            return expected, None, "anchor_missing"
        match = next((frame for frame in candidates if frame.at == official.anchor_at), None)
        return expected, match, official.reason
    if expected is None:
        return None, None, "shift_unknown"
    if as_of < expected:
        return expected, None, "not_due"
    window = [frame for frame in candidates if abs(frame.at - expected) <= ANCHOR_TOL
              and (hour == 5 or frame.at >= expected)]
    match = min(window, key=lambda frame: (abs(frame.at - expected), frame.at), default=None)
    if match is None:
        status = "waiting" if as_of <= expected + ANCHOR_TOL else "anchor_missing"
    elif match.guard == "STALE":
        status = "stale"
    else:
        status = "observed"
    return expected, match, status


def _score(key, frames, hour, as_of, official, legacy_verified):
    expected, frame, status = pick_anchor(key, frames, hour, as_of, official)
    reading = frame.shift if frame else None
    actual = official.actual if official else None
    prediction = official.prediction if hour == 5 and official else reading.prediction if reading else None
    shadow = reading.shadow if reading else None
    source = reading.source if reading else None
    error = passed = None
    tolerance = official.tolerance if hour == 5 and official else DISPLAY_TOLERANCE
    if hour == 5 and official:
        if status == "gated":
            status = "scored"
            error, passed = official.error, official.passed
    elif status == "observed":
        if hour == 5 or actual is None:
            status = "pending_settlement"
        elif actual <= 0:
            status = "actual_zero"
        elif prediction is None:
            status = "prediction_missing"
        else:
            status = "scored"
            error = round((prediction - actual) / actual, 4)
            passed = abs(error) <= tolerance

    pair_reason = None
    shadow_error = None
    if status != "scored":
        pair_reason = status
    elif reading is None or frame.guard == "STALE" or shadow is None or reading.prediction != prediction:
        pair_reason = "shadow_unavailable"
    elif source not in PLAN_ANCHOR:
        pair_reason = "plan_anchor_unavailable"
    elif not legacy_verified:
        pair_reason = "shadow_config_unverified"
    else:
        shadow_error = round((shadow - actual) / actual, 4)
    return {
        "expected_at": expected, "frame_at": official.anchor_at if hour == 5 and official else frame.at if frame else None,
        "status": status, "prediction": prediction, "shadow": shadow, "source": source,
        "error": error, "error_units": prediction - actual if error is not None else None, "hit": passed,
        "tolerance": tolerance, "shadow_error": shadow_error, "pair_exclusion": pair_reason,
    }


def _summarize(entries):
    entries = list(entries)
    scored = [entry for entry in entries if entry["status"] == "scored"]
    paired = [entry for entry in scored if entry["pair_exclusion"] is None]
    return {
        "scored": len(scored), "hits": sum(entry["hit"] for entry in scored),
        "excluded": dict(Counter(entry["status"] for entry in entries if entry["status"] != "scored")),
        "paired": len(paired),
        "pair_excluded": dict(Counter(entry["pair_exclusion"] for entry in entries if entry["pair_exclusion"])),
        "plan_hits": sum(entry["hit"] for entry in paired),
        "legacy_hits": sum(abs(entry["shadow_error"]) <= entry["tolerance"] for entry in paired),
        "plan_median": median(abs(entry["error"]) for entry in paired) if paired else None,
        "legacy_median": median(abs(entry["shadow_error"]) for entry in paired) if paired else None,
    }


def accuracy_report(frames, settlements, start, end, kind, as_of, legacy_verified):
    grouped = {}
    for frame in frames:
        if frame.shift:
            grouped.setdefault(frame.shift.key, []).append(frame)
    rows = []
    for key in sorted(grouped.keys() | settlements.keys(), key=lambda key: (key.day, key.kind)):
        if not start <= key.day <= end or (kind and key.kind != kind):
            continue
        readings = grouped.get(key, ())
        official = settlements.get(key)
        shift_type = readings[0].shift.shift_type if readings else "11h"
        if as_of < key.end(shift_type):
            continue
        rows.append({
            "production_date": key.day, "kind": key.kind, "actual": official.actual if official else None,
            "anchors": {str(hour): _score(key, readings, hour, as_of, official, legacy_verified) for hour in (5, 8)},
        })
    return {"rows": rows, "summary": {
        str(hour): _summarize(row["anchors"][str(hour)] for row in rows) for hour in (5, 8)
    }}
