# 城市观星活动时效重排接口与数据

按校正观测用语和地理覆盖召回，预测以事件时钟判定，排序兼顾更新、观测主题和新活动。

## 请求与回复

`POST /api/sky/schedule` 传入 `query`、整数 Unix 秒 `at`、可选 `request_id`、`limit`、`revision`、`previous` 和 `options`。`site` 选择查询区，示例用 `hilltop`。`options.night_observing_need` 可加边界条件。`viewing_target_filter` 只能选择发布配置登记的来源。完整可运行请求在 `sample_data/request.json`。

输出结果包含判定时刻、发布版、当前生效版、状态、候选脱落原因与结果凭据。每个 `observation_slot` 都指向明确的行版本。业务测量字段可随记录携带 `clear_sky_pct`、`approach_minutes`、`instrument_magnification`、`light_adaptation_minutes`。额外计算值 `forecast_clear_minutes` 的单位是 `minutes`，并注明规则版本和参与计算的观察批次。

搜索尽量使用发布版与请求时刻确定的输入。相同请求标识携带不同内容或跨当前版本重放时返回 409。分页游标随目录版本失效。问答引用以 Unicode 字符位置切取原文。

## 补位单

带上已发出的观星回执回到同一入口即可改期：`previous` 填上一张回执的 `request_id` 或回执凭据 `receipt`，`request_id` 填写本次改期。服务只为该回执的签发者开单，回执不属于当前调用者时返回 403 `receipt-not-owned`，找不到回执返回 404 `unknown-receipt`。

补位单沿用同一套合格性筛选重新推荐场次，并额外保证：

- 同一 `starts_at` 的活动不会同时进入补位单；
- 原单场次如果仍可报名，优先原样保留（`retained`）；
- 原场停办时改排到可参加的替场（`rescheduled`）；
- 确实补不上的原场记为 `unfilled`，并给出原因。

回复里的 `backfill` 是本次改期的账本：`original_request_id` 指向原回执，`results` 按原回执顺序逐场给出 `original_slot`、`original_caption`、`original_starts_at` 与改期结果 `status` / `result` / `outcome`（三者为同一取值）、`entry_slot`、`session_caption`、`family`、`starts_at`、`row_version` 和 `reason`。`retained`、`rescheduled`、`unfilled` 是三类原场标识列表。`reason` 取 `original-session-open`、`replacement-assigned`、`original-unavailable`、`start-time-collision`、`order-capacity`、`no-available-replacement`。

一次改期只开一张补位单：目录之后即使有新版本，用同一 `request_id` 与同一 `previous` 重试仍返回当次发出的补位单，不会重复开单；换别的社团凭同一 `request_id` 重试会被拒绝。

## 发布与查询状态

持久化采用SQLite WAL 增量链和逐记录倒排变更。`base` 控制预期版本，`operation_id` 使写入可重试。`upsert` 写入完整行，`remove` 从目录中撤下，`ban` 是不可由回滚恢复的撤销。`settings` 是合并进版本配置的完整顶层字段集合。普通有效窗口统一使用左闭右开区间。`POST /api/rollbacks` 需要 `base`、`to` 与 `operation_id`，回滚生成新版本。

`GET /healthz` 返回就绪状态和版本。`GET /routes` 返回已启用接口。读取请求须用 `application/json`，变更通过环境变量配置的操作员凭据授权。成功为 200，校验错误包含 `error` 与 `message`，过期游标和状态冲突为 409。
