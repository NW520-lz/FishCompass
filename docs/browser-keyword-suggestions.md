# 闲鱼关键词推荐

`POST /api/v1/browser-market/keyword-suggestions` 接受可选 `need` 和 `seed`。优先使用需求，留空时使用插件传来的闲鱼搜索词。返回 `topic`、`sample_count`、`window_days` 以及 `items`，每条建议含 `keyword`、`phrase`、`kind`、`item_count`、`known_seller_count` 和至多两条 `examples`。

样本范围为近 14 天去重的浏览器商品观测，按采样时间最多取 3,000 条，再按需求抽出的模型或服务方向匹配。`core` 的计数表示相关商品数，`market_phrase` 的计数表示相关商品标题里出现该表达的条数，`candidate` 可用于继续搜索。接口读取本地样本并返回建议，监控词由插件在用户点击后保存。
