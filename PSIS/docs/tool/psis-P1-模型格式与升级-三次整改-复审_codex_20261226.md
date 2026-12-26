# PSIS P1 第一批模型格式与升级第三轮独立复审

> owner: codex

2026-12-26 · 分支 `w5-3` · 交接基点 `222f926` · 最终验收时 HEAD `0a4ae5d`。

## 1. 复审结论

依据 [第一批详设 V0.3](psis-P1-模型格式与升级-spec_V0.3.md) §4.3、§5、§6 和 B1-01/02/04/09–12，[E3 详细规格](PSIS_Process_Model_Editor_E3_Spec.md) §2.1、§3.3、A08，以及 Basic Memory 的 PSIS 方案主线第三轮裁决，最终冻结件通过独立设计及代码复审。主线程完整执行五组离线测试，**217 passed，119.39 秒，退出码 0**。覆盖原 204 项，含真实 127.0.0.1 HTTP 环回，以及新增 13 项。原测试及断言全部保留，B1-10 增补四条断言。

本报告记录工程验收证据。阶段进度见 Basic Memory 原 P1 任务卡。现场 A10、真实 PG 与真实模型迁移另按相应验收要求执行。

## 2. 变更与独立复验

| 规格 | 修改和验证证据 | 结论 |
| --- | --- | --- |
| §4.3、§5；B1-04/09 | [边界捕获](../../src/psis/topology/boundary_v2.py#L127) 和 [提交](../../src/psis/topology/storage.py#L772) 区分已有证据、预览拟议变化及成功提交。未建立边界的新稿保留空来源。普通名称、布局和计数器跳号不推进来源，新增已核限制使用实际提交修订，失败提交保留原稿和证据。保存回执、磁盘及重开一致。 | 通过 |
| §4.3、§5；B1-09/10/12，R07 | [核对](../../src/psis/topology/review_v2.py#L1090) 和 [历史合并](../../src/psis/topology/storage.py#L1238) 覆盖复审发现的三项缺口。零成功纯确认在设备漂移下也不提交，共用当前安全许可快照。有效的较新确认发行仍贡献限制，较高损坏发行使许可清空。超出原件修订的自报来源不进入历史。有旧工况失证的对象在确认时逐项退回；新工况新增硬限制使用实际提交修订，保留旧工况待核标记。原 R07 的来源 2、3 和空值、备份恢复及 B1-10 确认发行核销通过。 | 通过 |
| §4.3、§5、§6；B1-02/09 | [迁移](../../src/psis/topology/upgrade.py#L735) 按统一对象键保存旧限制。[历史归一](../../src/psis/topology/storage.py#L1200) 对照迁移记录，识别此前软件在空稿和仅继承旧硬限制的稿件中写出的无证来源。独立以旧软件产生的实物复验，包括迁移后连续两次纯改名和存在旧冻结发行。重开、再保存和新发布的本模型来源均为空，两个旧禁行及 `migration.source_revision=4` 保留。实际新增并确认本模型硬限制时来源为成功提交修订 5、6，后续改名沿用。 | 通过 |
| §5；B1-01/11/12，E3 A08 | [冻结件调阅](../../src/psis/topology/storage.py#L1932) 使用同一目标原字节验证和返回。无关草稿或备份的待登记故障只阻断可信历史入口。目标标记在内存、持久账本或两者转换期间均拒绝。账本不可读取或损坏、目标冻结校验失败均拒绝。旧冻结件在现配缺失时独立重放，原字节与复验前 SHA-256 一致。 | 通过 |

## 3. 回归记录

| 工件与执行方式 | 结果 |
| --- | --- |
| 整改前冻结副本，五条原 HTTP 用例定向重现 | 5 failed，退出码 1。U02、U04/U05、U07/U12、U11 为 `baseline_boundary` 的保存重开差异，A08 为旧发行下载收到诊断错误。完整堆栈留本机。 |
| 首个实现冻结件，真实 HTTP 全量 | 210 passed，退出码 0。独立复审另查出零成功写入、未来来源污染和恢复重核三项反例，继续补修。 |
| 补修冻结件，真实 HTTP 全量 | 214 passed，退出码 0。独立复验三项通过，进一步用旧软件生成的实物核查历史兼容。 |
| 旧数据兼容中间冻结件，真实 HTTP 全量 | 深层 `--basetemp` 跑出 214 passed、2 failed。B1-12 的归档目标路径达 264 字符，`os.link` 报 `WinError 3`，U09 底图上传返回 503。同一工件以短临时根重跑得到 216 passed、退出码 0，见 [P43](../../../PITFALLS.md#p43-windows-pytest---basetemp-过长触发-oslink-winerror-3)。 |
| 最终冻结件，短路径真实 HTTP 全量 | **217 passed，119.39 秒，退出码 0**。新增多次旧版改名与本地新核对的对照。 |
| 最终冻结件，独立复审 | 基于作者外的旧实物及独立故障探针验证，旧空稿、仅继承禁行的迁移稿、带旧发行的迁移稿、实际确认与再次改名、零成功可信历史投影均通过。 |

实际命令从 `PSIS/` 发起，`--basetemp` 指向每轮唯一的短临时路径。

```powershell
conda run --no-capture-output -n paint-dss python -B -u -m pytest -q -p no:cacheprovider --basetemp=$pytestTemp tests/test_topology.py tests/test_topology_v2.py tests/test_topology_v2_remediation.py tests/test_topology_editor.py tests/test_cache_query_cli.py
```

本机日志目录为 `%TEMP%/psis-p1-third-baseline-38336e8f04e0486ea04f41665cf7e68b/`。整改前失败日志为 `http-baseline/five-http-before.log`，最终全量日志为 `http-full-round3-delivery.log`。

## 4. 最终冻结工件

| 文件 | SHA-256 |
| --- | --- |
| `src/psis/topology/boundary_v2.py` | `2BA14A411792D607ED53041CDBCB23BC75A7BD007679AEA8C54225A46F88FEB4` |
| `src/psis/topology/review_v2.py` | `036FF1FD6874974EA33022141AE2B60BA85E4AA0973924BAF7F14F2103C3F603` |
| `src/psis/topology/storage.py` | `AE75EEEA2383DC712EC2F0892AAB7C4E18A3EB089522ADA2D0441423C65E7327` |
| `src/psis/topology/upgrade.py` | `595A1DD37FD68450B13597310A3BFE5942B603F7FD71C9A0C5A86C78CD6E8BAC` |
| `tests/test_topology_v2.py` | `86C39872CF2E34506D4CE21B2336D3C8C514A948AFC898D353D6DADF79DA8337` |
| `tests/test_topology_v2_remediation.py` | `31DD1988DE4F6271559F491ED42E370AFE3C8AB917046DC7B39287B7E841D881` |
| 原 `tests/test_topology_editor.py` | `A31BDD473222600E7ACFBFE6FD85CC51C0C5D68B5C682E18BCA7808738D1AC2A` |
| 第一批详设 V0.3 | `8171D2E7D484CA6C942AA92FCA48A8EAC9141376702C5E414A763A3F841FB96F` |

`222f926..0a4ae5d` 仅涉及 DSS 站点目录。复审与全量测试沿用同一组 PSIS 冻结工件。
