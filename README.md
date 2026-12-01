# FishCompass

Windows 本地运行的闲鱼 AI 模型选品与测款工作台（v1）。

## 功能定位

- **机会榜 (`/`)**：将已接入与未接入的 AI 模型放在同一张机会榜，优先发现**已有需求且同类卖家较少**的竞争空档；不满足门槛的模型留在同页观察区，避免把缺失或低样本误读为没需求。
- **模型与采集设置 (`/models`)**：维护模型名称、别名、监控词、接入状态及可交付规格/合规确认；配置每日定时采集或手动触发离线样本、导入 CSV / JSON、按商品 ID 去重并查看历史快照。
- **草稿与测款 (`/drafts`)**：基于我方已确认规格与同行关键词/价格带生成并编辑多个上架草稿（支持 OpenAI 兼容接口及离线模板回退）；手动发布后关联闲鱼链接并按前 7 天统一比较有效咨询。
- **Edge 闲鱼运营采集**：自动扫描关键词和关注的同行，查看公开热度、涨势和在售商品，选中后生成上架草稿。自己的商品详情和“我的发布”列表支持核对后单条或批量同步测款指标。见 [安装和使用说明](browser-extension/README.md)。

## 技术栈

- **后端**：Python 3.13 + FastAPI + SQLite (`data/fishcompass.db`)
- **前端**：Vue 3 + Vite + TypeScript（OKLCH 设计系统）
- **参考工程**：架构参考 `Usagi-org/ai-goofish-monitor`（MIT）的数据本地化与适配器思路，数据采集与 AI 文案均通过独立 Protocol 适配器解耦。

## Windows 快速启动

```powershell
# 一键构建前端（首次）并启动本地工作台
./start-windows.ps1
```

启动后在浏览器打开 `http://127.0.0.1:8000`；如果是空白库，可在首页点击 **一键初始化演示模型并采集 Day 1** 体验完整流程，或在「模型与采集设置」导入 `backend/fixtures/sample_import.csv`。后端接口契约见 [docs/backend-api.md](docs/backend-api.md)。

## 验证命令

```powershell
# 后端单元测试与代码检查
python -m pytest backend/tests -v
ruff check backend

# 前端类型检查与构建
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

## 工单 07（真实数据接入验收）前置条件

当前版本已完成离线与导入数据下的完整闭环（工单 01–06）。接入真实自动采集前，请先确认：
1. 所选数据源具备允许用于商业选品的合规权限；
2. 实现新的 `CollectorAdapter` 接入该数据源；
3. 对一个大模型关键词和一个视频模型关键词连续完成两次日采集，并抽查原商品链接、标价与可见需求指标。
