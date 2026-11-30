# FishCompass v1 Workbench Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 Windows 本地完成从导入或定时采集样本、查看机会榜、准备上架草稿，到按闲鱼链接比较首周有效咨询的工作流。

**Architecture:** 在现有 FastAPI、SQLite 和适配器原型上继续，用 `/api/v1` 交付稳定接口。Vue 工作台复用后端的采集批次、榜单、草稿版本和测款结果。导入、手动采集、定时采集共用批次写入，市场与演示数据独立。

**Tech Stack:** Python 3.13、FastAPI、Pydantic 2、SQLite、pytest、Vue 3、Vite、TypeScript、npm。

## Global Constraints

- 在 Windows 本地单人运行，服务监听 `127.0.0.1`。前端开发使用同源代理，发布版由现有 FastAPI SPA 路由提供静态文件。
- “未知字段保留为空，真实 `0` 照常保存。同一批重复执行不增加计数。”
- “默认至少 3 个同时具备卖家标识和想要人数的有效样本，且想要人数合计至少 5，才进入正式排名。”不同卖家数用所有已知卖家，按卖家数升序、有效样本平均想要人数降序排序。接入状态不影响排名。
- “我方承诺严格来自已确认信息。”草稿支持兼容 OpenAI 格式的后端和现有本地模板。运营者确认类目权限和转售条件后生成，闲鱼上架由运营者手动完成。
- 上架当天为第 1 天，比较前 7 个自然日的有效咨询。显示咨询记录覆盖天数，保留缺失与零的区别。
- 使用正式样本需核实数据使用权限。离线源只写演示数据。

---

## 依据和执行顺序

- 业务范围以 [本地规格](../../../.scratch/v1-fishcompass/spec.md) 为准，HTTP 字段和规则以 [接口设计](../../backend-api.md) 为准。术语见 [领域模型](../../../CONTEXT.md)。前端沿用 [产品页面](../../../PRODUCT.md) 和 [设计规范](../../../DESIGN.md)。
- 实地检查时，`feat/v1-workbench` 已有未提交的后端、原型 `/api/*` 路由、三个 Vue 页面、Windows 启动脚本、演示样本和工单 01–06 的原型测试。执行时先检查最新改动，优先扩展原型并保留现有记录。独立 worktree 需要先有包含这些文件的提交，创建 worktree 本身不会带走未跟踪文件。
- 工单 01 → 02，之后 03、04、05 各自可开发。06 依赖 05，07 的接入依赖 04 和确认过的数据来源。共享的 `db.py`、`schemas.py`、`main.py` 和前端 API 文件逐张合入，避免并行覆盖。
- 若已有真实原型数据，数据库迁移使用 SQLite 备份 API 留副本。新增列和表按切片用 `schema_migrations(name TEXT PRIMARY KEY)` 记录已执行的迁移，旧 ID 保留。公开 JSON ID 用字符串。原型路由在当前客户端迁移期间继续可用，已有原型测试作为行为基线。若基线测试要求与规格冲突的行为，例如将可能误导的承诺改成听起来相近的词，随实现一并修正测试预期。

## 文件分工

| 范围 | 承担职责的文件 |
| --- | --- |
| 应用入口和配置 | `backend/app/main.py` 注册路由并管理异步任务与定时器生命周期，`backend/app/config.py` 读取本地配置。 |
| 存储和契约 | `backend/app/db.py` 管理 SQLite 和迁移，`backend/app/schemas.py` 定义输入输出，新增 `backend/app/services/jobs_service.py` 管理持久任务、幂等键和状态恢复。 |
| 采集与导入 | `backend/app/routers/samples.py`、`backend/app/routers/collections.py` 暴露接口，`backend/app/services/ingestion_service.py`、`backend/app/services/normalization.py`、`backend/app/services/scheduler_service.py` 负责批次，`backend/app/adapters/file_import_adapter.py` 和 `backend/app/adapters/offline_adapter.py` 处理格式和演示源。 |
| 目录和机会 | `backend/app/routers/models.py`、`backend/app/routers/opportunities.py` 提供目录、交付方案、榜单和证据，`backend/app/services/matching_service.py`、`backend/app/services/ranking_service.py` 负责归类和排序。 |
| 草稿与测款 | `backend/app/routers/drafts.py`、`backend/app/routers/listings.py` 提供入口，`backend/app/services/draft_service.py`、`backend/app/services/test_metrics_service.py` 保留版本和测款窗口。现有 `backend/app/adapters/copywriter_base.py`、`backend/app/adapters/openai_copywriter.py` 对接 AI 和本地模板。 |
| 前端 | `frontend/package.json`、`frontend/package-lock.json` 和 `frontend/vite.config.ts` 定义构建，`frontend/src/router.ts` 定义路径，`frontend/src/api/client.ts` 和 `frontend/src/types/api.ts` 定义请求和类型。沿用三个页面 `frontend/src/views/OpportunityBoardView.vue`、`frontend/src/views/ModelsAndCollectionView.vue`、`frontend/src/views/DraftsAndTestsView.vue`，以及现有 `frontend/src/components/MetricValue.vue` 和 `frontend/src/components/ModelEvidenceDrawer.vue`。 |
| 运行和验收 | `backend/tests/conftest.py` 复用临时 SQLite 与 `TestClient`，`backend/tests/test_api_v1.py` 增加契约用例，`start-windows.ps1` 启动和 `README.md` 说明导入、离线演示、草稿、配置和测款。 |

