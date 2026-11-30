# 01 · 导入并查看商品样本

Status: resolved
Depends on: none

## Deliverable & Acceptance

在 Windows 启动工作台，导入 CSV／JSON 后看到商品标价、想要人数和原链接。同一商品去重，重复观察保留历史，未知值和 0 分开显示。

## Comments

- Verified via `test_ticket_01_import_dedup_history_and_null_vs_zero`: UTF-8 CSV & JSON import, cross-keyword `item_id` deduplication, strict `null` vs `0`, idempotent repeat import (`duplicate_skipped=True`), and 2-day history snapshots.
