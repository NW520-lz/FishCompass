# FishCompass 协作约定

- Codex 负责 `backend/`，包括 FastAPI、SQLite、采集适配器、业务规则和后端测试。
- Antigravity 负责 `frontend/`，包括 Vue 页面、交互和 Chromium 联调。
- 前后端以 [API 契约](docs/backend-api.md) 和 [本地规格](.scratch/v1-fishcompass/spec.md) 交接。后端先明确接口和响应，前端按契约接入。接口有出入时，交接路径、请求、实际响应和预期结果。
- 并行时各自在自己的分支或 worktree 工作。同一个文件只安排一位写入者。交叉审查先给出发现，由该文件的负责人修复。
- 用小提交交接，记录提交号、验证命令及剩余问题。先用离线样本验证完整流程，真实数据源单独验收。
- 生图和视频生产使用至简未来对应的技能。
