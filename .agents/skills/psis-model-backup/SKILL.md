---
name: psis-model-backup
description: Make a hash-verified safe-copy backup of a PSIS 工艺模型编辑器 model directory (the manual 「另存为副本」before risky edits). Use when the user asks to back up, copy, or snapshot a PSIS editor model, or before risky edits in the topology editor. Covers the current state only; it does not recover lost revisions.
---

# PSIS Model Backup (Safe Copy)

Manual safe copy of a PSIS 工艺模型编辑器 model directory. Each model directory is self-contained (draft / previous / counter / releases) and the storage layer writes atomically per file, so a whole-directory copy is a consistent snapshot of「此刻状态」. Retire this practice once the governed save-as clone ships (see References).

## 步骤

1. **定位源模型目录**。模型目录 = 运行实例 `--model-root` 下的一个子目录；读其 `draft.json` 确认 `model_id` 与修订号。完成判据：`draft.json` 可读且修订号已记录。
2. **定副本位置**。活动 model root **之外**的日期化目录，如 `PSIS/data/backups/<YYYYMMDD>/<源目录同名>`。完成判据：目标父目录存在、目标自身不存在。
3. **复制并过两道门**。运行 `scripts/safe_copy.sh <源目录> <目标目录>`。完成判据：脚本打印 `BACKUP-OK`。两道门任一失败 → 换空档期重拷；仍失败 → 停下报告，**手改副本永禁**。
4. **呈报**。目标路径、文件数、覆盖的修订（draft / previous / releases）、不覆盖项（已丢修订、root 层笔记）。完成判据：四项齐。
5. **交代日后打开方式**。隔离实例：`python -m psis.topology_editor --model-root <目标父目录> --port <空闲端口>`（设备配置参数同原启动命令）。完成判据：命令已交付用户。

脚本内置的两道门：逐文件 sha256 源↔副本一致；修订一致性 `counter ≥ draft ≥ previous`。

## 坑（缓存环境不会告诉你的）

- **副本绝不放进活动 model root**。`list_models` 扫描 root 全部子目录（`service.py`），副本内文档仍带源 `model_id` → 列表出现同 id 双条目、打开不确定。
- **保存中途拷贝可能混代**（draft 与 counter 分步替换）；两道门兜底，失败即空档期重拷。
- **副本原样继承确认态与许可**。纯备份可用；当工作变体用缺重置语义（受治理克隆会重置为待核，见 SPEC R05）。
- **`PSIS/data/` 在 gitignore 内**：备份不入库、不出现在 git 历史。
- **清理备份走删除闸门**：列路径等用户确认，或移 `C:\Users\julius\.Trash\`。
- **备份覆盖「此刻」不覆盖历史**：已丢修订（如全车间候选修订 5）拷贝追不回，那是草稿历史留存功能的活。

## References

- 受治理后继（另存为克隆）：`PSIS/docs/tool/psis-工艺模型编辑器-安全副本-扩展_V0.1.md`
- 实践留痕：`PSIS/data/backups/20261215/`（2026-12-15，draft 修订 8 + previous 7 + releases 2/3，哈希已验）