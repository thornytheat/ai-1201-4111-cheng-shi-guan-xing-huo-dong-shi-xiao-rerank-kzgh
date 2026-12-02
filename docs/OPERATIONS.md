# 城市观星活动时效重排运行演练

当社区天文活动策划员验证一次变更时，先用命令行运行 `PYTHONPATH=src python3 -m sky_calendar demo`，核对初始回执和异常回执的 `release` 与 `state`。正常请求为 `moom viewing`。云量事件升高后，回执提示核对天空状态。

随后启动容器并调用 `/api/sky/schedule`。用样例请求确认当前版本和 `observation_slot`，再用管理员凭据发布 `sample_data/amendment.json`。正常场景返回 `observation-sequenced`。样例事故后预期状态为 `check-cloud-cover`，恢复请求预期为 `observation-sequenced`。

完成时，检查正常与事故状态的原因和观测版本都能对账。重新启动同一数据目录，确认服务继续读取最后版本。遇到 409 时先读取 `/healthz`，审查操作的版本与标识再决定重试。
