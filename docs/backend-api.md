# FishCompass v1 后端接口设计

FishCompass 是 Windows 上单人使用的工作台。Vue 前端需要完成三件事：看模型机会和商品证据、为可交付模型准备上架草稿、比较已上架商品带来的有效咨询。手动采集和定时采集共用后端入口。业务用语见 [选品与测款领域](../CONTEXT.md) 和 [统一术语表](../UBIQUITOUS_LANGUAGE.md)。

## 1. 三套接口方案

### A. 按运营动作提供接口

前端通过 `POST /capture-runs` 发起采集，轮询任务后用 `GET /opportunities` 读取整张榜单。运营者选择模型后用 `POST /models/{id}/drafts` 生成草稿，手动上架后再调用 `POST /publications`。后端负责选取完整批次、计算机会、检查草稿条件和汇总测款指标。常用流程的调用少，涉及页面的数据结构会随运营需求调整。

### B. 按业务资源提供接口

前端先用 `GET /capture-runs?status=succeeded` 找可用批次，再分别读取 `/capture-runs/{id}/opportunities` 和 `/capture-runs/{id}/observations`。草稿修订、上架记录和日记录各有稳定的资源地址，适合历史回查和以后接入其他客户端。首页需要协调多个请求，不过服务端仍可集中实现排序和测款规则。

### C. 使用通用命令和查询

调用者向 `POST /commands` 提交 `RequestCapture` 或 `RequestDraft`，向 `POST /queries` 提交 `ListOpportunities` 或 `CompareTrials`，通过 `GET /jobs/{id}` 轮询。统一的命令结构适合共享重试和任务逻辑。常用操作变多时，调用者要额外了解命令名称及其输入输出，接口日志和文档也要再展开一层。

**推荐 A 为主。** 用一条接口读取榜单和运行状态，避免两个请求看到不同批次。借用 B 的批次和草稿版本标识，让证据与已发布内容可回查。借用 C 的统一任务状态和写入幂等，让采集、导入和生成草稿共用轮询及重试约定。

## 2. HTTP 契约

FastAPI 运行于本机回环地址。前端使用同源代理，SQLite 保存工作台状态。以下路径均以 `/api/v1` 开头。

### 模型与采集设置

| 方法和路径 | 请求与结果 |
| --- | --- |
| `GET /models` | 返回模型目录及当前交付方案是否完整。 |
| `POST /models` | 用 `name`、`category` 创建模型，接受 `aliases`、`keywords`、`monitoring_enabled`、`integration_status`。返回 `201` 和模型。 |
| `PATCH /models/{model_id}` | 修改名称、别名、监控词或状态。返回更新后的模型。 |
| `GET /models/{model_id}/offer` | 返回当前交付方案，未填写时返回 `offer: null`。 |
| `PUT /models/{model_id}/offer` | 保存实际功能、售价、计费单位、交付方式、限制、售后约定及运营者的发布条件确认。返回新的 `offer_revision_id`。 |
| `GET /capture-sources` | 返回本机已配置的数据源、`dataset`、是否可运行及不可用原因。 |
| `GET /capture-schedule` / `PUT /capture-schedule` | 读取或设置 `enabled`、`source_id`、IANA `timezone`、每日 `local_time`（HH:mm）。返回配置和 `next_run_at`。 |

模型分类为 `llm` 或 `video_generation`，接入状态为 `connected` 或 `not_connected`。新建默认未接入且停用监控，运营者确认搜索词后再启用。不同模型不能共享归一化后完全相同的名称或别名，可以共用监控词。交付方案的关键字段为 `capabilities[]`、`price_fen`、`billing_unit`、`delivery_method`、`usage_limits`、`after_sales`、`publication_requirements_confirmed`。运营者确认自己具备类目发布和转售条件。

### 采集、导入和机会榜

