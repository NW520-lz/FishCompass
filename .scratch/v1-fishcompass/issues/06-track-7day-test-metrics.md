# 06 · 按闲鱼链接记录测款结果

Status: resolved
Blocked by: 05

## Deliverable & Acceptance

把已上架链接关联到具体草稿，手动记录浏览、想要和有效咨询。按上架后的前 7 天比较，优先看有效咨询。

## Comments

- Verified via `test_ticket_06_and_restart_persistence`: draft-to-URL binding, Day 1..7 window aggregation, strict unrecorded (`null`) vs `0` comparison ordering, and SQLite persistence across app restart.