## 执行环境

命令在仓库根目录用 PowerShell 运行。开始执行时先保留当前工作区状态，安装依赖并记录原型基线。若已有虚拟环境，沿用该环境。

```powershell
git status --short --branch
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m pytest backend/tests/test_tickets_01_to_06.py -v
```

基线测试用于发现工作区已完成的行为，记录现有失败后再进入切片。每个切片先运行指定用例确认契约缺口，实现后重跑，最后运行 `.\.venv\Scripts\python.exe -m pytest backend/tests -v`。没有锁文件时先运行 `npm --prefix frontend install --package-lock-only`。前端安装使用 `npm --prefix frontend ci`，完成页面后运行 `npm --prefix frontend run typecheck` 和 `npm --prefix frontend run build`，预期退出码为 0。提交前用 `git diff --cached --stat` 确认只暂存本切片改动，使用工单末尾的提交消息。

### Task 1: 导入样本、去重和查询历史

**工单和依赖：** 01，无依赖。  
**Files:** 修改 `backend/app/db.py`、`backend/app/schemas.py`、`backend/app/main.py`、`backend/app/routers/samples.py`、`backend/app/services/ingestion_service.py`、`backend/app/services/normalization.py`、`backend/app/adapters/file_import_adapter.py`、`frontend/src/api/client.ts`、`frontend/src/types/api.ts`、`frontend/src/views/ModelsAndCollectionView.vue`；新增 `backend/app/services/jobs_service.py`、`backend/tests/test_api_v1.py`，前端没有锁文件时生成 `frontend/package-lock.json`。  
**Interfaces:** 沿用 `create_app(settings: Settings | None = None) -> FastAPI`、`ingest_samples(db_path: Path, *, samples: list[NormalizedSample], trigger_type: str, source: str, is_demo: bool, run_at: str | None = None) -> ImportResultOut`，给后者添加选填批次覆盖元数据。提供 `POST /api/v1/imports` → `202 {"job_id": "…"}`、`GET /api/v1/jobs/{id}`、`GET /api/v1/capture-runs` 和 `GET /api/v1/observations` → `{"items": [...]}`。

- [ ] **写入异步导入契约用例。** 测试复用 `client` fixture。下面的等待函数也用于后续采集和草稿用例。

```python
from time import monotonic, sleep


def await_job(client, response, expected="succeeded"):
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    deadline = monotonic() + 5
    while monotonic() < deadline:
        result = client.get(f"/api/v1/jobs/{job_id}")
        assert result.status_code == 200, result.text
        job = result.json()
        if job["status"] in {"succeeded", "failed"}:
            assert job["status"] == expected, job
            return job
        sleep(0.02)
    raise AssertionError(f"job did not finish: {job_id}")


def test_v1_import_history_keeps_zero_and_null(client):
    for day, wants in [(1, ""), (2, "0")]:
        stamp = f"2026-11-0{day}T01:00:00Z"
        row = f"abc,Example,https://www.goofish.com/item?id=abc,s,2900,{wants}"
        content = f"item_id,title,listing_url,seller_id,price_fen,want_count\n{row}\n{row}\n"
        inputs = {
            "files": {"file": ("observations.csv", content.encode(), "text/csv")},
            "data": {"dataset": "demo", "source_name": "pytest", "observed_at": stamp},
            "headers": {"Idempotency-Key": f"import-day-{day}"},
        }
        response = client.post("/api/v1/imports", **inputs)
        await_job(client, response)
        assert client.post("/api/v1/imports", **inputs).json() == response.json()
    response = client.get("/api/v1/observations", params={"item_id": "abc", "dataset": "demo"})
    history = response.json()["items"]
    assert [row["want_count"] for row in history] == [0, None]
    assert all(row["price_fen"] == 2900 for row in history)
```

