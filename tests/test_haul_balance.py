from collections import Counter
from dataclasses import replace

import pytest

from waterlot.harvest_slots.service import prepare_harvest_round, propose_harvest_round_line
from waterlot.haul_balance.accounting import hauling_estimate_observed_risk, balance_harvest_round, settle_harvest_round
from waterlot.haul_balance.service import compare, harvest_round_replay_batches
from waterlot.settings import DEFAULT_BUDGET, EXPOSURE_LIMIT, HIGH_FIRST, TARGET_MAX


def actual_plan(harvest_round_desk, budget):
    harvest_round_capacity = harvest_round_desk.harvest_round_capacity(budget)
    choices = [propose_harvest_round_line(reed_plot, harvest_round_desk.forecasts[key], harvest_round_desk.ranger_amendment_window.ranger_amendment_frozen_at) for key, reed_plot in harvest_round_desk.active_reed_plots.items()]
    return prepare_harvest_round(choices, harvest_round_capacity), harvest_round_capacity


@pytest.mark.parametrize('available', [0, 1, 4, DEFAULT_BUDGET, 55, 150])
def test_conservation_and_channel_balances(harvest_round_desk, available):
    sheet, budget = actual_plan(harvest_round_desk, available)
    audit = balance_harvest_round(sheet, budget)
    counts = Counter(item.status for item in sheet.rows)
    assert audit['counts'] == {key: counts[key] for key in ('scheduled', 'held', 'queued')}
    assert audit['spent'] + audit['unused'] == available
    assert all(x + y + z == n for x, y, z, n in zip(audit['channels_used'], audit['channels_remaining'], audit['reserved'], audit['opening']))


def test_manual_overbooking_cannot_reconcile(harvest_round_desk):
    schedule, harvest_round_capacity = actual_plan(harvest_round_desk, DEFAULT_BUDGET)
    bad = replace(schedule, remaining=schedule.remaining + 1)
    with pytest.raises(ValueError, match='dispatch_capacity_mismatch'):
        balance_harvest_round(bad, harvest_round_capacity)


def test_channel_debit_mismatch_is_identified(harvest_round_desk):
    schedule, cap = actual_plan(harvest_round_desk, DEFAULT_BUDGET)
    modified = replace(schedule, harvest_round_unused_channels=(schedule.harvest_round_unused_channels[0] + 1, *schedule.harvest_round_unused_channels[1:]))
    with pytest.raises(ValueError, match='channel_balance_mismatch:0'):
        balance_harvest_round(modified, cap)


def test_loss_orientation_matches_business_meaning():
    assert hauling_estimate_observed_risk(0) == (0 if HIGH_FIRST else TARGET_MAX)
    assert hauling_estimate_observed_risk(TARGET_MAX) == (TARGET_MAX if HIGH_FIRST else 0)


def test_zero_budget_has_no_realized_priority_value(harvest_round_desk):
    harvest_round_comparison = compare(harvest_round_desk.hauling_estimate_model, harvest_round_desk.habitat_check_report, harvest_round_desk.reed_plot_population.habitat_check_holdout, harvest_round_desk.harvest_round_capacity(0))
    assert harvest_round_comparison.hauling_estimate_model.value == harvest_round_comparison.hauling_estimate_baseline.value == 0
    assert harvest_round_comparison.hauling_estimate_model.missed == harvest_round_comparison.hauling_estimate_model.exposed
    assert harvest_round_comparison.gained == harvest_round_comparison.lost == ()


def test_replay_never_compares_different_work_orders(harvest_round_desk):
    days = list(harvest_round_replay_batches(harvest_round_desk.hauling_estimate_model, harvest_round_desk.habitat_check_report, harvest_round_desk.reed_plot_population.habitat_check_holdout, harvest_round_desk.harvest_round_capacity(4)))
    assert len(days) > 1
    for harvest_round_candidate, prior, outcome in days:
        assert {row.propose_harvest_round_line.key for row in harvest_round_candidate.rows} == {row.propose_harvest_round_line.key for row in prior.rows} == set(outcome)
        assert settle_harvest_round(harvest_round_candidate, outcome).exposed == settle_harvest_round(prior, outcome).exposed


def test_unpaired_actual_does_not_silently_become_zero(harvest_round_desk):
    sheet, _ = actual_plan(harvest_round_desk, DEFAULT_BUDGET)
    with pytest.raises(ValueError, match='outcome_not_matched'):
        settle_harvest_round(sheet, {})


