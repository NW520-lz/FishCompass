要打造一套自己用、稳定防封、专门用来“同行什么有流量就发什么”的选品与跟卖系统，最忌讳的是把开源社区中臃肿的大而全项目全部照搬。闲鱼对协议层（MTOP）的风控极严，纯逆向签名维护成本极高，而纯重型浏览器又太耗资源。

最务实、能快速跑通的路径是：“借开源成熟组件做采集底座 + 自研一套轻量级选品决策与改写脚本”。

一、 系统整体架构与开源模块融合方案
不要重复造轮子，将现有开源项目的精粹拆解并拼装成你的专属系统：

┌────────────────────────────────────────────────────────┐
│ 1. 发现层：关键词与暗语雷达                              │
│    借鉴 [cumin777/xianyu-hotword-scout]                │
│    - 监控官方 Suggest 搜索联想词接口                     │
│    - 挖掘同行避审词（如"官转接口"、"满血R1"、"开发者额度"） │
└───────────────────────────┬────────────────────────────┘
                            │ 输入最新高热关键词
                            ▼
┌────────────────────────────────────────────────────────┐
│ 2. 采集层：无感商品数据抓取                            │
│    借鉴 [2060861791/xianyu-radar] 或 [xianyucaiji]     │
│    - 使用 Playwright 驱动本地已有登录态的 Chrome (CDP)   │
│    - 抓取搜索列表前 2 页（标题、标价、卖家信用、商品ID）   │
│    - 仅对 Top 10 商品进详情页提取真实的“想要数(wantCnt)” │
└───────────────────────────┬────────────────────────────┘
                            │ 结构化数据
                            ▼
┌────────────────────────────────────────────────────────┐
│ 3. 决策层：爆款打分与跟卖筛选（自研 Python 核心逻辑）    │
│    - 排除低信用刷量号，按 想要数 / 在售量 计算供需比      │
│    - 产出《每日跟卖机会榜单》（Markdown / 飞书推送）     │
└───────────────────────────┬────────────────────────────┘
                            │ 选定目标商品
                            ▼
┌────────────────────────────────────────────────────────┐
│ 4. 生成层：AI 避审改写与发布方案生成（接入大模型 API）   │
│    借鉴 [Usagi-org/ai-goofish-monitor] 的多模态思想    │
│    - 自动提取同行文案骨架、定价阶梯与服务承诺           │
│    - 改写生成合规原创标题、闲鱼 SEO 标签、首图排版建议   │
└────────────────────────────────────────────────────────┘
各模块开源代码怎么“借”：
采集引擎借 xianyu-radar 或 xianyucaiji：

采用 Playwright 连接本地已登录 Chrome（CDP 模式）。不需要你在代码里费力逆向 _m_h5_tk 和 MD5 签名，直接复用你日常浏览器的 Cookie 与设备指纹，从根本上解决 80% 的滑块与 RGV587_ERROR 封禁问题。

热度计算借 xianyu-hotword-scout：

必须引入它的“详情页抽样机制”：闲鱼搜索列表页自 2026 年起 wantNum（想要数）接口返回全为 0，只有进入单个商品详情页才能抓到真实的 wantCnt。列表抓 30 个，只抽前 10 个进详情，既省流量又防风控。

监控底座参考 ai-goofish-monitor：

学习其 SQLite 表结构设计（items、keywords、sellers_blacklist），无需使用笨重的 MySQL。

二、 专属自研系统的数据库设计（极简 SQLite）
在本地建一个 xianyu_market.db，只需三张核心表即可支撑全流程：

keywords（关键词库表）：

id, keyword, category (模型/接口/工具), status (active/pause), suggest_words (联想到的衍生词), last_scan_time

competitor_products（竞品商品池）：

item_id, keyword, title, price, want_cnt (想要数), view_cnt (浏览量), seller_name, seller_credit (卖家信用), detail_url, created_at

follow_tasks（跟卖执行表）：

id, target_item_id, my_title (AI 生成标题), my_price (跟卖定价), my_desc (AI 改写文案), status (待发布/已上架/已下架)

三、 第一批实战监控关键词库（专为“AI 中转站与最新模型”定制）
不需要抓取整个闲鱼，只围绕中转站、新模型、AI 工具交付三类高客单/高复购词展开：

