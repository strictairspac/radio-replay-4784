# HTTP 字段

启动前设置 CATALOG_VIEWER_TOKEN、CATALOG_EDITOR_TOKEN 和 CATALOG_PUBLISHER_TOKEN，三个值须各不相同且至少 24 字符。
通过 Authorization: Bearer … 传递凭据。服务监听回环地址时，可直接从同机调用。各角色可用 CATALOG_<ROLE>_ACTOR 绑定稳定业务账号。

| 方法 | 路径 | 输入或作用 |
|---|---|---|
| GET | /healthz | 运行时版本、SQLite 日志模式和当前发布 |
| GET | /v1/profile | 项目场景、查询样例和操作名称 |
| POST | /v1/search | query 对象和可选 observe 布尔值，记录曝光后返回 impression_id |
| POST | /v1/feedback | impression_id、item_id、event |
| GET | /v1/deltas | after、ceiling、limit，游标页只含变更元数据 |
| POST | /v1/handover-open | 可选 page_size，开具钉住当前播出版次的交班单 |
| GET | /v1/handover | sheet，查看单的版次、待发数与核销进度 |
| GET | /v1/handover-page | sheet、page，读取固定版次的一页改证明细 |
| POST | /v1/handover-verify | sheet、version、page，核销一页，重试不重复计数 |
| POST | /v1/handover-reversion | sheet、version，签字前整单换版，旧页作废 |
| POST | /v1/handover-sign | sheet、version，全部页核销后签字，返回最终进度 |
| GET | /v1/releases | 版本、策略摘要和草稿状态 |
| POST | /v1/preview | revision、可选 examples 数组 |
| POST | /v1/ingest | 一个或多个具备 id 和单调 sequence 的 events |
| POST | /v1/stage | policy 对象 |
| POST | /v1/publish | revision、expected_generation、可选校验字段 |
| POST | /v1/rollback | expected_generation、target_generation |
| POST | /v1/operate | command、payload、expected_generation |
| GET | /v1/audit | after |
| GET | /v1/measurements | generation |

变更请求需指定 Idempotency-Key。同账号使用相同键重放内容会读回原结果。换内容须换键。
交班单的核销、换版、签字按（单、版次、页）天然幂等，不要求 Idempotency-Key。
输入错误、未授权、版本冲突分别返回 400、401/403、409。错误响应带 error 和 message。