| 方法和路径 | 请求与结果 |
| --- | --- |
| `POST /capture-runs` | 用 `source_id` 触发一次采集，返回 `202` 和 `job_id`。定时器调用同一个后端方法。 |
| `POST /imports` | 用 multipart 上传 `file`（CSV／JSON），附 `dataset`、`source_name`、`observed_at`、`covered_keywords`、`coverage_complete`。返回 `202` 和 `job_id`。 |
| `GET /jobs/{job_id}` | 读取导入、采集和生成草稿的进度及结果。 |
| `GET /capture-runs?dataset=market` | 按采样时间倒序查看历史批次，返回 `id`、来源、采样时间、覆盖范围、有效状态和观察数。 |
| `GET /observations?run_id=…&item_id=…` | 指定批次查看观察列表，或指定商品标识查看其跨批次历史。至少提供一个筛选条件。 |
| `GET /opportunities?dataset=market` | 返回当前证据批次 `run`、最后一次尝试 `latest_attempt`、数据状态 `data_status`、`ranked` 和 `watching`。 |
| `GET /opportunities/{model_id}/evidence?run_id=…` | 返回指定批次认定的竞品样本。分页使用 `limit`、`cursor` 和响应的 `next_cursor`。 |

**商品观察。** CSV 使用 UTF-8 且首行为表头，JSON 为对象数组。每行包含 `item_id`、`title`、`listing_url`，并可提供 `seller_id`、`price_fen`、`want_count`、`view_count`、`description`、`cover_url` 和 `observed_at`。未能确认的可选字段填空或 `null`。每条记录继承批次的来源和采样时间，来源有行级观察时间时一并保留。找不到真实想要人数时保留未知。榜单中的标价来自样本，单位为人民币分。

**批次覆盖。** 入队时固定监控词和模型识别规则。只有所有启用的监控词成功采集，批次才具备完整覆盖。导入文件由运营者提供覆盖范围，默认作为部分样本保存。只有明确确认完整覆盖并列齐启用词时，才可更新榜单。演示和市场分开计算。完成较早时期的补导不会覆盖较新观察期的榜单，成功批次按采样时间选取。失败或部分批次都保留最近完整结果。

**商品识别与去重。** 按闲鱼商品标识识别同一商品。一条商品跨关键词出现时，同一批次每个商品保留一条观察，优先保留详情来源，再比较观察时间，关键字段缺失时保留未知。同一商品明确提到多个模型时，可分别成为这些模型的证据。匹配标题中的名称和别名，对重叠命中优先取更长的名称。仅命中搜索词的商品不会自动归到该模型。模型改名后，原批次继续使用采集时的匹配结果。

**榜单。** 每项返回 `model_id`、`name`、`category`、`integration_status`、`sample_item_count`、`valid_sample_count`、`seller_count`、`want_total`、`mean_want_count`、`price_range_fen`、`reason_codes[]`。有效样本要求卖家标识和想要人数都有值。首版门槛为至少 3 条有效样本且想要人数合计至少 5。卖家数统计全部样本中已知的不同卖家。正式排名按卖家数升序、有效样本平均想要人数降序，再按模型名和标识稳定排序。观察区使用 `no_batch`、`no_match`、`insufficient_samples` 或 `low_demand` 说明原因。当前接入状态只影响后续操作。样本价格范围使用已知参考标价，无已知价时返回 `null`。

**运行状态。** `data_status` 取 `current`、`stale` 或 `empty`。最近一次尝试失败或覆盖不全时，已有榜单标记为 `stale`。启用每日计划时，最新完整批次早于最近一个应执行的时间点也标为 `stale`。前端按榜单返回的 `run.id` 查询详情，期间新批次完成也能打开同一份证据。

### 草稿、上架记录和测款