1. 接口与中转站核心词（同行避审与流量暗语）
基础通用词：API中转、中转站接口、大模型API、API额度、OneAPI搭建、NewAPI配置

同行规避封禁词（重点监控，流量极大）：

官转接口（强调官方正品通道）

开发者额度（强调量大、便宜）

全模型聚合（强调一个 Key 跑所有）

自建中转、高并发通道、中转站源码搭建

2. 最新/热门大模型即时词（周期短、爆发高，抓前 7 天红利）
3. 客户端配置与技术辅助词（带交付属性，客单价高）
NextChat 接口配置、Chatbox 节点、Cherry Studio 助手、Dify 工作流搭建、Cursor 额度

四、 自研核心：爆款打分与文案改写逻辑（Python 伪代码）
这部分是你的“核心护城河”，负责自动筛选出真正有流量的同行，并一键生成跟卖草稿：

1. 爆款识别与打分器 (evaluator.py)
Python
def calculate_opportunity_score(item):
    """
    计算跟卖机会得分 (Score 越高越值得跟进)
    """
    want_cnt = item.get("want_cnt", 0)
    price = float(item.get("price", 9999))
    seller_credit = item.get("seller_credit", "中")

    # 1. 排除虚假刷量号：想要数虚高但卖家无信用或极低
    if seller_credit in ["极低", "中"] and want_cnt > 200:
        return 0  # 大概率为批量刷单号

    # 2. 标价 1 元通常是引流聊单，标记真实价格需看详情
    is_lead_price = True if price <= 1.0 else False

    # 3. 机会分计算：高想要量 + 正常竞争度
    # 权重：想要数是核心，价格过高会降低转化
    base_score = want_cnt * 1.5
    if is_lead_price:
        base_score *= 1.2  # 引流链接往往展现量极大

    return round(base_score, 2)
2. AI 改写与违规词清洗器 (copywriter.py)
调用本地模型（如 DeepSeek、Ollama）或云端 API，将抓取到的爆款文案重构：

Python
import openai

PROMPT_TEMPLATE = """
你是一个精通闲鱼虚拟商品电商运营的专家。请根据以下抓取到的同行爆款商品信息，为我生成一篇全新的、能够规避闲鱼违规检测且吸引点击的跟卖方案。

【同行原标题】：{title}
【同行原标价】：{price}
【同行商品详情】：{desc}

【要求】：
1. 严禁出现敏感词：不得出现“翻墙、梯子、科学、外网、代充官方账号、免翻”等平台严打词。
2. 转换为安全合规词：用“海外开发者通道”、“高并发聚合接口”、“免配置即用”、“支持NextChat/Chatbox”替代。
3. 产出结构：
   - 推荐新标题（30字以内，包含核心搜索词，吸睛但不违规）
   - 建议标价策略（引流价与实际阶梯价）
   - 全新详情正文（包含：支持模型列表、计费方式、售后承诺、发货格式说明）
   - 主图排版文案（3~4 行大字提示）
"""


def generate_my_listing(item):
    prompt = PROMPT_TEMPLATE.format(
        title=item["title"], price=item["price"], desc=item["detail_text"]
    )
    # 调用大模型生成即可直接写入待发布库
    response = openai.ChatCompletion.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.7,
    )
    return response.choices[0].message.content





    既然是自己使用，我建议直接开发一个 「闲鱼 AI 商机雷达 · Xianyu Radar」，不做 SaaS，不做多用户系统，不从零开发所有功能。

你的最终使用场景应该是：每天打开本地网页，就能看到同行在卖什么、哪些产品正在上涨、最新模型有没有商业机会，以及今天值得上架什么商品。

第一原则：先验证数据能不能用，再开发界面，最后接入 AI。 否则很容易做出一个漂亮但没有有效数据的空壳。
一、确定开源项目组合
经过重新核查，我建议采用一个主工程、两个参考工程的方式，而不是同时运行多个独立系统。
项目	定位	需要复用的能力
ai-goofish-monitor	主工程	管理后台、任务管理、数据库、AI 分析
xianyu-hotword-scout	算法参考	热词发现、关键词扩展、趋势计算、价格带分析
xianyucaiji	数据模块参考	商品详情字段、浏览量、想要人数、表格导出
xianyu-radar	辅助参考	商品排序、轻量数据展示

