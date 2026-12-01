# 开源项目拆解与迁移方案（v2 分析能力）

研究日期：2026-12-01。研究对象按 `AI参考文档.md` 的组合确定。仓库在仓库外的临时目录中浅克隆，只读阅读，未复制任何代码进本仓库。

| 仓库 | 版本 | 许可 | 结论 |
| --- | --- | --- | --- |
| [Usagi-org/ai-goofish-monitor](https://github.com/Usagi-org/ai-goofish-monitor) | `48cfa73`（2026-11-29） | MIT | 价格历史聚合可参考；采集与登录态部分不迁移 |
| [cumin777/xianyu-hotword-scout](https://github.com/cumin777/xianyu-hotword-scout) | `b523916`（2026-10-28） | MIT | 指标层 `metrics.py` 和标题挖词 `snowball.py` 价值最高 |
| [webxiaoyou/xianyucaiji](https://github.com/webxiaoyou/xianyucaiji) | `e2e6363`（2025-09-01） | 自定义告知：仅供学习研究，禁止商业售卖 | **不复制代码**，只把它的导出表头当作数据格式事实，用于导入兼容 |
| [2060861791/xianyu-radar](https://github.com/2060861791/xianyu-radar) | `c3d0daa`（2026-07-16） | README 写 MIT，仓库无 LICENSE 文件 | 只有采集脚本和一个按字段排序的静态页，无可迁移内容 |

**迁移边界。** 以下部分不迁移：各项目的搜索/详情抓取（`scraper.py`、`fetcher.py`、`goofish_sign.py`、`index.js`、`content.js` 采集逻辑）、浏览器扩展导出登录态、账号轮换、风控规避（`failure_guard.py`、随机延时、模拟滚动）和联想词接口（`snowball.py` 源②）。FishCompass 的数据仍然只来自本地导入和授权数据源（见 `docs/backend-api.md` 第 5 节）。

**署名。** MIT 代码如果逐段移植，需要在目标文件头保留原版权声明。下文给出的是按 FishCompass 不变量重写后的参考实现，Codex 落地时自行实现即可，并在 `README.md` 致谢部分列出两个 MIT 项目。

## 1. 现状对照

| 能力 | 开源做法 | FishCompass 现状 | 差距 |
| --- | --- | --- | --- |
| 供需比 | hotword-scout：`want_total / item_count` | 已有 `mean_want_count = want_total / valid_sample_count` | 无需新增，口径更严（不估算） |
| 竞争度 | hotword-scout：在售数归一化后取 `1 - C` | 已有 `seller_count`，并作为第一排序键 | 无需新增 |
| 价格带 | hotword-scout：P25/P50/P75；goofish-monitor：均值/中位/最值 | 榜单只有 `price_range_fen`；洞察里有 4 个固定价格桶 | **缺分位数** |
| 7 日增速 | hotword-scout：基期取 `[今天-10, 今天-2]` 最近一天，增速裁剪到 `[-1, 3]` | 无 | **缺** |
| 标题挖词 | hotword-scout：2~4 字 n-gram，按不同商品命中数计热度、按想要数加权，泛词剥离、黑名单、同市场去重、命中集聚类 | `extract_competitor_insights` 用正则切词按出现次数计数，停用词 8 个 | **算法粗糙**，同一标题重复词会被重复计数 |
| 关键词匹配 | goofish-monitor：纯英数关键词按整词匹配（避免 `Q1` 命中 `Q1R5`） | `matching_service._within_token` 已做词边界 | 无需新增 |
| 综合分 | hotword-scout：D 0.30 / V 0.25 / G 0.25 / C 0.20 加权 | 规格固定为卖家数升序 + 平均想要降序 | **不采用**，否则违反 `spec.md` 第 15 行的排名规则 |
| 导出表导入 | xianyucaiji 导出 9 列（见第 5 节） | v1 导入只认英文键，且必填 `item_id`、`title`、`listing_url` | **xianyucaiji 导出无法直接导入** |

## 2. 迁移项一：价格分位数（后端，Codex）

分位数沿用 hotword-scout 的索引法，便于和原项目日报对数；输入为已知价格的分，保持整数。

```python
def percentile_fen(sorted_fen: list[int], p: float) -> int | None:
    """索引法分位数；空序列返回 None，不补 0。"""
    if not sorted_fen:
        return None
    return sorted_fen[int(p * (len(sorted_fen) - 1) + 0.5)]
```

榜单项新增 `price_p25_fen`、`price_p50_fen`、`price_p75_fen`，无已知价时为 `null`。`price_range_fen` 保留。

## 3. 迁移项二：7 日想要增速（后端，Codex）

hotword-scout 用“抽样均值 × 在售数”估算总量后再比两天总量。FishCompass 禁止估算，而且样本构成每天变化会制造假增长，所以改为**同一商品前后对比**：

1. 基期批次：同一 `dataset` 中，`observed_at` 落在 `[当前批次 - 10 天, 当前批次 - 2 天]` 的最近一个成功批次。没有则增速为 `null`。
2. 重叠商品：当前批次与基期批次都归到该模型、两次 `want_count` 都非空的商品。没有重叠则增速为 `null`。
3. `delta = Σ当前想要 - Σ基期想要`；`ratio = delta / max(Σ基期想要, 1)`，裁剪到 `[-1.0, 3.0]`。
4. 返回 `base_days_ago`，基期不是正好 7 天时前端标注“较 N 天前”。

```python
GROWTH_CLIP = (-1.0, 3.0)

def want_growth(current: dict[str, int | None], base: dict[str, int | None]) -> dict | None:
    """current/base: item_id -> want_count。只比较两边都有值的同一商品。"""
    overlap = [i for i, w in current.items() if w is not None and base.get(i) is not None]
    if not overlap:
        return None
    now = sum(current[i] for i in overlap)
    then = sum(base[i] for i in overlap)
    ratio = (now - then) / max(then, 1)
    return {
        "delta": now - then,
        "ratio": max(GROWTH_CLIP[0], min(GROWTH_CLIP[1], ratio)),
        "overlap_item_count": len(overlap),
    }
```

增速只展示，不参与正式排名。

## 4. 迁移项三：标题挖词升级（后端，Codex）

用 hotword-scout `mine_ngrams` + `gate` 的思路替换 `extract_competitor_insights` 的计数部分。只用字符滑窗，不引入 jieba，等实测碎片过多再加。

1. 标题归一：小写、去掉分隔符（参考 `_SEP_RE`）。
2. 每条标题切 2~4 字滑窗，**同一标题内去重**，记录 `gram -> 命中商品集合`。
3. 门槛：
   - 纯数字、无中文且无字母的片段丢弃；
   - 中文和数字混排丢弃（`程实战1` 这类碎片），纯英数保留（`gpt4o`、`r1`）；
   - 剥掉泛词后为空的丢弃；
   - 命中黑名单子串的丢弃；
   - 命中商品数低于 `max(2, ceil(样本数 × 0.2))` 的丢弃（原项目固定 10，FishCompass 单模型样本量小）。
4. 命中集完全相同的片段视为同一短语族，只留最长、无数字的一个。
5. 同市场去重：互为子串，或存在去泛词后非空的 ≥2 字公共段，只留更具体（更长）的词。
6. 排序：想要数加权和（缺失想要按不计入，不补 0 参与均值）降序，再按命中商品数降序。

泛词和黑名单需要换成 AI 模型类目的词表，初稿：

- 泛词：`教程`、`资料`、`合集`、`全套`、`包`、`课程`、`模板`、`使用`、`支持`、`提供`
- 黑名单：`代充`、`充值`、`账号`、`租号`、`共享号`、`破解`、`翻墙`、`梯子`、`免翻`、`外网`、`微信`、`vx`、`加v`、`私聊`、`拍下`、`秒发`、`包售后`

输出改为带证据的结构，供前端展示和“一键加入模型关键词”（人工确认，不做原项目的 trial/active/retired 自动状态机）：

```json
{"term": "官转", "item_hits": 6, "want_weight": 312}
```

后续可选：用 `published_listings` 与 `test_metrics_daily` 做原项目源③的反馈加权（我方咨询上涨的商品标题词加权）。等有 2 周以上真实测款数据再做。

## 5. 迁移项四：xianyucaiji 导出表兼容（前端，Antigravity）

xianyucaiji 详情模式导出 9 列：`序号`、`商品封面`、`商品链接`、`发布地`、`想要数`、`浏览量`、`价格`、`店铺名称`、`产品文案`；简单模式只有前 3 列。缺失值写成字符串 `null`，`想要数`/`浏览量` 已把“万”换算成数字（可能带小数），`价格` 已去掉 `¥`。

| 导出列 | v1 字段 | 处理 |
| --- | --- | --- |
| `商品链接` | `listing_url` | 原样 |
| `商品链接` 的 `id` 参数 | `item_id` | 前端从链接解析；解析不到则该行报错 |
| `产品文案` | `description` | 原样 |
| `产品文案` | `title` | **待定**：导出没有标题列 |
| `店铺名称` | `seller_id` | **待定**：店铺名不是稳定标识 |
| `想要数` / `浏览量` | `want_count` / `view_count` | `null` 字符串 → `null`；小数取整 |
| `价格` | `price`（元） | 后端已支持元转分 |
| `商品封面` | `cover_url` | 原样 |
| `序号`、`发布地` | — | 忽略 |

前端导入器同时兼容 FishCompass 自己的英文键和 `file_import_adapter.py` 旧版中文别名，提交 `POST /api/v1/imports`，不改后端。

## 6. 契约草案（新增字段，向后兼容）

`GET /api/v1/opportunities` 的 `ranked[]` 与 `watching[]` 每项新增：

```json
{
  "price_p25_fen": 990,
  "price_p50_fen": 1990,
  "price_p75_fen": 4900,
  "want_growth": {
    "ratio": 0.42,
    "delta": 37,
    "overlap_item_count": 8,
    "base_run_id": 12,
    "base_days_ago": 7
  },
  "keyword_candidates": [
    {"term": "官转", "item_hits": 6, "want_weight": 312}
  ]
}
```

- 三个分位数无已知价时为 `null`。
- `want_growth` 无基期或无重叠商品时为 `null`。
- `keyword_candidates` 最多 8 条，无样本时为 `[]`。
- 排名规则、门槛和 `reason_codes` 不变。

## 7. 建议顺序与待定问题

| 顺序 | 内容 | 负责 | 依赖 |
| --- | --- | --- | --- |
| 1 | 价格分位数 | Codex | 无 |
| 2 | 标题挖词升级 | Codex | 黑名单词表确认 |
| 3 | 7 日增速 | Codex | 至少两个相隔 2 天以上的成功批次（离线样本可构造） |
| 4 | 榜单与证据抽屉展示新字段 | Antigravity | 1~3 的契约合并 |
| 5 | xianyucaiji 导出表导入器 | Antigravity | 第 5 节两个待定项 |

待用户确认：

1. xianyucaiji 导出没有标题列时，`title` 用 `产品文案` 前 30 个字符，还是要求用户先在表格里补标题？
2. `店铺名称` 能否当作 `seller_id`？当作的话，同名店铺会合并，改名会被算作两个卖家；不当作的话，这类样本全部不算有效样本，进不了正式排名。
3. 黑名单初稿是否需要增删。