| 方法和路径 | 请求与结果 |
| --- | --- |
| `GET /models/{model_id}/drafts` | 列出该模型的草稿及其最新版本。 |
| `POST /models/{model_id}/drafts` | 用 `offer_revision_id`、选填 `evidence_run_id` 和 `angle` 调用闲鱼写稿 Agent 生成标题、营销正文+交付事实区、卖点和首图建议，返回 `202` 和 `job_id`。 |
| `POST /models/{model_id}/strategy-recommendations` | 结合最新（或指定）同行市场证据、已确认交付方案、7 天测款反馈与 Playbook，输出高热搜索词、同行定位及 3~4 个闲鱼流量与写稿方向。 |
| `GET/POST/DELETE /models/{model_id}/playbook` | 读取、新增或删除该模型（及全局）的 Agent 进化经验规则。 |
| `POST /models/{model_id}/playbook/evolve` | 基于同行证据与历史 7 天测款表现提炼并去重沉淀新规则到 `agent_playbooks`，持续提升后续写稿效果。 |
| `POST /opportunity-discovery/rewrite-similar` | 拆解任意爆款闲鱼文案的痛点钩子、关键词布局与转化结构，剔除风险词并按运营者需求生成同款合规文案与首图建议。 |
| `POST /opportunity-discovery/save-draft` | 将改写后的同款文案保存到指定模型的不可变草稿箱（`listing_drafts` + `listing_draft_revisions`），交付方案齐全时自动绑定并锁定事实区。 |
| `GET /drafts/{draft_id}` | 返回草稿及其版本列表。可用 `revision_id` 读取一次旧版本。 |
| `POST /drafts/{draft_id}/revisions` | 提交 `base_revision_id`、`title`、`description`、`selling_points[]`。返回 `201` 和创建的完整版本。 |
| `GET /publications` / `POST /publications` | 列出上架记录，或根据 `draft_revision_id`、`listing_url`、`published_at` 登记运营者实际已手动上架的商品。新增返回 `201`。 |
| `GET /publications/{publication_id}/daily-results` | 返回上架日期、用于计算的时区和已保存的测款日记录。 |
| `PUT /publications/{publication_id}/daily-results/{date}` | 创建或替换该日期的记录。字段为 `views`、`wants`、`new_qualified_buyers`，可分别为空或非负整数。 |
| `GET /traffic-comparison?publication_id=A&publication_id=B` | 比较不同链接各自上架的前 7 个自然日，返回逐条结果及覆盖天数。 |

**生成。** 后端检查模型可交付、交付方案完整、运营者已确认发布条件。AI 提供标题和营销表达的建议，详情里价格、功能、交付和售后区块由确认过的交付方案填写。选择同行证据时要能回查市场批次里的相应模型。生成期间交付方案有变更或模型已断开，任务返回错误，运营者可用最新信息重试。多个草稿可以引用同一交付方案版本，方便测试不同卖点。已保存版本保持稳定，重复编辑保存新版本。若编辑基于过期版本，返回 `409`。

**登记。** 工作台只登记运营者提供的已发布商品链接，与所选草稿版本绑定。按从链接解析的闲鱼商品标识去重，无法解析时提示填写能识别出商品标识的详情链接。登记时保存 `published_at` 和当时的 IANA 业务时区，确保更改工作台时区后仍按原来的日期窗口比较。

**统计。** 上架当天为第 1 天，后续 6 个自然日纳入比较。运营者只填写同一链接当天首次产生有效咨询的买家数，跨天重复回访不重计，工作台无需保存买家身份。响应包含 `window_start_date`、`window_end_date`、`qualified_inquiries`、`inquiry_days_observed`、`days_elapsed`、`latest_views` 和 `latest_wants`。有效咨询按日求和。浏览和想要是累计观察值，取窗口内最近一次已填写值。空缺保留为未知，显示已覆盖天数。完全未记录有效咨询时，`qualified_inquiries` 为 `null`。工作台凭汇总值和覆盖天数帮助运营者作判断。

## 3. 调用约定与示例

- JSON 使用 `snake_case`，内部 ID 为字符串。时间戳用含时区的 RFC 3339 表示，响应统一为 UTC。测款日期使用对应上架记录的本地日期。计数和金额使用整数。
- 导入、手动采集、草稿生成、草稿保存和上架登记接受 `Idempotency-Key`。同一路径、同一键和相同内容返回原结果。同一键的内容不同时返回 `409`。日记录以链接与日期定位，重复提交同一内容结果相同。
- 任务状态为 `queued`、`running`、`succeeded` 或 `failed`。成功时返回 `result.run_id` 或 `result.draft_id` 与 `result.revision_id`，失败时返回结构化错误。一个计划的每个当地日最多创建一次自动采集，正在执行时复用同源采集任务。重启后继续待运行任务，未完成的运行标为 `interrupted`，不会替换榜单。应用运行期间触发定时任务。
- 通用错误格式为 `{"error":{"code":"…","message":"…","fields":{}}}`。典型状态包括 `404` 资源或指定批次不存在，`409` 键冲突、草稿版本过期、模型不可交付，`422` 格式或字段错误，`503` 外部来源暂时不可用。采集状态、错误和响应均不携带数据源凭据或模型密钥。

**从采集到看证据**