def test_held_high_value_is_visible_and_never_counted_as_caught(harvest_round_desk):
    sheet, _ = actual_plan(harvest_round_desk, 0)
    weighbridge_note_outcomes = {row.propose_harvest_round_line.key: (TARGET_MAX if HIGH_FIRST else 0) for row in sheet.rows}
    audit = settle_harvest_round(sheet, weighbridge_note_outcomes)
    assert audit.held_exposure > 0
    assert audit.exposed == len(sheet.rows) == audit.missed
    assert audit.value == audit.harvest_round_selected == 0


def test_district_spend_reconciles_with_the_total_and_separates_waiting_exposure(harvest_round_desk):
    harvest_round = harvest_round_desk.harvest_round(4)
    totals = harvest_round['districts']
    assert sum(value['spent'] for value in totals.values()) == harvest_round['audit']['spent']
    assert sum(value['held'] for value in totals.values()) == harvest_round['audit']['counts']['held']
    assert sum(value['queued'] for value in totals.values()) == harvest_round['audit']['counts']['queued']
    assert any(value['unserved_priority'] > 0 for value in totals.values())
    for channel, harvest_round_consumed in enumerate(harvest_round['audit']['channels_used']):
        assert sum(value['channel_use'][channel] for value in totals.values()) == harvest_round_consumed


def test_budget_curve_is_monotonic_in_capacity_and_uses_same_order_population(harvest_round_desk):
    from waterlot.haul_balance.service import harvest_round_budget_curve
    curve = harvest_round_budget_curve(harvest_round_desk.hauling_estimate_model, harvest_round_desk.habitat_check_report, harvest_round_desk.reed_plot_population.habitat_check_holdout, 25, 5)
    assert [row['budget'] for row in curve] == [0, 5, 10, 15, 20, 25]
    assert all(row['selected'] >= row['exposed'] - row['missed'] >= 0 for row in curve)
    with pytest.raises(ValueError, match='invalid_curve_range'):
        harvest_round_budget_curve(harvest_round_desk.hauling_estimate_model, harvest_round_desk.habitat_check_report, harvest_round_desk.reed_plot_population.habitat_check_holdout, 0, 5)


def test_channel_accounting_has_three_independent_ledgers(harvest_round_desk):
    from waterlot.haul_balance.audit import harvest_round_channel_summary
    harvest_round = harvest_round_desk.harvest_round()
    habitat_check_report = harvest_round_desk.harvest_round_channel_audit()
    total = harvest_round_desk.harvest_round_capacity(harvest_round['budget'])
    assert {item['channel'] for item in habitat_check_report['channels']} == {'primary','secondary','transport'}
    assert all(item['used'] + item['remaining'] + item['reserved'] == item['opening'] for item in habitat_check_report['channels'])
    assert [item['opening'] for item in habitat_check_report['channels']] == list(total.harvest_round_channels)


def test_exposure_per_group_does_not_mix_observed_groups(harvest_round_desk):
    from waterlot.haul_balance.audit import hauling_estimate_exposure_by_group
    from waterlot.harvest_slots.service import prepare_harvest_round, propose_harvest_round_line
    choices = [propose_harvest_round_line(row, harvest_round_desk.forecasts[key], harvest_round_desk.ranger_amendment_window.ranger_amendment_frozen_at) for key,row in list(harvest_round_desk.active_reed_plots.items())[:18]]
    sheet = prepare_harvest_round(choices, harvest_round_desk.harvest_round_capacity(12))
    weighbridge_note_outcomes = {row.propose_harvest_round_line.key: 1.0 for row in sheet.rows}
    habitat_check_report = hauling_estimate_exposure_by_group(sheet.rows, weighbridge_note_outcomes)
    assert sum(item['orders'] for item in habitat_check_report.values()) == 18
    assert all(item['accepted'] <= item['orders'] for item in habitat_check_report.values())
    assert all(-1e-6 <= item['share'] <= 1 for item in habitat_check_report.values())
    assert sum(item['accepted'] for item in habitat_check_report.values()) == len(sheet.harvest_round_selected())


def test_negative_wait_window_or_release_before_availability_is_refused():
    from waterlot.haul_balance.audit import decision_lag, order_key
    from datetime import datetime, timezone
    with pytest.raises(ValueError, match='negative_dispatch_window'):
        order_key(1, -1, 'bad')
    with pytest.raises(ValueError, match='release_before_availability'):
        decision_lag(datetime(2026,10,1,tzinfo=timezone.utc), datetime(2026,9,30,tzinfo=timezone.utc))
    assert order_key(2, 4, 'b') < order_key(1, 1, 'a')
