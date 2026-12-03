"""Build consistent production-day views from normalized shift frames."""
from datetime import timedelta

from .accuracy import pick_anchor
from .records import PLAN_ANCHOR, ShiftKey


def _reading(frame):
    shift = frame.shift
    stale = frame.guard == "STALE"
    return {
        "at": frame.at, "source_at": frame.source_at, "guard": frame.guard,
        "kind": shift.key.kind, "shift_type": shift.shift_type, "actual": shift.actual,
        "target": shift.target, "prediction": shift.prediction,
        "plan_anchor": shift.prediction if shift.source in PLAN_ANCHOR else None,
        "shadow": shift.shadow, "source": shift.source, "gated": shift.gated,
        "gap": shift.prediction - shift.target
        if not stale and shift.prediction is not None and shift.target is not None else None,
        "grade": None if stale else shift.grade, "alerts": frame.alerts,
    }


def _available(settlements, key, as_of):
    row = settlements.get(key)
    return row.actual if row and (row.actual_published_at or row.published_at) <= as_of else None


def _total(frame, settlements, additive):
    point = {"at": frame.at, "source_at": frame.source_at, "guard": frame.guard,
             "kind": "total", "actual": None, "target": None,
             "plan_anchor": None, "shadow": None, "prediction": None, "basis": None}
    same_date = frame.production_date == frame.at.date()
    if same_date:
        point["target"] = frame.total_target
    if frame.shift is None:
        return point
    shift = frame.shift
    if shift.key.kind == "day":
        point["actual"] = shift.actual
        return point
    if same_date:
        point["actual"] = frame.total_actual
        if shift.source in PLAN_ANCHOR and frame.total_prediction == frame.total_target:
            point["basis"] = frame.total_prediction
        else:
            point["prediction"] = frame.total_prediction

    day_actual = _available(settlements, ShiftKey(frame.production_date, "day"), frame.at)
    if additive and day_actual is not None:
        if point["actual"] is None and shift.actual is not None:
            point["actual"] = day_actual + shift.actual
        point["plan_anchor"] = day_actual + shift.prediction if shift.source in PLAN_ANCHOR and shift.prediction is not None else None
        point["shadow"] = day_actual + shift.shadow if shift.shadow is not None else None
        point["derived"] = point["plan_anchor"] is not None or point["shadow"] is not None
    return point


def overview(view, settlements, day, as_of, live, stale_seconds, additive):
    visible = [frame for frame in view.frames if frame.at <= as_of]
    latest = visible[-1] if visible else None
    day = day or (latest.production_date if latest else as_of.date())
    sources = [frame for frame in visible if frame.production_date == day]
    active = sources[-1] if sources else None
    last_valid = next((frame for frame in reversed(sources) if frame.shift and frame.guard != "STALE"
                       and (not active or not active.shift or frame.shift.key == active.shift.key)), None)
    rows = []
    historical = not live or (latest is not None and day != latest.production_date)
    for kind in ("day", "mid"):
        key = ShiftKey(day, kind)
        frames = [frame for frame in sources if frame.shift and frame.shift.key == key]
        last = frames[-1] if frames else None
        shift_type = last.shift.shift_type if last else "11h"
        actual = _available(settlements, key, as_of) if as_of >= key.end(shift_type) else None
        row = _reading(last) if last else {"kind": kind}
        row["final_actual"] = actual
        ended = last and as_of >= key.end(last.shift.shift_type)
        row["status"] = ("final" if actual is not None else "pending_settlement" if ended else
                         "observed" if last else "not_started" if kind == "mid" and active and
                         active.shift and active.shift.key.kind == "day" else "unavailable")
        rows.append(row)
    total = _total(active, settlements, additive) if active else {"kind": "total"}
    if active and not active.shift:
        last_shift_frame = next((frame for frame in reversed(sources) if frame.shift), None)
        if last_shift_frame:
            prior_total = _total(last_shift_frame, settlements, additive)
            total["actual"] = prior_total["actual"]
            total["at"] = prior_total["at"]
            total["source_at"] = prior_total["source_at"]
    if active and total.get("target") is None:
        total["target"] = next((frame.total_target for frame in reversed(sources) if
                                frame.at.date() == day and frame.total_target is not None), None)
    finals = [row["final_actual"] for row in rows]
    total["final_actual"] = sum(finals) if additive and all(value is not None for value in finals) else None
    total["status"] = "final" if total["final_actual"] is not None else (
        "observed" if total.get("actual") is not None else "unavailable")
    rows.append(total)
    return {
        "production_date": day, "as_of": as_of, "historical": historical, "rows": rows,
        "frame_at": active.at if active else None, "source_at": active.source_at if active else None,
        "guard": active.guard if active else None, "lag_minutes": active.lag_minutes if active else None,
        "last_valid_at": last_valid.at if last_valid else None,
        "active_kind": active.shift.key.kind if active and active.shift else None,
        "next_shift": active.next_shift if active else None,
        "stopped": bool(live and not historical and latest and as_of - latest.at > timedelta(seconds=stale_seconds)),
    }


def trend(view, settlements, day, kind, as_of, additive):
    frames = [frame for frame in view.frames if frame.production_date == day and frame.at <= as_of]
    points = []
    anchors = []
    events = []
    previous = None
    for frame in frames:
        if frame.shift is None or (kind != "total" and frame.shift.key.kind != kind):
            continue
        point = _total(frame, settlements, additive) if kind == "total" else _reading(frame)
        point["increment"] = None
        if previous and previous["actual"] is not None and point["actual"] is not None \
                and previous["guard"] != "STALE" and point["guard"] != "STALE" \
                and frame.at - previous["at"] <= timedelta(minutes=6) \
                and point["actual"] >= previous["actual"]:
            point["increment"] = point["actual"] - previous["actual"]
        if frame.guard != (previous["guard"] if previous else "NORMAL"):
            events.append({"at": frame.at, "text": frame.guard})
        for alert in frame.alerts:
            events.append({"at": frame.at, "alert": alert})
        points.append(point)
        previous = point
    for shift_kind in ("day", "mid") if kind == "total" else (kind,):
        key = ShiftKey(day, shift_kind)
        group = [frame for frame in frames if frame.shift and frame.shift.key == key]
        if not group:
            continue
        official = settlements.get(key)
        if official and official.published_at > as_of:
            official = None
        for hour in (5, 8):
            expected, match, status = pick_anchor(key, group, hour, as_of, official)
            anchors.append({"kind": shift_kind, "hour": hour, "expected_at": expected,
                            "frame_at": match.at if match else None, "status": status})
    return {"points": points, "anchors": anchors, "events": events}
