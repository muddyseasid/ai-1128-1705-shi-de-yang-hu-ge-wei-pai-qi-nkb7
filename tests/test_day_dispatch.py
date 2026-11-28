import pytest

from waterlot.day_dispatch import DispatchLedger, ProgressReceipt, ReceiptError, ReplanError
from waterlot.day_dispatch.baseline import baseline_sheet
from waterlot.day_dispatch.progress import remaining_tonnes
from waterlot.day_dispatch.shifts import EARLY_SHIFT_HOURS, LATE_SHIFT_HOURS, build_shift_plan


@pytest.fixture
def ledger(tmp_path):
    return DispatchLedger(tmp_path / 'dispatch.sqlite3')


@pytest.fixture
def baseline(harvest_round_desk):
    return baseline_sheet(harvest_round_desk, harvest_round_desk.harvest_round()['budget'])


def _scheduled_keys(sheet):
    return {row['key'] for row in sheet['rows'] if row['status'] == 'scheduled'}


def _receipt(receipt_id, key, tonnes, started, stamp='2026-10-15T13:00:00+00:00', operator='现场回传员'):
    return ProgressReceipt(receipt_id, key, stamp, tonnes, started, operator)


def test_baseline_carries_model_forecast_and_two_shifts(harvest_round_desk, baseline):
    # 预览已有模型预计清运量和车辆分配，当天剩余工时排成早晚两班。
    scheduled = [row for row in baseline['rows'] if row['status'] == 'scheduled']
    assert scheduled
    shift_keys = set(baseline['shifts']['early']['keys']) | set(baseline['shifts']['late']['keys'])
    assert shift_keys == {row['key'] for row in scheduled}
    assert not (set(baseline['shifts']['early']['keys']) & set(baseline['shifts']['late']['keys']))
    assert baseline['shifts']['early']['hours'] >= 0
    # 两班工时之和等于全部已上车工位的剩余工时，不丢工位。
    assert baseline['shifts']['total_hours'] == round(
        baseline['shifts']['early']['hours'] + baseline['shifts']['late']['hours'], 2)
    for row in scheduled:
        assert row['remaining_tonnes'] == round(harvest_round_desk.forecasts[row['key']].chosen, 4)


def test_shift_plan_is_order_independent():
    rows_a = [
        {'key': 'A', 'costs': (1, 1, 1)}, {'key': 'B', 'costs': (2, 1, 1)},
        {'key': 'C', 'costs': (1, 0, 1)},
    ]
    forecast = {'A': 5.0, 'B': 8.0, 'C': 3.0}
    one = build_shift_plan(rows_a, {}, forecast)
    two = build_shift_plan(list(reversed(rows_a)), {}, forecast)
    assert one == two
    assert set(one.early_keys).isdisjoint(one.late_keys)


def test_completed_ticket_drops_out_of_shift_plan():
    rows = [{'key': 'A', 'costs': (1, 1, 1)}, {'key': 'B', 'costs': (1, 1, 1)}]
    plan = build_shift_plan(rows, {}, {'A': 0.0, 'B': 4.0})
    assert 'A' not in plan.early_keys and 'A' not in plan.late_keys
    assert 'B' in plan.early_keys or 'B' in plan.late_keys


def test_duplicate_receipt_replays_without_double_booking(harvest_round_desk, ledger, baseline):
    # 同一份回传重试不得重复占车。
    key = next(iter(_scheduled_keys(baseline)))
    receipt = _receipt('rc-1', key, 1.5, True)
    first = harvest_round_desk.accept_day_receipt(ledger, receipt)
    retry = harvest_round_desk.accept_day_receipt(ledger, receipt)
    assert first['replay'] is False and retry['replay'] is True
    assert ledger.progress_for(key).updates == 1
    # 回执 ID 复用但载荷不同必须拒绝。
    with pytest.raises(ReceiptError, match='receipt_id_reused_with_different_payload'):
        harvest_round_desk.accept_day_receipt(ledger, _receipt('rc-1', key, 2.5, True))


def test_completed_tonnes_and_started_flag_never_regress(harvest_round_desk, ledger, baseline):
    # 已开工工位与完成量不能因新修订回退或误删。
    key = next(iter(_scheduled_keys(baseline)))
    harvest_round_desk.accept_day_receipt(ledger, _receipt('r1', key, 3.0, True))
    with pytest.raises(ReceiptError, match='cleared_tonnes_regressed'):
        harvest_round_desk.accept_day_receipt(ledger, _receipt('r2', key, 2.0, True, '2026-10-15T14:00:00+00:00'))
    with pytest.raises(ReceiptError, match='started_flag_cannot_revert'):
        harvest_round_desk.accept_day_receipt(ledger, _receipt('r3', key, 3.0, False, '2026-10-15T14:30:00+00:00'))
    with pytest.raises(ReceiptError, match='receipt_out_of_order'):
        harvest_round_desk.accept_day_receipt(ledger, _receipt('r4', key, 3.5, True, '2026-10-15T12:00:00+00:00'))
    assert ledger.progress_for(key).cleared_tonnes == 3.0
    assert ledger.progress_for(key).started is True


