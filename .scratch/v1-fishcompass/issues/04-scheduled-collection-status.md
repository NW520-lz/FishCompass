# 04 · 定时更新并显示采集状态

Status: resolved
Blocked by: 02

## Deliverable & Acceptance

设置每日采集时间，也可手动触发。用离线数据跑通调度，重复运行不重复入账，采集失败时仍可查看上次成功的样本和时间。

## Comments

- Verified via `test_ticket_04_schedule_idempotency_and_failure_fallback` and live HTTP trigger checks: timezone-aware schedule tick, duplicate fingerprint suppression, and failure preservation of last successful samples.
