"""Read the local plan and optionally check the target PostgreSQL session."""
import argparse
from contextlib import closing
from datetime import date, timedelta
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from spike_w3.common import connect, load_config
from spike_w3.plan_loader import load_plan


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args()
    if args.start > args.end:
        parser.error("--start must be on or before --end")
    os.chdir(ROOT)
    config = load_config()
    plan = load_plan(config.plan_folder)
    missing = []
    for offset in range((args.end - args.start).days + 1):
        day = args.start + timedelta(days=offset)
        row = plan.rows.get(day)
        if row is None or ((row.day_h or row.mid_h) and row.total is None):
            missing.append(day)
        elif row is not None:
            print(f"Plan {day}: day={row.day_h} middle={row.mid_h} total={row.total}")
    if missing or plan.bad_rows:
        print(f"Plan check failed: missing={[str(day) for day in missing]}, bad_rows={plan.bad_rows}")
        return 2
    if args.plan_only:
        return 0

    required = ("DSS_DB_HOST", "DSS_DB_PORT", "DSS_DB_NAME", "DSS_DB_USER", "DSS_DB_PASSWORD")
    missing_settings = [key for key in required if not os.environ.get(key)]
    if missing_settings:
        print(f"Missing explicit database settings: {', '.join(missing_settings)}")
        return 2
    with closing(connect()) as conn, conn.cursor() as cur:
        cur.execute("SET default_transaction_read_only = on")
        cur.execute("SHOW TimeZone")
        print(f"PostgreSQL session timezone: {cur.fetchone()[0]}")
        cur.execute('SELECT min("DATE_EVT"), max("DATE_EVT") FROM ods.carbody_history')
        earliest, latest = cur.fetchone()
        print(f"ODS coverage: {earliest} to {latest}")
        cur.execute("""
            SELECT to_regclass('dss.dim_learner_meta'), to_regclass('dss.v2_learner_meta')
        """)
        print(f"Existing learner metadata tables: {cur.fetchone()}")
    return 0 if latest is not None else 2


if __name__ == "__main__":
    raise SystemExit(main())