原版 ai-goofish-monitor 已经具有 SQLite 持久化、Web 后台、Docker 部署和 AI 模型配置能力，并且仍有版本更新记录。热词项目还提供了 MockFetcher 和测试管道，可以用于离线验证。
GitHub+5


不建议把四个项目的代码直接混合。 先建立统一数据结构，再逐个迁移需要的模块，这样后面出现接口变化也容易维护。
二、整体系统架构
#chatgpt-mermaid-_r_nu_{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";font-size:16px;fill:rgb(13, 13, 13);}@keyframes edge-animation-frame{from{stroke-dashoffset:0;}}@keyframes dash{to{stroke-dashoffset:0;}}#chatgpt-mermaid-_r_nu_ .edge-animation-slow{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 50s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-_r_nu_ .edge-animation-fast{stroke-dasharray:9,5!important;stroke-dashoffset:900;animation:dash 20s linear infinite;stroke-linecap:round;}#chatgpt-mermaid-_r_nu_ .error-icon{fill:rgb(243, 243, 243);}#chatgpt-mermaid-_r_nu_ .error-text{fill:rgb(13, 13, 13);stroke:rgb(13, 13, 13);}#chatgpt-mermaid-_r_nu_ .edge-thickness-normal{stroke-width:1px;}#chatgpt-mermaid-_r_nu_ .edge-thickness-thick{stroke-width:3.5px;}#chatgpt-mermaid-_r_nu_ .edge-pattern-solid{stroke-dasharray:0;}#chatgpt-mermaid-_r_nu_ .edge-thickness-invisible{stroke-width:0;fill:none;}#chatgpt-mermaid-_r_nu_ .edge-pattern-dashed{stroke-dasharray:3;}#chatgpt-mermaid-_r_nu_ .edge-pattern-dotted{stroke-dasharray:2;}#chatgpt-mermaid-_r_nu_ .marker{fill:rgb(143, 143, 143);stroke:rgb(143, 143, 143);}#chatgpt-mermaid-_r_nu_ .marker.cross{stroke:rgb(143, 143, 143);}#chatgpt-mermaid-_r_nu_ svg{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";font-size:16px;}#chatgpt-mermaid-_r_nu_ p{margin:0;}#chatgpt-mermaid-_r_nu_ .label{font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";color:rgb(13, 13, 13);}#chatgpt-mermaid-_r_nu_ .cluster-label text{fill:rgb(13, 13, 13);}#chatgpt-mermaid-_r_nu_ .cluster-label span{color:rgb(13, 13, 13);}#chatgpt-mermaid-_r_nu_ .cluster-label span p{background-color:transparent;}#chatgpt-mermaid-_r_nu_ .label text,#chatgpt-mermaid-_r_nu_ span{fill:rgb(13, 13, 13);color:rgb(13, 13, 13);}#chatgpt-mermaid-_r_nu_ .node rect,#chatgpt-mermaid-_r_nu_ .node circle,#chatgpt-mermaid-_r_nu_ .node ellipse,#chatgpt-mermaid-_r_nu_ .node polygon,#chatgpt-mermaid-_r_nu_ .node path{fill:rgb(222, 234, 251);stroke:rgb(83, 154, 248);stroke-width:1px;}#chatgpt-mermaid-_r_nu_ .rough-node .label text,#chatgpt-mermaid-_r_nu_ .node .label text,#chatgpt-mermaid-_r_nu_ .image-shape .label,#chatgpt-mermaid-_r_nu_ .icon-shape .label{text-anchor:middle;}#chatgpt-mermaid-_r_nu_ .node .katex path{fill:#000;stroke:#000;stroke-width:1px;}#chatgpt-mermaid-_r_nu_ .rough-node .label,#chatgpt-mermaid-_r_nu_ .node .label,#chatgpt-mermaid-_r_nu_ .image-shape .label,#chatgpt-mermaid-_r_nu_ .icon-shape .label{text-align:center;}#chatgpt-mermaid-_r_nu_ .node.clickable{cursor:pointer;}#chatgpt-mermaid-_r_nu_ .root .anchor path{fill:rgb(143, 143, 143)!important;stroke-width:0;stroke:rgb(143, 143, 143);}#chatgpt-mermaid-_r_nu_ .arrowheadPath{fill:rgb(143, 143, 143);}#chatgpt-mermaid-_r_nu_ .edgePath .path{stroke:rgb(143, 143, 143);stroke-width:1px;}#chatgpt-mermaid-_r_nu_ .flowchart-link{stroke:rgb(143, 143, 143);fill:none;}#chatgpt-mermaid-_r_nu_ .edgeLabel{background-color:rgb(252, 252, 252);text-align:center;}#chatgpt-mermaid-_r_nu_ .edgeLabel p{background-color:rgb(252, 252, 252);}#chatgpt-mermaid-_r_nu_ .edgeLabel rect{opacity:0.5;background-color:rgb(252, 252, 252);fill:rgb(252, 252, 252);}#chatgpt-mermaid-_r_nu_ .labelBkg{background-color:rgba(252, 252, 252, 0.5);}#chatgpt-mermaid-_r_nu_ .cluster rect{fill:rgb(243, 243, 243);stroke:rgba(0, 0, 0, 0.1);stroke-width:1px;}#chatgpt-mermaid-_r_nu_ .cluster text{fill:rgb(13, 13, 13);}#chatgpt-mermaid-_r_nu_ .cluster span{color:rgb(13, 13, 13);}#chatgpt-mermaid-_r_nu_ div.mermaidTooltip{position:absolute;text-align:center;max-width:200px;padding:2px;font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";font-size:12px;background:rgb(243, 243, 243);border:1px solid rgba(0, 0, 0, 0.1);border-radius:2px;pointer-events:none;z-index:100;}#chatgpt-mermaid-_r_nu_ .flowchartTitleText{text-anchor:middle;font-size:18px;fill:rgb(13, 13, 13);}#chatgpt-mermaid-_r_nu_ rect.text{fill:none;stroke-width:0;}#chatgpt-mermaid-_r_nu_ .icon-shape,#chatgpt-mermaid-_r_nu_ .image-shape{background-color:rgb(252, 252, 252);text-align:center;}#chatgpt-mermaid-_r_nu_ .icon-shape p,#chatgpt-mermaid-_r_nu_ .image-shape p{background-color:rgb(252, 252, 252);padding:2px;}#chatgpt-mermaid-_r_nu_ .icon-shape .label rect,#chatgpt-mermaid-_r_nu_ .image-shape .label rect{opacity:0.5;background-color:rgb(252, 252, 252);fill:rgb(252, 252, 252);}#chatgpt-mermaid-_r_nu_ .label-icon{display:inline-block;height:1em;overflow:visible;vertical-align:-0.125em;}#chatgpt-mermaid-_r_nu_ .node .label-icon path{fill:currentColor;stroke:revert;stroke-width:revert;}#chatgpt-mermaid-_r_nu_ .node .neo-node{stroke:rgb(83, 154, 248);}#chatgpt-mermaid-_r_nu_ [data-look="neo"].node rect,#chatgpt-mermaid-_r_nu_ [data-look="neo"].cluster rect,#chatgpt-mermaid-_r_nu_ [data-look="neo"].node polygon{stroke:url(#chatgpt-mermaid-_r_nu_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-_r_nu_ [data-look="neo"].swimlane.cluster rect{filter:none;}#chatgpt-mermaid-_r_nu_ [data-look="neo"].node path{stroke:url(#chatgpt-mermaid-_r_nu_-gradient);stroke-width:1px;}#chatgpt-mermaid-_r_nu_ [data-look="neo"].node .outer-path{filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-_r_nu_ [data-look="neo"].node .neo-line path{stroke:rgb(83, 154, 248);filter:none;}#chatgpt-mermaid-_r_nu_ [data-look="neo"].node circle{stroke:url(#chatgpt-mermaid-_r_nu_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-_r_nu_ [data-look="neo"].node circle .state-start{fill:#000000;}#chatgpt-mermaid-_r_nu_ [data-look="neo"].icon-shape .icon{fill:url(#chatgpt-mermaid-_r_nu_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-_r_nu_ [data-look="neo"].icon-shape .icon-neo path{stroke:url(#chatgpt-mermaid-_r_nu_-gradient);filter:drop-shadow( 1px 2px 2px rgba(185,185,185,1));}#chatgpt-mermaid-_r_nu_ .node text{font-size:14px;font-weight:600;letter-spacing:normal;fill:rgb(0, 79, 153);}#chatgpt-mermaid-_r_nu_ .edgeLabels text{font-size:13px;font-weight:600;letter-spacing:-0.08px;fill:rgb(0, 79, 153);}#chatgpt-mermaid-_r_nu_ .node tspan[font-weight="normal"],#chatgpt-mermaid-_r_nu_ .edgeLabels tspan[font-weight="normal"]{font-weight:600;}#chatgpt-mermaid-_r_nu_ .edgeLabel .label rect{opacity:1;rx:13px;ry:13px;fill:rgb(245, 250, 255);stroke:rgb(206, 219, 229);stroke-width:1px;}#chatgpt-mermaid-_r_nu_ .node rect,#chatgpt-mermaid-_r_nu_ .node circle,#chatgpt-mermaid-_r_nu_ .node ellipse,#chatgpt-mermaid-_r_nu_ .node polygon,#chatgpt-mermaid-_r_nu_ .node path{fill:rgb(229, 243, 255);stroke:rgba(0, 0, 0, 0.1);stroke-width:1px;}#chatgpt-mermaid-_r_nu_ .node rect{rx:16px;ry:16px;}#chatgpt-mermaid-_r_nu_ .mermaid-decision .label-container{fill:rgb(245, 250, 255);stroke:rgb(206, 219, 229);stroke-dasharray:2,2;}#chatgpt-mermaid-_r_nu_ .edgePaths .flowchart-link{stroke:rgb(143, 143, 143);stroke-width:1px;stroke-linecap:round;stroke-linejoin:round;}#chatgpt-mermaid-_r_nu_ .marker{fill:rgb(143, 143, 143);stroke:rgb(143, 143, 143);}#chatgpt-mermaid-_r_nu_ :root{--mermaid-font-family:-apple-system-body,ui-sans-serif,-apple-system,system-ui,"Segoe UI",Helvetica,"Apple Color Emoji",Arial,sans-serif,"Segoe UI Emoji","Segoe UI Symbol";}AI行业种子关键词商品数据中心授权数据源或本地导入AI官方模型发布动态SQLite历史数据库热门商品分析关键词趋势分析同行新品分析AI商机分析利润与交付能力评估今日推荐选品原创上架内容生成人工上架与经营复盘