- [ ] **运行红灯。** `.\.venv\Scripts\python.exe -m pytest backend/tests/test_api_v1.py -k import_history -v`。预期原型缺少 `/api/v1/imports` 时收到 `404`。
- [ ] **接入持久任务和观察投影。** 用 `jobs(id, kind, payload_json, status, result_json, error_json)` 存任务，用唯一 `(route, key)` 的幂等记录保存请求指纹和任务 ID。同键不同内容返回 `409`。入队与幂等记录在一个事务中，任务由 FastAPI lifespan 启动单一处理循环。导入任务在本地保存请求内容，完成后清理上传临时数据。延用 `UNIQUE(run_id, item_id)`，观察史按采样时间倒序。现有人民币元字段经十进制转换输出分，v1 输入的 `price_fen` 先解析为整数。补导较早样本只增加历史。v1 从观察与批次联表查询，`run_id` 存在时按批次隔离，跨批次历史通过 `dataset` 隔离，默认 `market`。已有原型商品汇总也要按数据分区查询，避免演示样本改变真实商品汇总。

```python
from decimal import Decimal


def legacy_price_to_fen(price: float | None) -> int | None:
    if price is None:
        return None
    return int((Decimal(str(price)) * 100).quantize(Decimal("1")))
```

- [ ] **接通样本页面。** 在现有 `ModelsAndCollectionView.vue` 接入 CSV／JSON 上传、任务进度、列表、原链接和商品历史。沿用 Vite 的 `/api` 代理、现有请求函数和指标组件。在 `requestJson` 解析错误时，用 `payload.error` 支持 v1 错误体，保留现有 `payload.detail` 处理。各切片将对应前端调用切到 v1。

```ts
function requestV1<T>(path: string, init?: RequestInit): Promise<T> {
  return requestJson<T>(`/api/v1${path}`, init)
}
```

- [ ] **绿灯和提交。** 重跑导入用例与原型工单 01。用 JSON 重导相同观察，历史条数不增加。浏览器打开样本详情可同时验证未知、零值和原链接。前端通过后提交 `feat: import and inspect product observations`。

### Task 2: 管理监控模型，固定批次证据

**工单和依赖：** 02，依赖 01。  
**Files:** 修改 `backend/app/db.py`、`backend/app/schemas.py`、`backend/app/routers/models.py`、`backend/app/routers/opportunities.py`、`backend/app/services/matching_service.py`、`backend/app/services/ingestion_service.py`、`frontend/src/views/ModelsAndCollectionView.vue`、`frontend/src/api/client.ts`、`backend/tests/test_api_v1.py`。  
**Interfaces:** `GET/POST /api/v1/models`、`PATCH /api/v1/models/{model_id}`、`GET /api/v1/opportunities/{model_id}/evidence?run_id=…` → `{"items": [...], "next_cursor": null}`。生成和排名可从同一批次读取归类好的观察。

- [ ] **写入归类用例。** 创建模型「Alpha」和「Alpha Mini」，共用监控词「推理 API」，分别导入标题含 Alpha、Alpha Mini 和仅含「推理 API」的三条记录。对于 Alpha 的证据只接受第一条。修改 Alpha 的名称后，旧批次仍指向同一条商品。

```python
def test_v1_evidence_uses_model_alias_and_keeps_batch_membership(client):
    def create(name):
        return client.post("/api/v1/models", json={
            "name": name, "category": "llm", "keywords": ["推理 API"], "monitoring_enabled": True,
        }).json()["id"]

    alpha = create("Alpha")
    create("Alpha Mini")
    data = (
        "item_id,title,listing_url\n"
        "one,Alpha 接口,https://www.goofish.com/item?id=one\n"
        "two,Alpha Mini 接口,https://www.goofish.com/item?id=two\n"
        "three,推理 API,https://www.goofish.com/item?id=three\n"
    ).encode()
    job = await_job(client, client.post(
        "/api/v1/imports", files={"file": ("alpha.csv", data, "text/csv")},
        data={"dataset": "demo", "source_name": "pytest", "observed_at": "2026-11-01T01:00:00Z"},
    ))
    path = f"/api/v1/opportunities/{alpha}/evidence"
    params = {"run_id": job["result"]["run_id"]}
    assert [r["item_id"] for r in client.get(path, params=params).json()["items"]] == ["one"]
    assert client.patch(f"/api/v1/models/{alpha}", json={"name": "Renamed"}).status_code == 200
    assert [r["item_id"] for r in client.get(path, params=params).json()["items"]] == ["one"]
```

