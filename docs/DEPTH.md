# 模块与边界

领域 AI/ML / 传统ML。浅滩堆置量大时须锁定第二车位。模型是极端随机树回归。

## 功能模块

| 模块 | 职责 | 子包 | 核心源码 | 独立验证 |
| --- | --- | --- | --- | --- |
| M1 | 单据接收与隔离 | reed_survey | `src/waterlot/reed_survey/service.py` `src/waterlot/reed_survey/contracts.py` | `tests/test_reed_survey.py` |
| M2 | 时点修订与回执切片 | ranger_cutoffs | `src/waterlot/ranger_cutoffs/service.py` `src/waterlot/ranger_cutoffs/contracts.py` | `tests/test_ranger_cutoffs.py` |
| M3 | 信号编码与样本分布 | fen_features | `src/waterlot/fen_features/service.py` `src/waterlot/fen_features/contracts.py` | `tests/test_fen_features.py` |
| M4 | 模型训练和单据估值 | biomass_forest | `src/waterlot/biomass_forest/service.py` `src/waterlot/biomass_forest/contracts.py` | `tests/test_biomass_forest.py` |
| M5 | 基线回验与拒识 | fen_replay | `src/waterlot/fen_replay/service.py` `src/waterlot/fen_replay/contracts.py` | `tests/test_fen_replay.py` |
| M6 | 工位和容量分派 | harvest_slots | `src/waterlot/harvest_slots/service.py` `src/waterlot/harvest_slots/contracts.py` | `tests/test_harvest_slots.py` |
| M7 | 渠道会计和历史效果回放 | haul_balance | `src/waterlot/haul_balance/service.py` `src/waterlot/haul_balance/contracts.py` | `tests/test_haul_balance.py` |
| M8 | 签发事务、重试与归档 | wetland_book | `src/waterlot/wetland_book/service.py` `src/waterlot/wetland_book/contracts.py` | `tests/test_wetland_book.py` |
| M9 | 当天进度回传、早晚班与重排裁决 | day_dispatch | `src/waterlot/day_dispatch/replan.py` `src/waterlot/day_dispatch/progress.py` `src/waterlot/day_dispatch/shifts.py` | `tests/test_day_dispatch.py` |

## 边界复核

| 编号 | 业务或模型后果 | 处理位置 | 验证用例 |
| --- | --- | --- | --- |
| TRAP-31 | 非有限标签会污染拟合 | `src/waterlot/biomass_forest/service.py` | `tests/test_biomass_forest.py::test_trap_31_nonfinite_training_target_is_rejected` |
| TRAP-32 | 常量读数导致缩放除零 | `src/waterlot/fen_features/service.py` | `tests/test_fen_features.py::test_trap_32_constant_signal_keeps_nonzero_scale` |
| TRAP-37 | 缺失和真实中位数不可混成一类 | `src/waterlot/fen_features/service.py` | `tests/test_fen_features.py::test_trap_37_missing_flag_has_its_own_feature` |
| TRAP-41 | 未来修订污染当时计划 | `src/waterlot/ranger_cutoffs/service.py` | `tests/test_ranger_cutoffs.py::test_trap_41_future_revision_is_not_visible` |
| TRAP-42 | 未成熟标签进训练窗 | `src/waterlot/ranger_cutoffs/service.py` | `tests/test_ranger_cutoffs.py::test_trap_42_training_label_at_cutoff_is_mature` |
| TRAP-43 | 未知类别静默自动派工 | `src/waterlot/fen_replay/service.py` | `tests/test_fen_replay.py::test_trap_43_unknown_cohort_cannot_be_automatically_dispatched` |
| TRAP-44 | 空校准桶显示假零 | `src/waterlot/fen_replay/service.py` | `tests/test_fen_replay.py::test_trap_44_empty_reliability_bins_have_no_fake_zero` |
| TRAP-51 | 相同冻结窗重复拟合漂移 | `src/waterlot/biomass_forest/service.py` | `tests/test_biomass_forest.py::test_trap_51_retraining_same_frozen_window_is_reproducible` |
| TRAP-54 | 批推理顺序影响个单结果 | `src/waterlot/biomass_forest/service.py` | `tests/test_biomass_forest.py::test_trap_54_batch_order_does_not_change_a_forecast` |
| TRAP-19 | 裁决顺序随输入排序变化 | `src/waterlot/harvest_slots/service.py` | `tests/test_harvest_slots.py::test_trap_19_priority_is_order_independent` |
| TRAP-23 | 隔离窗边界被重复归档 | `src/waterlot/ranger_cutoffs/service.py` | `tests/test_ranger_cutoffs.py::test_trap_23_embargo_membership_is_half_open` |
| TRAP-26 | 旧版本覆盖签发 | `src/waterlot/wetland_book/service.py` | `tests/test_wetland_book.py::test_trap_26_stale_version_preserves_signed_document` |
| TRAP-61 | 同份回传重试重复占车 | `src/waterlot/day_dispatch/progress.py` | `tests/test_day_dispatch.py::test_duplicate_receipt_replays_without_double_booking` |
| TRAP-62 | 新修订回退已开工工位与完成量 | `src/waterlot/day_dispatch/progress.py` | `tests/test_day_dispatch.py::test_completed_tonnes_and_started_flag_never_regress` |
| TRAP-63 | 重排失败覆盖上一版排期 | `src/waterlot/day_dispatch/replan.py` | `tests/test_day_dispatch.py::test_failed_replan_archives_candidate_but_keeps_last_version` |
| TRAP-64 | 已签发未开工班次被静默挤掉 | `src/waterlot/day_dispatch/replan.py` | `tests/test_day_dispatch.py::test_started_ticket_is_protected_and_wins_a_vehicle` |