技术栈
延续主工程现有技术栈，尽量不要重写。
模块	技术
前端	复用原版 Web UI / Vite
后端	Python + FastAPI
数据库	SQLite
数据接入	独立 Provider 适配器
数据分析	Pandas
趋势图表	ECharts
AI 分析	OpenAI Compatible API
定时任务	复用现有调度器
部署	Windows 本地运行
开发工具	VS Code + Codex

暂时不需要购买服务器，不需要 Redis、MySQL，也不需要用户注册和支付系统。
三、软件核心功能设计
第一版只做六个页面。
页面	核心功能
商机总览	今日热门商品、飙升商品、新品、推荐选品
关键词中心	关键词管理、关联词发现、趋势排名
商品数据中心	商品搜索、价格筛选、热度排序、详情查看
同行监控	重点同行、新增商品、商品变化记录
AI 选品分析	需求分析、竞争分析、利润计算、产品推荐
我的选品库	待上架、已上架、测试中、盈利商品

1. 商机总览
每天打开软件，直接看到以下指标。
今日新增商品	热度上涨商品	新兴关键词	推荐上架
128	32	12	8

以下是模拟数据，展示预期使用效果。
商品方向	想要人数	近期增长	参考售价	建议
Claude Code API	326	+65	¥29	优先研究
最新 GPT 模型接口	156	+48	¥49	新兴机会
AI 中转站搭建	210	+12	¥399	高客单服务
Codex 配置服务	126	+22	¥59	测试上架
AI 漫剧制作平台	88	+19	¥99	自有产品优势

