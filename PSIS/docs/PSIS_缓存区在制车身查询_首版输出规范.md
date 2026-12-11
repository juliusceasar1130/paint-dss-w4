# PSIS 缓存区在制车身查询 · 首版输出规范

2026-12-10 · V0.1 · 首个区域为面漆 2 线后缓存

## 目标

给定一个缓存区标签，按需从 PG 读取该区滚床上的车身，输出区域车数和逐车位置。查询结果可作为排产开始时的库存输入。有效容量、可接车位和报交放行在排产参数阶段定义，定时采集和现场实盘对账在后续阶段开展。

## 输入和读取方式

| 输入 | 首版约定 |
|:--|:--|
| 缓存区标签 | 每次传入一个完整的 `process_area` 值。首例为 `L2面漆储存线` |
| 滚床归属 | 读取 `PSIS/data/deviceConfig.json`，以现场填写的 `process_area` 选出该区的滚床，按 `(plc, tag)` 计数和定位。保留原标签中的空格 |
| 当前车身 | 只读查询 `analytics_db.ods.rb_position_data`，按配置中的 `(plc, tag)` 匹配，取 `rb_index`、`vehicle_id`、`body_type`、`color_code`、`vehicle_updated_at` |

每次运行用同一份配置和同一次 PG 读数生成两张表。区域归属来自设备配置，PG 提供各点的车身数据。记录本次读库时刻 `read_at`，每辆车同时保留 PG 中该点的源更新时间。

## 输出

每次成功查询输出 `area_summary.csv` 和 `vehicle_details.csv`，均为带表头的 UTF-8 CSV。时间用北京时间 ISO 8601，包含 `+08:00`。无法取得的单项属性留空。对同一区域按 `plc`、`tag` 顺序输出车身明细。

默认在 `PSIS/outputs/` 下为每次查询创建独立的快照目录。命令使用 `--out DIR` 时，`DIR` 是本次的新快照目录，路径已存在时返回失败。两张表在同一父目录下写好后一次发布到目标位置。并发查询使用同一目标时，先发布的一次得到完整快照，后续发布失败并保留该快照。

### 区域汇总 `area_summary.csv`

每次查询生成一行。

| 字段 | 含义 |
|:--|:--|
| `process_area` | 查询的完整标签 |
| `read_at` | 本次 PG 读数时间 |
| `configured_positions` | 所选区域配置中的唯一滚床点数 |
| `read_positions` | PG 中恰好匹配一条记录的滚床点数 |
| `missing_positions` | PG 中未匹配到记录的滚床点数 |
| `ambiguous_positions` | 同一个滚床键匹配到多条 PG 记录的点数 |
| `positions_without_body_id` | 已读到但没有有效车身号的滚床点数 |
| `vehicle_count` | 本区从已读滚床识别到的不同车身号数量 |
| `duplicate_vehicle_ids` | 同时出现在多个已读滚床上的车身号数量 |

两条计数关系用于检查输出。`configured_positions = read_positions + missing_positions + ambiguous_positions`。`read_positions = positions_without_body_id + 车身明细行数`。无车身号点数供查看采集结果，剩余可接车位按后续容量与占位规则计算。

### 车身明细 `vehicle_details.csv`

每个有有效车身号的已读滚床生成一行。

| 字段 | 含义 |
|:--|:--|
| `process_area` | 查询的完整标签 |
| `read_at` | 本次 PG 读数时间，与汇总相同 |
| `plc`、`tag` | 滚床匹配键 |
| `rb_index` | 现场滚床号。PG 字段为空时取配置的 `RBindex` |
| `vehicle_id`、`body_type`、`color_code` | 车身号、车型代码、颜色代码 |
| `vehicle_updated_at` | PG 提供的该滚床车身记录更新时间 |
| `duplicate_vehicle` | 同一车身号出现在本区多个已读滚床时为 `true`，其余为 `false` |

车身号先去除首尾空白。`NULL`、空字符串和 `--------------` 算作无有效车身号。一个车身号若出现在多个滚床，保留其全部位置并标记重复，汇总只计一台。同一滚床键在 PG 有多条记录时计入 `ambiguous_positions`，等待核清位置后再纳入车身统计。

配置结构无效、找不到输入标签、PG 查询失败或输出发布失败时，明确报告原因并返回失败状态。选中区域的记录须有非空字符串 `tag`。记录省略 `plc` 或填写空字符串时沿用其分组名，并按 `(plc, tag)` 保留第一条。标签有效且 PG 成功返回时，零车身结果仍输出汇总行和带表头的空明细表。缺点和多匹配点通过汇总记录。

## 输出示例

以下为演示数据，示例中 99 个点全部读到，其中 2 个点有车身。

```csv
process_area,read_at,configured_positions,read_positions,missing_positions,ambiguous_positions,positions_without_body_id,vehicle_count,duplicate_vehicle_ids
L2面漆储存线,2026-12-10T11:00:00+08:00,99,99,0,0,97,2,0
```

```csv
process_area,read_at,plc,tag,rb_index,vehicle_id,body_type,color_code,vehicle_updated_at,duplicate_vehicle
L2面漆储存线,2026-12-10T11:00:00+08:00,L3F13,DEMO_TAG_01,DEMO01RB,DEMO0000000001,DE001,C001,2026-12-10T10:58:42+08:00,false
L2面漆储存线,2026-12-10T11:00:00+08:00,L3FCC2,DEMO_TAG_02,DEMO02RB,DEMO0000000002,DE002,C002,2026-12-10T10:59:03+08:00,false
```

## 首版验收

1. 输入 `L2面漆储存线`，使用当前设备配置得到 99 个唯一滚床点，涉及 `L3F13` 和 `L3FCC2`。99 是该区域当前的配置验收值，程序的计数来自所读配置。
2. 一次运行产出两张表，汇总和明细使用相同的标签及读数时间。用输出可重算车数及上面的计数关系。对未读点、占位记录多匹配、重复车身和零车身给出约定结果。
3. 其他区域完成标签维护后，换一个 `process_area` 值即可用同一程序生成同样格式的两张表。

## 来源

- [缓存区标签清单](PSIS_缓存区process_area标签清单.md)
- [设备配置](../data/deviceConfig.json) · [PG 位置表结构与血缘](../data/rb_position_data_schema.md)
