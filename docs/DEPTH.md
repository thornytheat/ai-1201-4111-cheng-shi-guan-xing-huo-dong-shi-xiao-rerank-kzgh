# 城市观星活动时效重排业务模块和回归

- 领域为 AI/ML - 搜索与推荐。
- 社区天文活动策划员由开放望远镜观测场次生成按观测主题与云量时效编排的场次单。
- 状态路径为 站点时段版 → 可报名观测场 → 时效与云量 → 观测主题配额编排。

## 功能模块

| 模块 | 工作内容 | 入口 | 核心文件 | 测试 |
| --- | --- | --- | --- | --- |
| M1 观星发布簿 | 观星发布簿 | `/api/sky/schedule` | `src/sky_calendar/observing_releases/contracts.py` `src/sky_calendar/observing_releases/index_storage.py` `src/sky_calendar/observing_releases/service.py` | `tests/test_observing_releases.py` |
| M2 观测目标词 | 观测目标词 | `/api/sky/schedule` | `src/sky_calendar/celestial_terms/contracts.py` `src/sky_calendar/celestial_terms/formulation.py` `src/sky_calendar/celestial_terms/service.py` | `tests/test_celestial_terms.py` |
| M3 主题和地理召回 | 主题和地理召回 | `/api/sky/schedule` | `src/sky_calendar/viewing_routes/contracts.py` `src/sky_calendar/viewing_routes/matching.py` `src/sky_calendar/viewing_routes/service.py` | `tests/test_viewing_routes.py` |
| M4 日落后活动窗口 | 日落后活动窗口 | `/api/sky/schedule` | `src/sky_calendar/twilight_slots/contracts.py` `src/sky_calendar/twilight_slots/conditions.py` `src/sky_calendar/twilight_slots/service.py` | `tests/test_twilight_slots.py` |
| M5 云量及更新时效 | 云量及更新时效 | `/api/sky/schedule` | `src/sky_calendar/sky_decay/contracts.py` `src/sky_calendar/sky_decay/observations.py` `src/sky_calendar/sky_decay/service.py` | `tests/test_sky_decay.py` |
| M6 观测主题打散 | 观测主题打散 | `/api/sky/schedule` | `src/sky_calendar/astronomy_mix/contracts.py` `src/sky_calendar/astronomy_mix/selection.py` `src/sky_calendar/astronomy_mix/service.py` | `tests/test_astronomy_mix.py` |
| M7 场次编排 | 场次编排 | `/api/sky/schedule` | `src/sky_calendar/observing_sequence/contracts.py` `src/sky_calendar/observing_sequence/receipt.py` `src/sky_calendar/observing_sequence/service.py` | `tests/test_observing_sequence.py` |
| M8 补位改期 | 凭已发回执重排可参加场次 | `/api/sky/schedule` | `src/sky_calendar/observing_sequence/backfill.py` `src/sky_calendar/observing_sequence/service.py` `src/sky_calendar/observing_releases/service.py` | `tests/test_backfill_order.py` |

## 边界条件与证据

| 类型 | 触发 | 影响 | 处理 | 处理位置 | 测试 |
| --- | --- | --- | --- | --- | --- |
| TRAP-61 | 他人回执或已发回执被误用 | 越权改期、重复开单 | 只认签发者并复用同一张补位单 | `src/sky_calendar/observing_releases/service.py` | `tests/test_backfill_order.py::TestBackfillOrder::test_receipt_is_required_and_belongs_to_the_same_team` |
| TRAP-62 | 替场与原场同时开场 | 补位单内同场冲突 | 指派时按开场时间互斥 | `src/sky_calendar/observing_sequence/backfill.py` | `tests/test_backfill_order.py::TestBackfillOrder::test_sessions_that_start_together_never_share_one_order` |
| TRAP-63 | 原场停办只剩冲突替场 | 保住双筒就得换主题，保住月坑就得重排 | 分层权重求最优指派并逐场记账 | `src/sky_calendar/observing_sequence/backfill.py` | `tests/test_backfill_order.py::TestBackfillOrder::test_keeping_binoculars_moves_the_theme_to_another_session` |
| TRAP-64 | 目录更新后重试改期 | 重复开单或丢回执 | 改期回执冻结到当次发布并允许跨版本重放 | `src/sky_calendar/observing_releases/service.py` | `tests/test_backfill_order.py::TestBackfillOrder::test_retry_after_catalog_update_reuses_the_same_backfill_order` |
| TRAP-54 | 发布版本与倒排错配 | 变更后历史版误用新倒排 | 按历史版本读取索引并验证回滚 | `src/sky_calendar/observing_releases/index_storage.py` | `tests/test_observing_releases.py::TestReleaseLedger::test_release_restores_previous_postings` |
| TRAP-45 | Unicode 展开偏移 | 用归一化字符位置切原文 | 保留原始字符区间 | `src/sky_calendar/celestial_terms/formulation.py` | `tests/test_celestial_terms.py::TestQueryIntake::test_offsets_point_back_to_original_input` |
| TRAP-53 | 批次内输入顺序变化 | 同一个检索被同批其他记录影响 | 按独立查询评分并确定性打破并列 | `src/sky_calendar/viewing_routes/matching.py` | `tests/test_viewing_routes.py::TestRetrieval::test_permuting_visible_records_keeps_same_order` |
| TRAP-44 | 异常行污染候选 | 无效时钟越过资格筛选 | 逐条掩码和记录原因 | `src/sky_calendar/twilight_slots/conditions.py` | `tests/test_twilight_slots.py::TestEligibility::test_malformed_dates_are_masked_independently` |
| TRAP-42 | 观察数据发生在请求以后 | 未来记录抬高线上值 | 观测和接收时间同时对齐 | `src/sky_calendar/sky_decay/observations.py` | `tests/test_sky_decay.py::TestOperationalSignals::test_invalid_source_clock_is_excluded` |
| TRAP-32 | 无效排序数值 | NaN 破坏顺序和 JSON | 在排序前拦截非有限值 | `src/sky_calendar/astronomy_mix/selection.py` | `tests/test_astronomy_mix.py::TestLiveSelection::test_irrelevant_numeric_outlier_does_not_propagate` |
| TRAP-19 | 异常发布中的业务前置条件 | 按正常流程继续下发项目 | 输出领域兜底或对应经核验的备用估算 | `src/sky_calendar/observing_sequence/receipt.py` | `tests/test_observing_sequence.py::TestIssuedResult::test_malformed_input_yields_an_auditable_fallback` |