- [ ] **红灯。** `.\.venv\Scripts\python.exe -m pytest backend/tests/test_api_v1.py -k evidence_uses -v`。预期目录路由或批次归类缺失。
- [ ] **拆清监控词和模型识别。** 新增 `monitoring_enabled`，迁移旧模型时保留原接入状态。新模型默认停用监控和未接入。名称与别名统一做 NFKC、大小写折叠、空白收敛，启用监控至少有一个词。搜索词只参与采样。匹配标题时对重叠命中取更长词，分开的两个名称可分别命中。入队时保存目录快照，批次提交时使用如下关系固定证据，再用稳定的观察 ID 分页。

```sql
CREATE TABLE IF NOT EXISTS run_model_observations (
    run_id INTEGER NOT NULL REFERENCES collection_runs(id),
    model_id INTEGER NOT NULL REFERENCES monitored_models(id),
    observation_id INTEGER NOT NULL REFERENCES product_observations(id),
    PRIMARY KEY (run_id, model_id, observation_id)
);
```

- [ ] **接通模型设置。** 目录表显示分类、接入状态和是否监控。编辑表单可填别名与监控词，保存后显示模型对应样本，再用不同模型共享搜索词检查证据未串。
- [ ] **绿灯和提交。** 重跑归类用例与原型工单 02。检查旧批次改名后证据不变。提交 `feat: configure monitored models and pin evidence`。

### Task 3: 机会榜和观察区

**工单和依赖：** 03，依赖 02。  
**Files:** 修改 `backend/app/services/ranking_service.py`、`backend/app/services/ingestion_service.py`、`backend/app/routers/opportunities.py`、`backend/app/schemas.py`、`frontend/src/api/client.ts`、`frontend/src/App.vue`、`backend/tests/test_api_v1.py`；新增或接通 `frontend/src/views/OpportunityBoardView.vue`。  
**Interfaces:** `GET /api/v1/opportunities?dataset=market|demo` → `{run, latest_attempt, data_status, ranked, watching}`。证据抽屉调用 Task 2 的固定批次接口。

- [ ] **写入排序和来源用例。** 复用 Task 1 的导入测试入口。两组样本分别带来 1 个和 2 个不同卖家，第二组想要更多。第三个模型不足 3 条有效样本。断言上榜排序、观察原因、有效样本数和市场空榜。

```python
def test_v1_ranking_is_competition_first_and_demo_is_separate(client):
    for name in ("Alpha", "Beta", "Gamma"):
        assert client.post("/api/v1/models", json={
            "name": name, "category": "llm", "keywords": [name], "monitoring_enabled": True,
            "integration_status": "connected" if name == "Beta" else "not_connected",
        }).status_code == 201

    rows = [
        ("Alpha", "1", 2), ("Alpha", "1", 2), ("Alpha", "1", 1),
        ("Beta", "2", 60), ("Beta", "3", 40), ("Beta", "3", 20),
        ("Gamma", "4", 19),
    ]
    csv = "item_id,title,listing_url,seller_id,want_count\n"
    for index, (model, seller, wants) in enumerate(rows):
        csv += f"{index},{model} 接口,https://www.goofish.com/item?id={index},{seller},{wants}\n"
    await_job(client, client.post(
        "/api/v1/imports", files={"file": ("ranking.csv", csv.encode(), "text/csv")},
        data={"dataset": "demo", "source_name": "pytest", "observed_at": "2026-11-02T01:00:00Z",
              "covered_keywords": '["Alpha","Beta","Gamma"]', "coverage_complete": "true"},
    ))
    board = client.get("/api/v1/opportunities", params={"dataset": "demo"}).json()
    assert [entry["name"] for entry in board["ranked"]] == ["Alpha", "Beta"]
    assert board["watching"][0]["reason_codes"] == ["insufficient_samples"]
    assert client.get("/api/v1/opportunities").json()["data_status"] == "empty"
```

