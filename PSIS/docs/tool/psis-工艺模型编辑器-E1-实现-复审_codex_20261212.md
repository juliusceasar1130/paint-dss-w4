# PSIS 工艺模型编辑器 E1 实现复审

2026-12-12 · [E1 详细 SPEC V0.1](PSIS_Process_Model_Editor_E1_Spec.md) · [总体 SPEC V0.2](PSIS_Process_Model_Editor_Spec_V0.2.md) · [BM 任务入口](PSIS_Process_Model_Editor_BM_Task.md)

按 [PSIS 开发指引](../../AGENTS.md) 由开发角色实现和整改，复审角色独立只读检查，主线程汇总验收证据。阶段状态以 Basic Memory 任务卡为准。

## 交付与证据

| 详细规格 | 实现与验收证据 |
| --- | --- |
| E1.1 模型和数据格式 | [Pydantic 类型和文件解析](../../src/psis/topology/model.py)、[JSON Schema](../../src/psis/topology/process_model.schema.json)、[脱敏草稿](../../tests/fixtures/topology/demo_draft.json)与[冻结发布](../../tests/fixtures/topology/demo_release.json)。T03、T12 核对读写、格式版本、Schema 一致性和坏输入。 |
| E1.2–E1.3 设备索引和归属 | [设备快照](../../src/psis/topology/devices.py)、[映射对账](../../src/psis/topology/mappings.py)及[差异与重审](../../src/psis/topology/review.py)。T01、T02、T04、T05、T09、T11 核对精确标签、键回退、包含 98／99／97 点的脱敏三线、合拆和别名、失效选择与排除。 |
| E1.4 图及工况 | [图视图](../../src/psis/topology/graph.py)、[范围、许可和工况校验](../../src/psis/topology/validation.py)。T06–T07 核对方向、回路、平行边、条件边及面漆三类误放。 |
| E1.5–E1.6 存储与校验 | [存储](../../src/psis/topology/storage.py)、[结构检查](../../src/psis/topology/structure.py)。T03、T08–T12 核对并发、写入故障、配置漂移、损坏恢复、范围闭合和冻结回放。 |
| E1.7 离线回归 | [T01–T12 自动化用例](../../tests/test_topology.py)及 [现有 CLI 测试](../../tests/test_cache_query_cli.py)。 |

## 实测环境与复跑

Windows 上使用 paint-dss conda 环境的 Python 3.13.15、Pydantic 2.14.4、NetworkX 3.7 和 pytest 9.1.1。从 PSIS 目录运行以下命令。

~~~powershell
conda run --no-capture-output -n paint-dss python -m pytest -q -ra -p no:cacheprovider --basetemp=outputs/e1-primary-final-locked
~~~

主线程复跑结果为 **79 项通过、1 项跳过**，其中 53 项为 E1 自动化测试，26 项为既有 CLI 测试。本机已有 pytest 默认缓存与临时目录存在 Windows 写权限问题，因此使用独立临时目录并关闭 pytest 缓存。真实 PG 冒烟默认跳过。

主线程另以 E1 规格中的原始 JSON 验证修订 4 的发布、同键新增别名触发重审、修订 5 拒绝同次重新确认、连续恢复为修订 6 和 7，以及移开源配置后的修订 4 冻结回放。另用两个进程验证同一版本仅一次保存和发布成功。独立构造的面漆案含 21 条物理边和 12 条许可边，分别误放多跳跨线、停喷入口和待核枢纽边，均触发 BASELINE_CONFLICT、许可图为空且禁止确认发布。

离线构建 wheel 并验证包中存在 JSON Schema。保留基本安装依赖、禁止导入 Pydantic 和 NetworkX 时，缓存查询 CLI 仍可从 wheel 内容导入。

## 复审发现和复验

初审独立复跑为 58 项通过、1 项跳过。审核方给出以下五项可复现发现，开发角色修订后新增对应回归。

| 初审发现 | 修订与复验路径 |
| --- | --- |
| 设备源位于模型上版备份路径时，保存可能先覆盖配置，再因配置无效终止。 | 锁前和提交前核对设备源实际路径及文件身份，拒绝与模型写入路径重合，保留普通的同目录设备文件。T08 核对源文件、草稿及计数器。 |
| 带原稿的纯校验可能在配置改变时仍判发布可行，或对未提供现配的保存预览跳过已存状态比对。 | 发布要求现配摘要匹配，拒绝未经保存的编辑。保存预览使用可信原索引执行重审。冻结重放只接受发布文件。见 T09、T10。 |
| 确认列表若收到一个字符串，会按字符拆开并误确认多个对象。 | 确认参数要求按对象类型提供合法 ID 集合，格式及身份错误在写入前返回。见 T09。 |
| 手动撤销映射核对时，相关节点仍可留在确认范围，导致依赖未闭合并影响无关节点。 | 映射退出确认时同步撤销关联节点核对并收缩范围，保留闭合的无关部分。见 T09。 |
| 候选或范围外对象缺少核对信息时，清单只记排除，未给待核提示。 | 增加对象级 review 提示，并在冻结重放时复算内部诊断。见 T10、T11。 |

T09 同时补测了仅排序变更、整组成员不变时新增来源别名，以及选中键换标签后禁止发布。主线程另以脱敏输入复现五项问题并核对整改表现。

首轮复验确认以上问题已修复，追加检查发现第 4 稿搭配最新外层修订号时会覆盖第 5 稿。[存储层](../../src/psis/topology/storage.py)补齐工作副本内嵌修订号校验。终审以 Draft、字典和 JSON 字节三种形态复验，纯校验与实际保存均返回 REVISION_CONFLICT。草稿、备份、计数器和设备配置逐字节一致，重开仍为第 5 稿。

**独立终审通过，未发现遗留阻断项。** 终审在独立输出目录复跑全部离线用例，79 项通过，1 项真实 PG 冒烟跳过。面漆脱敏样例的工况与许可仅用于测试。现场枢纽放行、面漆 3 线有效容量及 JPH 算例差异仍按原专项跟踪。
