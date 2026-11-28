# 签发和排查

1. `GET /api/inbox` 确认隔离原因，`GET /api/model/backcheck` 检查历史表现。
2. `GET /api/plan` 获取待签发计划。在候补和留置中抽查单据去向，核对 `opening = used + remaining + reserved`。
3. 按预览内容原样提交 `budget` 和 `document`，把读到的登记 `version` 填入 `expected_version`。`operator` 填当班签发人。重新提交同一份计划返回原版本和 `replay=true`，使用旧台账请求签发另一份计划返回 409。
4. `GET /api/releases/版本号` 读取实际落库结果。生成 CSV 可用 `docker compose exec -T app python -m waterlot.cli plan --export /tmp/plan.csv`。导出包含签发范围外的候补和留置行。
5. `docker compose down` 停止服务。卷 `register` 保留签发版本，本地服务监听环回地址，适合演练和评测。

## 当天进度回传与早晚班重排

1. `GET /api/day/baseline` 预览模型预计清运量、车辆分配和早/晚两班工时；该基线与 `GET /api/plan` 同源。
2. 现场每完成一段就 `POST /api/day/receipts`，回传 `receipt_id`、单据 `key`、累计 `cleared_tonnes`、是否 `started`。同 `receipt_id` 重试返回 `replay=true`，不会二次占车；完成量回退、开工标记抹除、时间倒流均按 422 退回。
3. `POST /api/day/replan` 按真实余量重算：已清完工位释放车辆，已开工工位优先锁车。系统按封窗余量（`urgent_window`）、可让车辆（`releasable_vehicles`）和交接影响（`handover_impact`）裁决。
4. 若重排会挤掉已签发未开工班次，默认 `applied=false` 且原因 `signed_shift_must_hold`，当前生效版本不变；被否候选仍以 `applied=0` 留痕。值班长确认可让车时带 `allow_signed_demotion=true` 重提。作业中变更预算直接 409。
5. `GET /api/day/progress` 回读台账与当前版本，`GET /api/day/schedules/{generation}` 按版本回读；积水过深单始终保持 `held/high_water_pause` 转巡护复核。

CLI 对应 `day-baseline`、`day-receipt`、`day-replan`、`day-progress` 四个子命令，状态写入与签发台账同目录的 `dispatch.sqlite3`。
