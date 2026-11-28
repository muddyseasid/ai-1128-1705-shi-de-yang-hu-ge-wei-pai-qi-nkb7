from dataclasses import replace
from math import isfinite

import pytest

from waterlot.biomass_forest.service import fit, estimate_reed_plot, estimate_reed_plot_batch
from waterlot.settings import CLASSIFIER, SIGNALS, TARGET_MAX


def test_trap_54_batch_order_does_not_change_a_forecast(harvest_round_desk):
    # TRAP-54
    live = list(harvest_round_desk.active_reed_plots.values())
    forward = estimate_reed_plot_batch(harvest_round_desk.hauling_estimate_model, live)
    reverse = {p.key: p.value for p in estimate_reed_plot_batch(harvest_round_desk.hauling_estimate_model, reversed(live))}
    for reed_plot, result in zip(live, forward, strict=True):
        direct = estimate_reed_plot(harvest_round_desk.hauling_estimate_model, reed_plot)
        assert result.key == reed_plot.key
        assert result.value == pytest.approx(reverse[reed_plot.key])
        assert result.value == pytest.approx(direct.value)


def test_effects_are_one_measurement_at_a_time(harvest_round_desk, visible):
    result = estimate_reed_plot(harvest_round_desk.hauling_estimate_model, visible, attribution=True)
    assert set(label for label, _ in result.effects) == {row[1] for row in SIGNALS}
    magnitudes = [abs(delta) for _, delta in result.effects]
    assert magnitudes == sorted(magnitudes, reverse=True)
    assert all(isfinite(delta) for delta in magnitudes)


def test_model_outcomes_in_declared_units(harvest_round_desk):
    outputs = estimate_reed_plot_batch(harvest_round_desk.hauling_estimate_model, harvest_round_desk.active_reed_plots.values())
    assert all(0 <= item.value <= TARGET_MAX for item in outputs)
    assert len({round(item.value, 5) for item in outputs}) >= 3
    assert all(0 <= item.hauling_estimate_baseline <= TARGET_MAX for item in outputs)


def test_empty_inputs_do_not_pass_to_estimator(harvest_round_desk):
    assert estimate_reed_plot_batch(harvest_round_desk.hauling_estimate_model, []) == ()
    with pytest.raises(ValueError, match='insufficient_fit_history'):
        fit(harvest_round_desk.reed_plot_population.hauling_estimate_training[:2])


def test_trap_31_nonfinite_training_target_is_rejected(harvest_round_desk):
    # TRAP-31
    reed_plot_history = list(harvest_round_desk.reed_plot_population.hauling_estimate_training[:80])
    sample = reed_plot_history[0]
    reed_plot_history[0] = replace(sample, weighbridge_note=replace(sample.weighbridge_note, value=float('nan')))
    with pytest.raises(ValueError, match='outcome_outside_target'):
        fit(reed_plot_history)


def test_unknown_cohort_falls_back_to_pooled_value(harvest_round_desk, visible):
    watch = replace(visible, access_class='未纳入校验类别')
    result = estimate_reed_plot(harvest_round_desk.hauling_estimate_model, watch)
    assert result.hauling_estimate_baseline == harvest_round_desk.hauling_estimate_model.pooled
    assert not result.feature_evidence.hauling_estimate_known_group


def test_trap_51_retraining_same_frozen_window_is_reproducible(harvest_round_desk, visible):
    # TRAP-51
    second = fit(harvest_round_desk.reed_plot_population.hauling_estimate_training)
    first_scored = estimate_reed_plot(harvest_round_desk.hauling_estimate_model, visible, attribution=True)
    second_scored = estimate_reed_plot(second, visible, attribution=True)
    assert first_scored.value == pytest.approx(second_scored.value)
    assert second.hauling_estimate_training_size == harvest_round_desk.hauling_estimate_model.hauling_estimate_training_size
    assert second.reed_plot_reference.reed_plot_scales == harvest_round_desk.hauling_estimate_model.reed_plot_reference.reed_plot_scales


def test_probe_keeps_units_and_respects_contract(harvest_round_desk, harvest_round_eligible):
    from waterlot.biomass_forest.service import hauling_estimate_sensitivity
    result = hauling_estimate_sensitivity(harvest_round_desk.hauling_estimate_model, harvest_round_eligible)
    assert result['base'] == estimate_reed_plot(harvest_round_desk.hauling_estimate_model, harvest_round_eligible).value
    assert result['key'] == harvest_round_eligible.key
    for series, (_, name, low, high), measured in zip(result['signals'], SIGNALS, harvest_round_eligible.values, strict=True):
        assert series['signal'] == name
        if measured is None:
            assert not series['samples']
            assert series['swing'] is None
            continue
        assert len(series['samples']) == 4
        for sample in series['samples']:
            assert low <= sample['value'] <= high
            assert 0 <= sample['forecast'] <= TARGET_MAX
            assert sample['shift'] == pytest.approx(sample['forecast'] - result['base'], abs=1e-5)


@pytest.mark.parametrize('fraction', [-1, 0, .51, float('nan')])
def test_probe_rejects_out_of_contract_perturbation(harvest_round_desk, harvest_round_eligible, fraction):
    from waterlot.biomass_forest.service import hauling_estimate_sensitivity
    with pytest.raises(ValueError, match='invalid_perturbation_fraction'):
        hauling_estimate_sensitivity(harvest_round_desk.hauling_estimate_model, harvest_round_eligible, (fraction,))


def test_worst_case_list_never_claims_cases_where_baseline_was_better(harvest_round_desk):
    from waterlot.biomass_forest.service import worst_cases
    results = worst_cases(harvest_round_desk.hauling_estimate_model, harvest_round_desk.reed_plot_population.habitat_check_holdout)
    assert len(results) <= 6
    assert all(row['miss'] > 0 for row in results)
    assert [row['miss'] for row in results] == sorted((row['miss'] for row in results), reverse=True)
    assert all(row['miss'] == round(abs(row['residual']), 3) for row in results)
    with pytest.raises(ValueError, match='invalid_failure_limit'):
        worst_cases(harvest_round_desk.hauling_estimate_model, harvest_round_desk.reed_plot_population.habitat_check_holdout, 0)


def test_no_fabricated_spot_group_is_accepted(harvest_round_desk):
    from waterlot.biomass_forest.service import spot_effect
    from waterlot.biomass_forest.spotcheck import group_effect
    with pytest.raises(ValueError, match='unknown_spot_group'):
        group_effect(harvest_round_desk.hauling_estimate_model, harvest_round_desk.active_reed_plots.values(), '不存在的分类')
    habitat_check_report = spot_effect(harvest_round_desk.hauling_estimate_model, harvest_round_desk.active_reed_plots.values(), next(iter(harvest_round_desk.active_reed_plots.values())).access_class)
    assert all(isinstance(item['mean_shift'], float) for item in habitat_check_report['groups'])