点击商品即可查看历史趋势、原始链接、价格分布和 AI 分析结果。
2. 关键词自动扩展
这个功能很重要，因为你不可能每天手动知道所有新模型和新业务。

初始关键词：
AI中转站
API接口
Claude
Claude Code
Codex
GPT
Gemini
DeepSeek
Seedance
AI视频生成
AI漫剧
AI Agent
工作流搭建


系统根据官方模型发布信息、已有商品标题和历史关键词数据发现关联词，再由你确认是否加入监控池。
3. 商品数据中心
统一保存以下字段：
字段	用途
商品 ID	去重
商品标题	产品需求分析
商品描述	服务与卖点分析
商品链接	查看原始商品
商品封面	视觉风格研究
商品价格	定价参考
浏览量	曝光分析
想要人数	购买意向参考
发布时间	判断商品新旧
观察时间	计算历史变化
24 小时热度增量	发现短期爆款
7 天热度增量	判断增长趋势
数据来源	核实数据真实性

注意，浏览量和想要人数如果无法获取，应保存为 null，而不是填入 0，否则整个排行榜都会失真。
四、哪些功能复用，哪些自己开发？
功能模块	处理方式
Web 管理后台	复用
数据库基础设施	复用
任务调度	复用
AI 模型配置	复用
数据源适配器	独立封装
关键词扩展算法	参考现有项目
热度增长算法	自己开发
爆款排行榜	自己开发
同行新品分析	自己开发
商机评分系统	自己开发
最新 AI 模型资讯	自己开发
原创商品文案生成	自己开发
我的选品管理	自己开发
实际经营数据复盘	自己开发