- [ ] **红灯。** `.\.venv\Scripts\python.exe -m pytest backend/tests/test_api_v1.py -k ranking_is -v`。预期 v1 榜单缺失或混合数据。
- [ ] **调整选批次、计算和 UI。** import 的 `covered_keywords` 使用 JSON 字符串数组，`coverage_complete` 默认 false。仅完整成功批次可参与榜单，按 `observed_at`、批次 ID 稳定选最新。失败或部分结果保留上次完整批次。按以下规则改造现有排序，补充后端原因码、价格范围和最近尝试状态。榜单页展示数据来源、采样时间、状态、排序区和观察区。证据抽屉传当前响应中的 `run.id`。

```python
def competition_key(entry):
    return (entry.seller_count, -entry.mean_want_count, entry.name.casefold(), entry.model_id)


def qualifies(valid_sample_count: int, want_total: int | None) -> bool:
    return valid_sample_count >= 3 and want_total is not None and want_total >= 5
```

- [ ] **绿灯和提交。** 重跑榜单用例，另加成功后导入更早完整批次、再导入新部分批次的场景，确认榜单批次 ID 不变且显示旧证据。前端构建后提交 `feat: rank model opportunities with reproducible evidence`。

### Task 4: 定时采集与恢复

**工单和依赖：** 04，依赖 02。  
**Files:** 修改 `backend/app/main.py`、`backend/app/db.py`、`backend/app/routers/collections.py`、`backend/app/services/jobs_service.py`、`backend/app/services/scheduler_service.py`、`backend/app/adapters/collector_base.py`、`backend/app/adapters/offline_adapter.py`、`frontend/src/views/ModelsAndCollectionView.vue`、`backend/tests/test_api_v1.py`。  
**Interfaces:** `GET /api/v1/capture-sources`、`GET/PUT /api/v1/capture-schedule`、`POST /api/v1/capture-runs` → `202`，轮询 Task 1 的任务。内部提供 `enqueue_capture(db_path: Path, *, source_id: str, trigger: str, scheduled_day: str | None = None, idempotency_key: str | None = None) -> str`。适配器结果至少包含 `samples`、`covered_keywords`、`failed_keywords` 和 `observed_at`。

- [ ] **写入定时契约。** 在现有 `test_ticket_04_schedule_idempotency_and_failure_fallback` 保留人为控制时间的测试。增加下面的路由用例。演示来源 ID `offline-day1` 绑定现有首日 fixture。

```python
def test_v1_manual_capture_and_schedule_share_source(client):
    source = "offline-day1"
    model = client.post("/api/v1/models", json={
        "name": "Seedance", "category": "video_generation",
        "monitoring_enabled": True, "keywords": ["Seedance"],
    })
    assert model.status_code == 201
    response = client.put("/api/v1/capture-schedule", json={
        "enabled": True, "source_id": source, "timezone": "Asia/Shanghai", "local_time": "09:00",
    })
    assert response.status_code == 200
    assert response.json()["next_run_at"] is not None
    job = await_job(client, client.post("/api/v1/capture-runs", json={"source_id": source}))
    assert job["result"]["run_id"]
    response = client.get("/api/v1/capture-runs", params={"dataset": "demo"})
    assert response.json()["items"][0]["id"] == job["result"]["run_id"]
```

- [ ] **红灯。** `.\.venv\Scripts\python.exe -m pytest backend/tests/test_api_v1.py -k manual_capture -v`。预期 v1 计划或采集接口缺失。
- [ ] **统一入队。** 手动按钮和定时循环调用 `enqueue_capture`，按单一 SQLite 事务查同源活动任务并插入。计划按本地日去重，配置时校验 IANA 时区和 HH:mm。轮询循环负责计算是否到期，实际 I/O 在工作线程执行，任务状态仍由 SQLite 保存。

```sql
CREATE TABLE IF NOT EXISTS scheduled_capture_days (
    local_day TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id)
);
```

- [ ] **补齐失败和重启处理。** 进程启动时将遗留的 `running` 任务标为 `failed`，错误码为 `interrupted`，保留已 `queued` 的任务。失败关键词进入批次结果，采集失败或部分覆盖不发布完整批次。计算每个数据集最近一次应运行的时间，成功采样时间更早时返回过期状态。页面显示最近成功和最近失败的时间，演示源单独标记。按固定时钟验证同日多次 tick 只创建一个任务，第二日可创建，数据源失败后上一完整批次仍可见。
- [ ] **绿灯和提交。** 重跑新旧定时用例。界面完成手动触发、查看失败、恢复后的状态变化。提交 `feat: schedule model capture and preserve last good batch`。

### Task 5: 按交付事实生成并版本化草稿

