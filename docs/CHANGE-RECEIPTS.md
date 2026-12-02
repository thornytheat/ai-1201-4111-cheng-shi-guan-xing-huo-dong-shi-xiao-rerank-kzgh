# 城市观星活动时效重排变更回执

`sample_data/request.json` 是完整查询实例。`sample_data/field_catalog.json` 包含初始目录和演练变更。选择任一已记录的行更正，会在后续回执里看到该行的新版本。

运维需要对比 `telescope_session` 数据时，先查看 `release`、`live_release` 和记录的 `row_version`，再检查观察证据的 `rules_revision`。目录回滚可以恢复正常旧索引，永久撤回保持生效。

## 补位单回执

改期请求的输入是原回执，输出是一张新回执。对账分三步：

1. 用 `backfill.original_request_id` 找回原单，逐条比对 `backfill.results` 的 `original_slot` 与原单 `items` 的 `observation_slot`，两者顺序与数量一致；
2. 每条结果的 `status` 说明这一场是保留、改排还是未补上；改排时 `entry_slot` 指向 `items` 里的新 `observation_slot`，并带上该行当前的 `row_version`；
3. `items` 中出现的每个 `observation_slot` 恰好对应一条结果，且 `starts_at` 互不相同。

`unfilled` 的原场会同时计入 `reasons`（如 `start-time-collision`、`original-unavailable`），便于交接时说明缺口。目录演进后用同一 `request_id` 重试改期，拿到的仍是当次发出的补位单；对比 `release` 与 `live_release` 可确认回执冻结在哪个发布版。