真正属于你自己的核心资产，是数据分析、选品算法和经营决策系统，而不是某一个随时可能失效的数据获取接口。
五、开发顺序
阶段	开发任务	验收标准
P0	阅读四个参考仓库	明确源码结构、许可证、依赖关系
P1	跑通原版项目及离线测试	本地后台能够正常打开
P2	统一数据接入与存储	能导入合法样本、去重、查询、保存历史
P3	热门及趋势分析	能正确计算排行榜
P4	关键词与同行管理	能分类、筛选、发现新增商品
P5	AI 商机分析	根据真实数据输出选品建议
P6	选品及经营管理	形成发现、上架、复盘闭环

最关键的是 P2 和 P3。这两个环节没有跑通，后面的开发全部暂停。
六、直接交给 Codex 的开发指令
你可以把下面这段完整复制到 VS Code 中的 Codex，让它先理解整体项目，再逐个攻克核心模块。
项目：闲鱼 AI 商机雷达（Xianyu Radar）
一、项目目标
开发一个仅供个人本地使用的闲鱼市场研究与选品辅助系统。

重点研究 AI 中转站、大模型 API、AI 编程工具、AI 视频生成、AI 软件及相关技术服务领域。

核心目标是发现热门商品、新兴关键词、同行新品和潜在商业机会，辅助个人选品、定价及经营决策。
二、参考项目
请先获取并完整分析以下 GitHub 仓库：
1. https://github.com/Usagi-org/ai-goofish-monitor
2. https://github.com/cumin777/xianyu-hotword-scout
3. https://github.com/webxiaoyou/xianyucaiji
4. https://github.com/2060861791/xianyu-radar
以 ai-goofish-monitor 作为候选主工程，其余项目作为模块与算法参考。

不要直接拼接多个仓库。必须先检查源码结构、开源许可证、依赖、数据模型、接口设计、现有测试及维护情况，再决定复用方案。
三、技术要求
- 本地 Windows 环境运行。
- 优先复用 Python、FastAPI、SQLite 和现有前端。
- 使用统一数据库与配置中心。
- 数据源采用可替换的 Provider 架构。
- 支持 CSV、JSON 导入、手动录入及经授权的数据源。
- 支持模拟数据和离线测试。
- AI 接口兼容 OpenAI API 格式。
- 不需要多用户、登录注册、在线支付和云端部署。
四、核心功能
1. 数据管理
- 商品数据导入和标准化。
- 商品 ID 去重。
- 商品标题、描述、价格、浏览量、想要人数、链接等字段。
- 历史数据快照。
- 缺失字段使用 null，不得伪造数据。
- 数据来源、采样时间、异常状态记录。
2. 关键词中心
- 自定义种子关键词。
- 关键词分类。
- 从已有合法商品样本中提取关联关键词。
- 关键词热度评分。
- 价格带与竞争