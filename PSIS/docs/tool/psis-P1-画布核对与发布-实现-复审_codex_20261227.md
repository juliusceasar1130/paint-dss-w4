# PSIS P1 第二批「画布、核对与确认发布」实现独立复审报告

> owner: codex (主线程归档)
> 日期：2026-12-27
> 分支：`w5-3`，详设基线 `db4b0f6`（第二批详设 V0.3 定稿）
> 结论：**4 子批全部通过客观门与独立复审；B2-D 经 Tier 3 终轮单轴终验 PASS，第二批关账。**

## 1. 交付范围

第二批详设 `PSIS/docs/tool/psis-P1-画布核对与发布-spec_V0.3.md`，分 4 个子批：

| 子批 | 内容 |
|---|---|
| B2-A | 后端只读契约与双版本生成（217 基线 + 50 项新增 HTTP/契约测试） |
| B2-B | 前端核心逻辑与双版本会话层（113 项 Vitest、严格 `tsc`） |
| B2-C | 前端全部 UI 组件接入双版本模型、统一术语、节点摘要/四许可视图/按用途连线/PVC C&D/统一核对撤回/13 组范围/冻结只读适配器/1.0 只读与显式升级弹窗、完整生产构建 |
| B2-D | Playwright E2E（B2-01–B2-20 与 §7.4 继承表）+ §7.3 离线构建、wheel 打包、隔离安装全链验收 |

## 2. 最终客观门证据（主控亲跑，2026-12-27）

| 门 | 结果 |
|---|---|
| `check_contract.py` | 退出码 0（TypeScript 与 E1/E2 Schema、OpenAPI 一致） |
| 后端离线 `pytest` | **267 passed, 1 skipped**（5 个冻结基线文件 217 passed + 新增 50 项；`test_cache_query_live.py` 默认跳过） |
| `npm run typecheck` | 0 错误 |
| `npm run test`（Vitest） | **113 passed** |
| `npm run build` | 成功 |
| wheel 打包与隔离安装 | `psis-0.1.0-py3-none-any.whl`，SHA-256 `8f99bb75524e99563064d51d9cc11effd596fe15eccd15acaf14f709b89dd51a`；隔离 venv（`--system-site-packages`）安装后验明 `site-packages`、两版 Schema 与静态资源 |
| Playwright E2E（隔离安装 wheel） | **127 passed**（0 skipped / 0 failed，退出码 0；含 Tier 3 新增 7 项） |

## 3. 复审轮次与结论

### B2-A

- 客观门：`check_contract` PASS、217 基线 + 50 项新增全绿。
- 双轴复审：**PASS**（Standards 轴与 Spec & Logic 轴均通过）。

### B2-B

- 客观门：113 项 Vitest 全绿 + 严格 `tsc` 零错误。
- 执行线程：[\[执行-Tier2\] PSIS P1 B2-B 前端核心逻辑与双版本会话层](t3-thread://v2/ee639d4e-a7e0-48c8-8898-a491a9059005/thread:delegated-task:command%3Amcp%3A46b8379d-9b92-456b-a917-590adc0b61c3%3Adelegate-task%3A1eb5e37a-431e-4f84-98e5-6846ee0414d3)
- 第 2 轮复验：Standards 轴 PASS（[\[审核-Standards-复验2\]](t3-thread://v2/ee639d4e-a7e0-48c8-8898-a491a9059005/thread:delegated-task:command%3Amcp%3Abbc894c7-f1fc-4a12-a168-fd3bfb0904eb%3Adelegate-task%3A7e5f1d22-a5f8-4a47-9abe-fce2cb8baac1)）；Spec 轴终验 PASS（[\[审核-Spec-终验\]](t3-thread://v2/ee639d4e-a7e0-48c8-8898-a491a9059005/thread:delegated-task:command%3Amcp%3Abbc894c7-f1fc-4a12-a168-fd3bfb0904eb%3Adelegate-task%3A094d0ab5-f1fc-4722-8d44-9698bfeb6659)）。

### B2-C

- 客观门：`typecheck` 0 错误、`test` 113 passed、`build` 成功。
- 执行线程：[\[执行-Tier2\] PSIS P1 B2-C 前端 UI 组件与完整生产构建](t3-thread://v2/ee639d4e-a7e0-48c8-8898-a491a9059005/thread:delegated-task:command%3Amcp%3Abbc894c7-f1fc-4a12-a168-fd3bfb0904eb%3Adelegate-task%3A84974eb9-a7df-4558-a74a-a76454c1edc0)
- 复验：Standards 轴 PASS（[\[审核-Standards-复验\]](t3-thread://v2/ee639d4e-a7e0-48c8-8898-a491a9059005/thread:delegated-task:command%3Amcp%3A0cddd8a7-620e-4596-97d5-66c3339a95b6%3Adelegate-task%3A30a5d115-94d5-4d40-91ea-68108b324b3f)）；Spec 轴终验 PASS（[\[审核-Spec-终验\]](t3-thread://v2/ee639d4e-a7e0-48c8-8898-a491a9059005/thread:delegated-task:command%3Amcp%3A0cddd8a7-620e-4596-97d5-66c3339a95b6%3Adelegate-task%3A70dfd9cd-b3af-4737-be33-071bdebfbba2)）。

### B2-D

- 初版客观门：74 项 E2E 全绿（隔离 wheel SHA-256 `458DA6BE…`）。
- 第 1 轮双轴复验：FAIL（6 项 P1 + 1 项 P2）；定点修复后客观门全链通过（115 项 E2E，wheel SHA-256 `93B297DE…`），Standards 轴复验 PASS（[\[审核-Standards-复验\]](t3-thread://v2/ee639d4e-a7e0-48c8-8898-a491a9059005/thread:delegated-task:command%3Amcp%3Acc7b74f1-a470-465e-ab0f-86a2d76bd843%3Adelegate-task%3Ab06d6cbd-ecfa-474b-b105-3ebf35864380)），Spec 轴复验仍有 3 项 P1 + 2 项 P2。
- Tier 3 终轮（用户授权，仅改 `e2e/` 三个文件，修复 4 项 P1 + 3 项 P2）：[\[执行-Tier3\]](t3-thread://v2/ee639d4e-a7e0-48c8-8898-a491a9059005/thread:delegated-task:command%3Amcp%3A9cf524e6-9081-4279-915c-bf67d9f74f5e%3Adelegate-task%3Aecf76eae-185c-4c98-8974-1e34266dcf8f)；主控重跑全链客观门（127 项 E2E，wheel SHA-256 `8f99bb75…`）。
- 单轴终验（用户指定不用 Antigravity，仅 Codex 一轴）：**PASS**，Spec 3/3、Standards 4/4（[\[审核-终验\]](t3-thread://v2/ee639d4e-a7e0-48c8-8898-a491a9059005/thread:delegated-task:command%3Amcp%3A9cf524e6-9081-4279-915c-bf67d9f74f5e%3Adelegate-task%3Ad058971d-c668-4783-8e4f-c695b5809e65)）。

## 4. 关账口径

- 第二批（任务卡步骤 2）**验收通过**，勾选并推进至步骤 3（第三批：清单、共用规则与共享资源，详设待启动）。
- 本报告不执行 `git commit`；变更文件清单与建议提交信息见主线程关账呈报。`PSIS/AGENTS.md` 的改动为用户独立修改，不属第二批交付。