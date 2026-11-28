# 湿地养护割苇排期

郊野公园养护站用这套服务处理待决单据。按预计搬运量安排分区作业，保护候鸟禁入区。模型采用极端随机树回归，预估「预计清运吨数」，派工阶段执行「浅滩堆置量大时须锁定第二车位」。巡护封控区留置复核，原单号与版本保留在台账中。

## 从样例单据走一遍

```sh
docker compose up -d --build --wait
docker compose exec -T app python -m waterlot.cli plan --summary
docker compose exec -T app pytest -q
```

运行 `docker compose exec -T app python -m waterlot.cli --help` 查看业务命令。按下方接口回读待办、预览和签发。

## 接口

| 路径 | 结果 |
| --- | --- |
| `GET /healthz` | 进程状态、可见单据和登记版本 |
| `GET /api/inbox` | 来源摘要、冲突隔离行和迟到排除统计 |
| `POST /api/inbox/check` | 校验外部 CSV 文本，返回可接受和隔离数量 |
| `GET /api/plan?budget=0` | 零额度演练，留置保留，合规单转候补 |
| `GET /api/tickets/{key}` | 业务读数、点时版本、模型估值和退回原因 |
| `GET /api/model/backcheck` | 留出窗与历史中位数或正例率基线对照 |
| `GET /api/plan.csv` | 导出全量去向 |
| `POST /api/releases` | 提交 `budget`、`document`、`expected_version`、`operator` 签发 |
| `GET /api/releases/{version}` | 固定版本的完整计划 |
| `GET /api/day/baseline` | 模型预计清运量、车辆分配与早晚两班预览 |
| `GET /api/day/progress` | 进度台账与当前生效排期版本回读 |
| `POST /api/day/receipts` | 现场进度回传，按 `receipt_id` 幂等去重 |
| `POST /api/day/replan` | 按真实余量重算并裁决重排，失败保留上一版 |
| `GET /api/day/schedules/{generation}` | 固定版本排期（含被拒绝候选）回读 |

[数据与模型约定](docs/SPEC.md) · [模块与边界](docs/DEPTH.md) · [运行和签发](docs/OPERATIONS.md) · [样例数据](sample_data/README.md)。