**工单和依赖：** 05，依赖 02。  
**Files:** 修改 `backend/app/db.py`、`backend/app/schemas.py`、`backend/app/routers/models.py`、`backend/app/routers/drafts.py`、`backend/app/services/draft_service.py`、`backend/app/services/jobs_service.py`、`backend/app/adapters/copywriter_base.py`、`backend/app/adapters/openai_copywriter.py`、`frontend/src/views/ModelsAndCollectionView.vue`、`frontend/src/api/client.ts`、`backend/tests/test_api_v1.py`；新增或接通 `frontend/src/views/DraftsAndTestsView.vue`。  
**Interfaces:** `GET/PUT /api/v1/models/{id}/offer`，`GET/POST /api/v1/models/{id}/drafts`，`GET /api/v1/drafts/{id}` 和 `POST /api/v1/drafts/{id}/revisions`。保存和生成返回具体 `revision_id`，由 Task 6 引用。AI 注入继续使用 `CopywriterAdapter.generate(payload: DraftGenerationInput) -> GeneratedDraftResult`。

- [ ] **写入条件、版本和重试用例。** 完整交付方案用本地模板生成。未接入与字段缺失拒绝入队。编辑后旧修订可读，继续从旧底稿保存返回冲突。

```python
def create_draft_revision(client) -> tuple[str, str]:
    model_id = client.post("/api/v1/models", json={
        "name": "Alpha", "category": "llm", "integration_status": "connected",
    }).json()["id"]
    model_root = f"/api/v1/models/{model_id}"
    offer = client.put(f"{model_root}/offer", json={
        "capabilities": ["文本生成"], "price_fen": 2900, "billing_unit": "每份",
        "delivery_method": "下单后人工交付", "usage_limits": "每日 10 次",
        "after_sales": "提供连接帮助", "publication_requirements_confirmed": True,
    }).json()
    job = await_job(client, client.post(f"{model_root}/drafts", json={
        "offer_revision_id": offer["offer_revision_id"], "angle": "新手配置",
    }))
    return job["result"]["draft_id"], job["result"]["revision_id"]


def test_v1_draft_retains_old_revision(client):
    draft_id, base = create_draft_revision(client)
    path = f"/api/v1/drafts/{draft_id}"
    before = client.get(path, params={"revision_id": base}).json()
    edited = {"base_revision_id": base, "title": "Alpha 接入说明",
              "description": "按交付方案提供连接帮助", "selling_points": ["连接帮助"]}
    assert client.post(f"{path}/revisions", json=edited).status_code == 201
    assert client.get(path, params={"revision_id": base}).json() == before
    assert client.post(f"{path}/revisions", json=edited).status_code == 409
```

- [ ] **红灯。** `.\.venv\Scripts\python.exe -m pytest backend/tests/test_api_v1.py -k draft_retains -v`。预期交付方案路由缺失或旧草稿被覆盖。
- [ ] **加入交付方案版本和草稿修订。** 向数据库添加不可变的 `model_offer_revisions` 和 `listing_draft_revisions`。迁移现有草稿时，把当前已知内容作为一条修订保存。无法由现有记录确定的历史内容保留未知。创建新草稿时固定当前交付方案与选填证据批次。在进行远程生成前和写入草稿前分别核对交付方案版本和接入状态。使用 SQLite 写事务校验最新修订 ID 并插入新行。当前原型的覆盖式编辑走同一修订存储，保留旧版本。

```python
def render_delivery_facts(offer) -> str:
    return "\n".join([
        "支持功能：" + "、".join(offer.capabilities),
        f"售价：¥{offer.price_fen // 100}.{offer.price_fen % 100:02d}（{offer.billing_unit}）",
        f"交付方式：{offer.delivery_method}",
        f"使用限制：{offer.usage_limits}",
        f"售后：{offer.after_sales}",
    ])
```

- [ ] **接通编辑器和模板回退。** 在线 AI 只输出标题和卖点建议。报价和交付承诺由上述交付事实段落组装。对商品承诺或发布条件不实的内容返回明确待修改项，营销表达保留人工审核。AI 未配置时用现有本地模板。工作台显示初始草稿和可复制的已保存版本。
- [ ] **绿灯和提交。** 重跑草稿版本用例。用固定 AI 响应检查竞品价格不会变成我方售价，更新交付方案后旧生成任务返回冲突。提交 `feat: generate and version factual listing drafts`。

### Task 6: 登记上架、录入并比较 7 天测款

