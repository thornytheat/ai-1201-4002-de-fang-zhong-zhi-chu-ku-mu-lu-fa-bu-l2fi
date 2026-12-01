# 业务接口与发布契约

`POST /dispatch` 接收对象。`text` 为查询内容，`context` 包含业务参数，`limit` 限制返回条数。
`session` 与正整数 `turn` 必须一起出现。只有运营角色可以显式回放 `at`。时间为 UTC Unix 秒，区间左闭右开。
请求中的角色字段不参与授权。HTTP 角色由凭证分配，CLI 的 `--role` 由已获本地数据库访问权限的操作员传入。

## 跨县借种调运约束

`context` 可携带 `destination`（收货地）、`zone`（片区）、`window`（发车窗口）与 `maximum_transit`（最长在途秒）。
种批 `meta` 以 `viability_until` 记录芽率凭证有效期、`shipping_seconds` 记录在途时长、`origin` 记录产地、`distribution` 记录调运许可。
预计送达为 `max(window[0], at) + shipping_seconds`。预计送达时芽率凭证已过期（`certificate-expired-on-arrival`）、
无凭证（`missing-viability-certificate`）或产地/批号/调运许可不全（`incomplete-transport-passport`）的种批在检索名额之前硬拒，
因此只要库内存在匹配的合规批，就不会因为过期或无证批占满候选名额而转人工；只有全部候选都不合规时才回 `manual-review`。
`config.ranking.near_expiry_seconds` 划定临期边界，`near_expiry_cap` 限制保留的临期备选数量；
临期批只在常规批占完后使用剩余名额，不能挤掉照原定时段即可发车的种批，溢出原因记为 `near-expiry-capped`。
停发（holds）除 `zones` 外可声明 `origins` 与 `destinations`：借种单填写 `destination` 或 `zone` 时，
命中收货地、产地或片区停发均拦截发单；未填写目的地时 `destinations` 维度不生效。

`GET /healthz` 返回健康状态和当前发布游标。`GET /routes` 列出所有路由。
`POST /dispatch/batch` 接收最多 30 个无会话请求，返回逐条结果与汇总。
`POST /dispatch/inspect` 返回查询归一、来源、许可过滤、召回和排序的统计，需要运营角色。

## 发布与回滚

`POST /publications` 需要 `expected_cursor`、`effective` 和 `patch`。
`records` 用于全量档案，`changes` 接收包含 `action`、`id`、`at` 的记录级事件。`upsert` 另带 `record`。
档案记录需要 `id`、`label`，可带 `begin`、`until`、`updated`、`text`、`tags`、`roles` 与 `meta`。
发布游标单调递增。SQLite 事务并发比较当前游标。冲突返回 409，运营员可查看 `GET /versions` 后重提。
回滚请求提供 `expected_cursor`、`generation`、`effective`。回滚产生新游标，保留中间发布历史。
回执包含游标、来源摘要、原因码、匹配证据和实际业务行动。需要转人工时 `status` 为 `manual-review`。

## 身份与部署

`OPERATOR_KEY` 提供运营密钥。`READER_KEYS` 为 JSON 对象，键是读取密钥，值形如 `{"id":"reader-01","roles":["membership"]}`。
`--sample` 会加载演示角色和固定时钟，供本机操作。服务接收最大 512 KB 的请求体。持久化文件启用 SQLite WAL。
具体的档案字段、查询、变更与业务状态可以查看本工程自带的数据文件。
