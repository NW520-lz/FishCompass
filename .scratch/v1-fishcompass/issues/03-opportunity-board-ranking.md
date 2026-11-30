# 03 · 按竞争空档排机会榜

Status: resolved
Blocked by: 02

## Deliverable & Acceptance

已接入和未接入的模型放在同一张榜。达到需求门槛的模型优先按卖家数从少到多排，卖家数相同时比较平均想要人数。样本不足的模型留在观察区。

## Comments

- Verified via `test_ticket_02_and_03_models_matching_and_opportunity_board` and live `/api/opportunities`: unintegrated `Seedance 视频生成` ranked #1 by fewer sellers + avg wants, while `Codex 编程额度` stayed in `observation_zone` with explicit reasons.