**工单和依赖：** 06，依赖 05。  
**Files:** 修改 `backend/app/db.py`、`backend/app/schemas.py`、`backend/app/routers/listings.py`、`backend/app/services/test_metrics_service.py`、`frontend/src/views/DraftsAndTestsView.vue`、`frontend/src/api/client.ts`、`backend/tests/test_api_v1.py`；新增或更新 `start-windows.ps1`、`README.md`。  
**Interfaces:** `GET/POST /api/v1/publications`，`GET /api/v1/publications/{id}/daily-results`，`PUT /api/v1/publications/{id}/daily-results/{date}`，`GET /api/v1/traffic-comparison?publication_id=A&publication_id=B` → `{"items": [...]}`。发布记录保存草稿修订和当时时区。

- [ ] **写入七天窗口用例。** 复用 Task 5 的 `create_draft_revision(client) -> tuple[str, str]`。用现有本地设置的默认时区 `Asia/Shanghai` 验证两个上架链接可从不同日期开始比较。用例不依赖 Task 4 的新路由。重点覆盖 0、未知、第 7 天和第 8 天。

```python
def test_v1_comparison_counts_only_first_seven_local_days(client):
    _, revision = create_draft_revision(client)
    record = client.post("/api/v1/publications", json={
        "draft_revision_id": revision, "listing_url": "https://www.goofish.com/item?id=623845",
        "published_at": "2026-11-01T23:30:00Z",
    }).json()
    publication_id = record["id"]
    for day, count in [(2, 0), (8, 4), (9, 8)]:
        response = client.put(
            f"/api/v1/publications/{publication_id}/daily-results/2026-11-0{day}",
            json={"views": None, "wants": None, "new_qualified_buyers": count},
        )
        assert response.status_code == 200, response.text
    alternate = client.post("/api/v1/publications", json={
        "draft_revision_id": revision, "listing_url": "https://www.goofish.com/item?id=623846",
        "published_at": "2026-11-03T23:30:00Z",
    }).json()["id"]
    params = [("publication_id", publication_id), ("publication_id", alternate)]
    data = client.get("/api/v1/traffic-comparison", params=params).json()
    rows = {item["publication_id"]: item for item in data["items"]}
    row = rows[publication_id]
    assert row["window_start_date"] == "2026-11-02"
    assert row["window_end_date"] == "2026-11-08"
    assert row["qualified_inquiries"] == 4
    assert row["inquiry_days_observed"] == 2
    assert rows[alternate]["window_start_date"] == "2026-11-04"
    assert rows[alternate]["qualified_inquiries"] is None
```

- [ ] **红灯。** `.\.venv\Scripts\python.exe -m pytest backend/tests/test_api_v1.py -k first_seven -v`。预期发布接口或当地日期窗口缺失。
- [ ] **固定上架版本和日期。** 解析闲鱼商品详情链接的商品标识，同一标识只登记一次。旧上架记录继续可读。无法从历史记录确认完整草稿修订时保留原标题、版本标签与链接，显示历史快照有限，不用当前草稿覆盖它。新记录要求有效的草稿修订 ID，保存 UTC 发布时间和登记时的 IANA 时区。日记录按 `(publication_id, date)` 替换，允许录入第 8 天以后记录，首周计算只取窗口内记录。

```python
from datetime import timedelta
from zoneinfo import ZoneInfo


def first_week(published_at, timezone_name, daily_rows):
    start = published_at.astimezone(ZoneInfo(timezone_name)).date()
    end = start + timedelta(days=6)
    rows = sorted((r for r in daily_rows if start <= r.date <= end), key=lambda r: r.date)
    inquiry_counts = [r.new_qualified_buyers for r in rows if r.new_qualified_buyers is not None]
    return {
        "window_start_date": start, "window_end_date": end,
        "qualified_inquiries": sum(inquiry_counts) if inquiry_counts else None,
        "inquiry_days_observed": len(inquiry_counts),
        "latest_views": next((r.views for r in reversed(rows) if r.views is not None), None),
        "latest_wants": next((r.wants for r in reversed(rows) if r.wants is not None), None),
    }
```

- [ ] **接通登记、日记录和比较。** 工作台可选择指定草稿修订并登记实际链接，输入仅记录当天首次有效咨询的买家数。比较表显示已过去天数与咨询记录覆盖，累计浏览量与想要数用窗口末次填写值。
- [ ] **交付 Windows 入口。** 在 `start-windows.ps1` 从脚本目录启动已构建的工作台，使用本地虚拟环境。README 给出初次安装、构建和启动命令。用户访问 `http://127.0.0.1:8000`。