1. `POST /capture-runs`，请求 `{"source_id":"local-market"}`，收到 `202 {"job_id":"job-01"}`。
2. `GET /jobs/job-01` 返回成功，结果为 `{"run_id":"run-01"}`。
3. `GET /opportunities?dataset=market` 返回当前榜单和对应批次。选中 `model-01` 后，带榜单返回的批次 ID 调用 `GET /opportunities/model-01/evidence?run_id=run-01`。

**从手动上架到测款**

1. 生成草稿并保存版本 `rev-03`，运营者在闲鱼 App 手动发布。
2. `POST /publications` 提交线上商品详情链接、实际发布时间和 `draft_revision_id: "rev-03"`，得到 `pub-01`。
3. 调用 `PUT /publications/pub-01/daily-results/{date}`，请求 `{"views":74,"wants":null,"new_qualified_buyers":3}`。比较两条商品时，请求中分别传入两个 `publication_id`。

## 4. 模块接口和验收入口

| 模块 | 模块对调用者提供什么 | 模块内集中完成的工作 |
| --- | --- | --- |
| 样本采集 | 启动采集、导入文件、读取任务状态 | 计划调度、来源选择、标准化、去重、完成批次发布。采集数据接缝由离线源与授权来源复用，导入走同一批次写入逻辑。 |
| 机会分析 | 读机会榜、按批次查模型证据 | 选择当前完整批次、归类、统计、排序和覆盖判断。 |
| 草稿管理 | 生成、查看及保存草稿版本 | 检查交付条件、准备 AI 输入、用交付事实组装内容及保存版本。AI 调用可替换为固定响应。 |
| 测款 | 登记上架、填写日记录、比较结果 | 按商品标识去重、固定草稿版本和时区、计算七天窗口。 |

SQLite 由后端模块直接使用。HTTP 路由负责接收输入和返回结果，业务规则留在对应模块。可通过 HTTP 和临时 SQLite 验收用户可见行为，排行和测款计算都由服务端统一完成。

- 模拟源产生完整、部分和失败批次。验证榜单只切换到更新的完整批次，旧证据仍可按批次回查。
- 用相同商品跨关键词、不同卖家、缺失值和真实零值验证归类和排名。用同一个键重复提交导入，确认观察计数稳定。
- 用固定 AI 响应生成草稿，更新一次后核对已登记商品仍引用旧版本。验证交付信息缺失和未接入模型的错误。
- 使用两个不同的上架日期验证七天对齐，覆盖重复提交、缺失日、零咨询和跨时区取日。

完整设计可用离线数据和固定 AI 响应实现。真实自动采集仍需确认数据使用权限、来源及字段覆盖，再用大模型和视频生成关键词连续验收两次日采集。

## 5. 授权数据源接入

在本机配置 `FISHCOMPASS_AUTHORIZED_FEED_URL` 和 `FISHCOMPASS_AUTHORIZED_FEED_TOKEN`。两项有效时，`GET /capture-sources` 会列出 `authorized-feed`，可以手动触发，也可用于每日计划。

数据源须支持 HTTPS POST。请求 JSON 为 `{"keywords":["模型词"]}`，认证使用 Bearer token。成功响应包含 `observed_at`、`covered_keywords`、`failed_keywords` 和 `observations`。观察记录使用第 2 节的商品字段。缺失计数保留为 `null`，实际零值用 `0`。部分覆盖与采集失败仍保留上一完整榜单。

真实验收需要确认来源允许定时采集并用于商业选品。配置后用同一计划监控一个大模型词和一个视频模型词，连续完成两次日采集，再核对原链接、标价与可见指标。验收记录保存批次、覆盖和抽查结论，访问凭据留在本机配置。

## Edge 同行选品

| 接口 | 请求与响应 |
| --- | --- |
| `POST /api/v1/browser-market/samples` | 提交 `page_url`、含时区的 `observed_at`、1 至 120 条 `items`。每条含 `item_id`、`title`，可选公开 `seller_id`、`price_fen`、`want_count`、`view_count`。响应包含 `run_id`、`item_count`、`duplicate`。 |
| `GET /api/v1/browser-market/opportunities` | 接受 `source`、`sort=trending\|popular\|new`、`limit`、`offset`。返回 `items`、可筛选的 `sources`、当前 `sort` 和结果集覆盖 `coverage`（`total`、`priced`、`with_wants`、`with_views`、`with_seller`）。 |

