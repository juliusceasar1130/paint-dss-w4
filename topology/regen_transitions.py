# -*- coding: utf-8 -*-
"""数据驱动拓扑流量统计生成器（只读 PG -> 覆盖 topology/major_transitions.csv）。

全厂网络拓扑（shop_topology.json / full_shop_topology.png 等）的唯一数据事实基石。
方法学（与 paint_shop_graph_data_driven.py 一致）：
- 数据源 ods.carbody_history（只读），会话时区 Asia/Shanghai（common.connect 已 SET）。
- 所有车身过站事件（BODY_ID 非 NULL 且非雪橇哨兵 '--------------'），窗口上界**动态取 DB 最新
  事件时间戳**（不再硬编码，随 DB 续更自动不失效）。
- LAG 窗口按 (BODY_ID, DATE_EVT, ID) 计算连续站转移。
- 聚合 transition_count / car_count / median_duration_min / p90_duration_min。
- 过滤：car_count >= 50（稳定转移边）、prev_station <> station、prev_station IS NOT NULL。

产物：topology/major_transitions.csv（覆盖）。
红线：不写 ods/dim/fct/mart/meta，不碰冻结基线。
"""
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'spike_w1'))
from common import connect  # noqa: E402

MIN_CARS = 50                            # 稳定转移边门槛（沿用旧版）
OUT = os.path.join(os.path.dirname(__file__), 'major_transitions.csv')

SQL_TEMPLATE = f"""
WITH filtered AS (
    SELECT "BODY_ID" AS body, "DATE_EVT" AS t, "ID" AS id, "RW_STATION_ID" AS station
    FROM ods.carbody_history
    WHERE "BODY_ID" IS NOT NULL
      AND "BODY_ID" <> '--------------'
      AND "DATE_EVT" <= %s
),
ordered AS (
    SELECT body, t, id, station,
           LAG(station) OVER (PARTITION BY body ORDER BY t, id) AS prev_station,
           LAG(t)     OVER (PARTITION BY body ORDER BY t, id) AS prev_t
    FROM filtered
)
SELECT prev_station                              AS from_station,
       station                                   AS to_station,
       COUNT(*)                                  AS transition_count,
       COUNT(DISTINCT body)                      AS car_count,
       ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (t - prev_t)) / 60.0))::numeric, 2) AS median_duration_min,
       ROUND((PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (t - prev_t)) / 60.0))::numeric, 2)  AS p90_duration_min
FROM ordered
WHERE prev_station IS NOT NULL
  AND prev_station <> station
GROUP BY prev_station, station
HAVING COUNT(DISTINCT body) >= {MIN_CARS}
ORDER BY car_count DESC, from_station, to_station
"""


def main():
    conn = connect()
    try:
        with conn.cursor() as cur:
            # 动态窗口上界：取 DB 最新事件时间戳（会话时区 Asia/Shanghai）
            cur.execute('SELECT MAX("DATE_EVT") FROM ods.carbody_history')
            window_end = cur.fetchone()[0]
            print(f'window_end (DB 最新事件) = {window_end}')
            cur.execute(SQL_TEMPLATE, (window_end,))
            rows = cur.fetchall()
    finally:
        conn.close()

    df = pd.DataFrame(rows, columns=[
        'from_station', 'to_station', 'transition_count',
        'car_count', 'median_duration_min', 'p90_duration_min'])
    df.to_csv(OUT, index=False)
    print(f'written {OUT}: {len(df)} edges '
          f'({df["transition_count"].sum():,} transitions, '
          f'{df["car_count"].max():,} max car_count, window_end={window_end})')


if __name__ == '__main__':
    main()