```powershell
$repoRoot = $PSScriptRoot
Push-Location -LiteralPath $repoRoot
try {
    & ".\.venv\Scripts\python.exe" -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
```

- [ ] **绿灯和提交。** 重跑比较用例、重启持久化用例及全部后端测试。前端构建后走一次「导入 → 榜单证据 → 草稿修订 → 手动登记 → 测款比较」，重启后确认相同数据仍可见。提交 `feat: compare published listings and ship Windows workbench`。

### Task 7: 接入授权数据源并做真实日采集验收

**工单和依赖：** 07，依赖 04。目前本地工单为 `needs-info`。启动前记录被授权的数据来源、允许用途、可用字段和访问方式。  
**Files:** 确认 HTTPS 数据源可提供约定协议后，新增 `backend/app/adapters/authorized_feed_adapter.py`、`backend/tests/test_authorized_feed_adapter.py`、`.scratch/v1-fishcompass/acceptance-live-data.md`；修改 `backend/app/config.py`、`backend/app/services/scheduler_service.py`、`README.md`。  
**Interfaces:** 接入方能提供后，用经过授权的 HTTPS feed，接收监控词数组，返回采样时间、成功覆盖的词、失败词和商品观察。适配器输出 Task 4 的采集结果，生产来源 `dataset=market`。配置留在本机环境变量中。若授权来源的协议不同，先将实际协议对照到这些字段并记录在工单 07。

- [ ] **确认授权和字段。** 至少验证商品标识、链接、标价、需求信号、覆盖词和采样时间。接口返回字段缺失时仍用 `null`。采集权限不足、返回数据不符合使用范围或数据用途未确认时，保留工单 `needs-info`，工作台仍可从已许可文件导入和运行演示。
- [ ] **写入适配器契约。** 使用 `httpx.MockTransport` 验证请求和字段映射。错误响应标为失败，覆盖不全进入部分批次。

```python
import httpx

from app.adapters.authorized_feed_adapter import AuthorizedFeedCollector


def test_authorized_feed_preserves_zero_and_reports_coverage():
    def reply(request):
        assert request.url.scheme == "https"
        assert request.method == "POST"
        return httpx.Response(200, json={
            "observed_at": "2026-11-01T01:00:00Z",
            "covered_keywords": ["Alpha"], "failed_keywords": ["Beta"],
            "observations": [{
                "item_id": "88", "title": "Alpha", "listing_url": "https://www.goofish.com/item?id=88",
                "seller_id": "seller-one", "price_fen": 2900, "want_count": 0, "view_count": None,
            }],
        })

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        adapter = AuthorizedFeedCollector(client, "https://feed.example.com/observations")
        result = adapter.collect(keywords=["Alpha", "Beta"])
    assert result.samples[0].want_count == 0
    assert result.samples[0].view_count is None
    assert result.covered_keywords == ["Alpha"]
    assert result.failed_keywords == ["Beta"]
```

- [ ] **红灯并实现接入。** `.\.venv\Scripts\python.exe -m pytest backend/tests/test_authorized_feed_adapter.py -v`。预期适配器缺失。对约定 HTTPS feed 发送 `POST` 和 JSON `{"keywords": ["Alpha", "Beta"]}`。将 HTTP 客户端作为依赖传入，配置访问凭据和 10 秒超时。显式解析状态、响应行和关键词覆盖，复用导入标准化规则。只在所需配置存在且通过校验时注册正式数据源。运行状态、日志和 HTTP 响应不暴露密钥。
- [ ] **绿灯并完成两次日采集。** 重跑适配器用例。在正式工作台配置一个大模型词和一个视频生成词。用同一计划连续完成两次日采集，在验收文档记录时间、来源、批次 ID、两类关键词覆盖、商品数量、抽查的原链接与字段结论。部分、模拟或人工触发的数据标明来源，不能计作已通过两次真实日采集。
- [ ] **提交。** 两次真实日采集和抽查通过后，提交 `feat: connect authorized market data feed` 并记录该工单完成。数据权限或覆盖仍无法确认时，记录具体待补证据。

## 发布验收

- 工单 01–06 覆盖本地工作台的可用流程。执行计划时以 API 契约测试、前端构建和一次 Windows 浏览器演示作为本地验收。启动后运行 `Invoke-RestMethod http://127.0.0.1:8000/api/health`，预期返回 `status: ok`。
- 工单 07 单独验收正式数据来源。只有真实来源的两次计划采集与抽查均通过，才能把自动采集标记为真实可用。