采样页支持闲鱼 HTTPS 的 `/search?q=关键词` 和 `/personal?userId=卖家标识`、`/seller?userId=卖家标识`。来源标识格式为 `browser-search:<标准化关键词>` 或 `browser-seller:<卖家标识>`。每个来源使用近七天采到的商品作为候选，跨批次、跨来源按商品 ID 去重。同一批次重复提交时复用原始批次。工作台已登记的商品排除。

榜单字段含 `item_id`、`title`、`listing_url`、`seller_id`、`price_fen`、`view_count`、`want_count`、`observed_at`、`price_observed_at`、`view_observed_at`、`want_observed_at`、`want_delta_24h`、`first_seen_at`、`scope`、`evidence_run_id`、`models`。价格、浏览量和想要数各显示最近一次成功识别的数值，并给出当时的观察时间。从未识别的字段保持 `null`，实际 `0` 照常保存。`want_delta_24h` 比较至少间隔一小时、跨度不超过 24 小时的观测。最近一条热度超过 24 小时、缺少基线或计数回退时，增量保持 `null`。

浏览器快照保存在采集历史，按采样当时的模型目录冻结证据归属。草稿仍走 `POST /api/v1/models/{id}/drafts`，附上批次的 `evidence_run_id`。浏览器列表仅代表相应页面的样本，模型机会榜仍根据完整覆盖批次计算。

## 闲鱼商机探索与热度雷达

| 接口 | 请求与响应 |
| --- | --- |
| `GET /api/v1/opportunity-discovery?days=7` | 查询参数 `days`（1 至 30，默认 7）。聚合近 `days` 天内的非演示市场观测与浏览器扩展采样（自动排除工作台已登记的自有商品），返回 `window_days`、`generated_at`、`summary`、`rising_listings`、`model_heat_board`、`business_models`、`recommended_models_to_launch`、`recommended_services_to_expand` 和 `emerging_keywords`。 |
| `POST /api/v1/opportunity-discovery/explore-plan` | 请求 `{ mode: "all" \| "models" \| "business_models", max_keywords: 1..20, exclude_recent_hours: 0..168 }`。组合未监控/高优先级 AI 模型词、合规 AI 商业模式词及近期高热滚雪球挖词，跳过 `exclude_recent_hours` 小时内已通过 `browser-search:<词>` 扫描的关键词（全部已扫时回退返回最久未扫的关键词并标注原因）。返回 `{ mode, keywords: [{ keyword, category, reason }], skipped_recent_count, total_pool_size }`。 |
| `POST /api/v1/opportunity-discovery/ai-brief` | 请求 `{ days: 1..30, use_ai: true }`。结合热度雷达指标与待探索词，优先调用 `ai_settings` 的 OpenAI 兼容 JSON 模式生成商业研判；未配置密钥、关闭 AI 或调用异常时安全降级为确定性启发式研判（`generator_source: "heuristic_radar"`）。返回 `{ generator_source, headline, model_launch_advice, service_expansion_advice, risk_reminders, next_explore_keywords }`。 |

**热度榜与模型识别。** 同时覆盖数据库 `monitored_models`（状态为 `connected` / `monitored`）及内置 28 个主流与新兴 AI 模型目录（`llm`、`video_generation`、`image_generation`、`coding_agent`，未入库标为 `unmonitored`），采用词边界与最长跨度优先匹配（如 `Claude Code` 不会重复误归为 `Claude`）。价格分位数 `price_p25_fen` / `price_p50_fen` / `price_p75_fen` 使用索引法计算，无已知标价保持 `null`。`want_delta_24h` 优先使用 `browser_market` 历史并保持单调性校验，`signal_tag` 区分 `24h飙升`、`新起量黑马` 与 `高热存量`。

**AI 商业模式与合规边界。** 每条观测归入 6 类主商业模式之一：`model_api_quota`（模型额度/API/兑换码）、`custom_generation`（代跑/代生成/定制出片出图）、`course_tutorial`（卖课/教程/陪跑训练营）、`materials_prompts`（卖资料/提示词/工作流模板）、`deployment_workflow`（工具部署/环境配置/Agent 搭建）以及 `account_sharing`（成品账号/会员拼车，标为 `high` 风险预警）。`recommended_services_to_expand` 与 `explore-plan` 严格排除 `account_sharing`，滚雪球挖词自动过滤违禁、引流与高风险黑名单词。
