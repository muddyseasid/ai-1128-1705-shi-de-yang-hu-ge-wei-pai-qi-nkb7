from dataclasses import replace

import pytest

from waterlot.biomass_forest.service import estimate_reed_plot
from waterlot.fen_replay.service import replay_harvest_round, review_hauling_estimate
from waterlot.fen_replay.validation import hauling_estimate_calibration_bins, hauling_estimate_error_band, loss
from waterlot.settings import CLASSIFIER, QUANTILE, TARGET_MAX


def test_trap_44_empty_reliability_bins_have_no_fake_zero(harvest_round_desk):
    # TRAP-44
    calibration = hauling_estimate_calibration_bins([])
    assert len(calibration) == 5
    assert all(item['size'] == 0 for item in calibration)
    assert all(item['predicted'] is None and item['observed'] is None for item in calibration)
    assert sum(item['size'] for item in harvest_round_desk.habitat_check_report.reliability) == len(harvest_round_desk.reed_plot_population.habitat_check_holdout)


def test_sample_too_small_for_release_quality(harvest_round_desk, visible):
    tiny = replay_harvest_round(harvest_round_desk.hauling_estimate_model, harvest_round_desk.reed_plot_population.habitat_check_holdout[:2])
    assert not tiny.usable
    assert tiny.reason == 'holdout_too_small'
    assert tiny.overall.count == 2
    habitat_check = review_hauling_estimate(visible, estimate_reed_plot(harvest_round_desk.hauling_estimate_model, visible), tiny)
    assert habitat_check.fallback
    assert 0 <= habitat_check.lower <= habitat_check.chosen <= habitat_check.upper <= TARGET_MAX


def test_trap_43_unknown_cohort_cannot_be_automatically_dispatched(harvest_round_desk, visible):
    # TRAP-43
    unknown = replace(visible, access_class='迁入待验')
    hauling_estimate = estimate_reed_plot(harvest_round_desk.hauling_estimate_model, unknown)
    result = review_hauling_estimate(unknown, hauling_estimate, harvest_round_desk.habitat_check_report)
    assert result.requires_review
    assert result.fallback == 'unknown_or_sparse_cohort'
    assert result.chosen == hauling_estimate.hauling_estimate_baseline


def test_two_missing_signals_route_to_manual_review(harvest_round_desk, harvest_round_eligible):
    reed_plot = replace(harvest_round_eligible, values=(None, None, harvest_round_eligible.values[-1]))
    hauling_estimate = estimate_reed_plot(harvest_round_desk.hauling_estimate_model, reed_plot)
    evidence = review_hauling_estimate(reed_plot, hauling_estimate, harvest_round_desk.habitat_check_report)
    assert evidence.fallback == 'insufficient_readings'
    assert evidence.requires_review is True


def test_report_compares_against_the_same_holdout(harvest_round_desk):
    backtest = harvest_round_desk.habitat_check_report
    assert sum(group.count for group in backtest.groups.values()) == backtest.overall.count
    assert backtest.overall.hauling_estimate_error >= 0
    assert backtest.overall.hauling_estimate_baseline_error > 0
    assert backtest.usable
    assert backtest.overall.hauling_estimate_error < backtest.overall.hauling_estimate_baseline_error


def test_non_symmetric_quantile_loss_or_symmetric_baseline():
    under, over = loss(1.0, .5), loss(.5, 1.0)
    if QUANTILE is None:
        assert under == over == (.25 if CLASSIFIER else .5)
    else:
        assert under == pytest.approx(.425)
        assert over == pytest.approx(.075)


def test_uncertainty_band_uses_order_statistic():
    assert hauling_estimate_error_band([]) is None
    assert hauling_estimate_error_band([7, 1, 4, 2], .5) == 4
    assert hauling_estimate_error_band([.2], .9) == .2


def test_extreme_probabilities_land_in_last_bin(harvest_round_desk, visible):
    predicted = replace(estimate_reed_plot(harvest_round_desk.hauling_estimate_model, visible), value=TARGET_MAX)
    bins = hauling_estimate_calibration_bins([(TARGET_MAX, predicted)])
    assert bins[-1]['size'] == 1
    assert bins[-1]['observed'] == TARGET_MAX
    assert bins[-1]['predicted'] == TARGET_MAX


def test_replace_gate_names_each_blocker_instead_of_boole(harvest_round_desk):
    from waterlot.fen_replay.service import ranger_book_eligibility
    assert not ranger_book_eligibility(harvest_round_desk.habitat_check_report)['blocked']
    weak = replace(harvest_round_desk.habitat_check_report, overall=replace(harvest_round_desk.habitat_check_report.overall, hauling_estimate_error=harvest_round_desk.habitat_check_report.overall.hauling_estimate_baseline_error + 1))
    gate = ranger_book_eligibility(weak)
    assert gate['blocked'] and 'model_worse_than_historical_baseline' in gate['reasons']
    assert gate['count'] == weak.overall.count
    assert gate['model_loss'] == weak.overall.hauling_estimate_error
    assert gate['baseline_loss'] == weak.overall.hauling_estimate_baseline_error
