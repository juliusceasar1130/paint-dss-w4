# Triage Labels

技能用 5 个标准分诊角色说话。本表把它们映射到本仓库 issue tracker
（Basic Memory Task Board）里的实际表示。

| mattpocock/skills 角色 | 本仓库 BM 里的表示 | 含义 |
| --- | --- | --- |
| `needs-triage` | `status: active`，无 steps、未指派（新建未评估） | 需要评估这条工单 |
| `needs-info` | `status: blocked`，blocker 写明缺什么信息 | 等提报方补充信息 |
| `ready-for-agent` | `status: active`，描述 + steps 完整、未指派 | 可直接被 agent 领取 |
| `ready-for-human` | `status: active`，`assigned_to: human` | 需要人实施 |
| `wontfix` | `status: abandoned` | 不做 |

技能提到某个角色时（如「贴 AFK-ready 标签」），用本表对应的 BM 表示。