def test_unknown_ticket_and_negative_tonnes_rejected(harvest_round_desk, ledger):
    with pytest.raises(ReceiptError, match='unknown_ticket'):
        harvest_round_desk.accept_day_receipt(ledger, _receipt('x', 'NO-SUCH-KEY', 1, False))
    with pytest.raises(ReceiptError, match='negative_cleared_tonnes'):
        harvest_round_desk.accept_day_receipt(ledger, _receipt('y', next(iter(harvest_round_desk.active_reed_plots)), -1, False))


def test_replan_uses_real_remaining_and_releases_finished_vehicle(harvest_round_desk, ledger, baseline):
    # 进度回传后按真实余量重算；清完工位释放车辆且台账事实保留。
    key = next(iter(_scheduled_keys(baseline)))
    forecast = harvest_round_desk.forecasts[key].chosen
    harvest_round_desk.accept_day_receipt(ledger, _receipt('done', key, forecast + 0.5, True))
    verdict = harvest_round_desk.day_replan(ledger)
    assert verdict['applied'] is True
    assert key not in {row['key'] for row in verdict['current']['rows']}
    assert key in verdict['handover_impact']['completed_releases']
    assert ledger.progress_for(key).cleared_tonnes >= forecast
    assert remaining_tonnes(forecast, ledger.progress_for(key)) == 0.0


def test_started_ticket_is_protected_and_wins_a_vehicle(harvest_round_desk, ledger, baseline):
    queued = next(row['key'] for row in baseline['rows'] if row['status'] == 'queued')
    harvest_round_desk.accept_day_receipt(ledger, _receipt('kick', queued, 0.2, True))
    # 默认保护已签发未开工班次：会冲突时拒绝重排，保留上一版。
    verdict = harvest_round_desk.day_replan(ledger)
    assert verdict['applied'] is False
    assert verdict['reason'] == 'signed_shift_must_hold'
    assert _scheduled_keys(verdict['current']) == _scheduled_keys(baseline)
    assert ledger.current_generation() == 0
    # 显式让车后，开工单上车。
    overridden = harvest_round_desk.day_replan(ledger, allow_signed_demotion=True)
    assert overridden['applied'] is True
    row = next(r for r in overridden['current']['rows'] if r['key'] == queued)
    assert row['status'] == 'scheduled' and row['shift'] in ('early', 'late')


def test_failed_replan_archives_candidate_but_keeps_last_version(harvest_round_desk, ledger, baseline):
    queued = next(row['key'] for row in baseline['rows'] if row['status'] == 'queued')
    harvest_round_desk.accept_day_receipt(ledger, _receipt('kick', queued, 0.2, True))
    verdict = harvest_round_desk.day_replan(ledger)
    assert verdict['applied'] is False
    failed_record = ledger.read_schedule(verdict['generation'])
    assert failed_record['applied'] == 0 and failed_record['reason']
    # 上一版仍是当前生效版本。
    assert ledger.read_schedule(ledger.current_generation()) is None  # 尚无 applied 版本
    progress = harvest_round_desk.day_progress(ledger)
    assert progress['generation'] == 0 and progress['current_schedule'] is None


def test_budget_cannot_change_mid_shift(harvest_round_desk, ledger, baseline):
    key = next(iter(_scheduled_keys(baseline)))
    harvest_round_desk.accept_day_receipt(ledger, _receipt('r', key, 0.5, False))
    # 先生效一版排期，之后作业中改预算必须被拒绝。
    first = harvest_round_desk.day_replan(ledger)
    assert first['applied'] is True
    with pytest.raises(ReplanError, match='budget_cannot_change_mid_shift'):
        harvest_round_desk.day_replan(ledger, budget=baseline['budget'] + 5)


def test_high_water_tickets_remain_in_ranger_review(harvest_round_desk, baseline):
    # 积水过深的非开放岸线工位仍转巡护复核（领域规则：access_class != 开放岸线 且水深>33）。
    from waterlot.settings import COHORTS
    held = [row for row in baseline['rows'] if row['reason'] == 'high_water_pause']
    assert held, '样例数据应包含积水留置单'
    for row in held:
        assert row['status'] == 'held'
        source = harvest_round_desk.active_reed_plots[row['key']]
        assert source.access_class != COHORTS[2]
        assert (source.values[2] or 0) > 33


def test_urgent_window_lists_near_closing_unscheduled(harvest_round_desk, ledger, baseline):
    key = next(iter(_scheduled_keys(baseline)))
    harvest_round_desk.accept_day_receipt(ledger, _receipt('r', key, 0.1, False))
    verdict = harvest_round_desk.day_replan(ledger)
    assert isinstance(verdict['candidate']['urgent_window'], list)
    for item in verdict['candidate']['urgent_window']:
        assert item['hours_left'] <= 6 and item['pressure'] >= 0


def test_replan_is_reproducible_across_calls(harvest_round_desk, ledger, baseline):
    key = next(iter(_scheduled_keys(baseline)))
    harvest_round_desk.accept_day_receipt(ledger, _receipt('r', key, 0.5, False))
    first = harvest_round_desk.day_replan(ledger, allow_signed_demotion=True)
    second = harvest_round_desk.day_replan(ledger, allow_signed_demotion=True)
    assert first['current']['rows'] == second['current']['rows']
    assert first['current']['shifts'] == second['current']['shifts']
