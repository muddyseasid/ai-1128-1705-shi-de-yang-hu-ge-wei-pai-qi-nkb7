from dataclasses import replace

import pytest

from waterlot.fen_features.scaling import reed_plot_percentile, reed_plot_scale_for
from waterlot.fen_features.service import describe_hauling_estimate_inputs, encode_reed_plot, fit_reed_plot_reference
from waterlot.settings import COHORTS, SIGNALS


def test_trap_32_constant_signal_keeps_nonzero_scale():
    # TRAP-32
    name, _, minimum, maximum = SIGNALS[1]
    estimate_reed_plot = reed_plot_scale_for([minimum] * 10, SIGNALS[1])
    assert estimate_reed_plot.span > 0
    assert estimate_reed_plot.position(minimum) == 0
    assert estimate_reed_plot.position(maximum) > 0
    assert estimate_reed_plot.lower == minimum == estimate_reed_plot.upper


def test_trap_37_missing_flag_has_its_own_feature(harvest_round_desk, visible):
    # TRAP-37
    ref = harvest_round_desk.hauling_estimate_model.reed_plot_reference
    blank = replace(visible, values=(None, *visible.values[1:]))
    refilled = replace(visible, values=(ref.reed_plot_scales[0].center, *visible.values[1:]))
    a, b = encode_reed_plot(ref, blank), encode_reed_plot(ref, refilled)
    assert a.vector[0] == b.vector[0] == 0
    assert a.vector[3] == 1 and b.vector[3] == 0
    assert SIGNALS[0][0] in a.missing
    assert SIGNALS[0][0] not in b.missing


def test_unknown_group_has_all_zero_one_hot(harvest_round_desk, visible):
    ref = harvest_round_desk.hauling_estimate_model.reed_plot_reference
    row = replace(visible, access_class='新工业区')
    reed_plot_vector = encode_reed_plot(ref, row)
    assert not reed_plot_vector.hauling_estimate_known_group
    assert reed_plot_vector.hauling_estimate_group_support == 0
    assert sum(reed_plot_vector.vector[-len(COHORTS):]) == 0
    assert len(reed_plot_vector.vector) == len(ref.names)


def test_fit_requires_training_data_only_and_minimum_size(harvest_round_desk):
    with pytest.raises(ValueError, match='too_few_training_tickets'):
        fit_reed_plot_reference([harvest_round_desk.reed_plot_population.hauling_estimate_training[0].reed_plot])
    for field in describe_hauling_estimate_inputs(harvest_round_desk.hauling_estimate_model.reed_plot_reference)['training_bounds'].values():
        assert field['nonmissing'] <= len(harvest_round_desk.reed_plot_population.hauling_estimate_training)
        assert field['p05'] <= field['center'] <= field['p95']


def test_scale_detects_all_missing_training_column():
    field = SIGNALS[2]
    with pytest.raises(ValueError, match=f'training_signal_empty:{field[0]}'):
        reed_plot_scale_for([None, None, None], field)


@pytest.mark.parametrize(('cut', 'expected'), [(0, 2), (.25, 5), (.5, 8), (.75, 10), (1, 12)])
def test_percentile_linear_interpolation(cut, expected):
    assert reed_plot_percentile([8, 12, 2], cut) == expected


def test_counterfactual_preserves_other_feature_coordinates(harvest_round_desk, visible):
    reed_plot_reference = harvest_round_desk.hauling_estimate_model.reed_plot_reference
    original = encode_reed_plot(reed_plot_reference, visible)
    changed = encode_reed_plot(reed_plot_reference, visible, (0, reed_plot_reference.reed_plot_scales[0].center))
    assert changed.vector[0] == 0.0
    assert changed.vector[1:3] == original.vector[1:3]
    assert changed.vector[-3:] == original.vector[-3:]


def test_outside_reference_is_recorded_before_clipping(harvest_round_desk, visible):
    reed_plot_reference = harvest_round_desk.hauling_estimate_model.reed_plot_reference
    row = replace(visible, values=(1e9, visible.values[1], visible.values[2]))
    result = encode_reed_plot(reed_plot_reference, row)
    assert result.vector[0] == 5
    assert SIGNALS[0][0] in result.hauling_estimate_out_of_reference


def test_population_counts_reconcile_to_training_and_live(harvest_round_desk):
    habitat_check_report = harvest_round_desk.habitat_check_signal_summary()
    populations = habitat_check_report['population']
    assert {row['signal'] for row in populations} == {field[0] for field in SIGNALS}
    for row in populations:
        assert sum(row['reference']) == len(harvest_round_desk.reed_plot_population.hauling_estimate_training)
        assert sum(row['current']) == len(harvest_round_desk.active_reed_plots)
        assert row['missing_now'] == row['current'][-1]
        assert row['psi'] >= 0
        assert row['missing_then'] == row['reference'][-1]
    groups = habitat_check_report['cohorts']
    assert sum(row['tickets'] for row in groups.values()) == len(harvest_round_desk.active_reed_plots)
    assert any(row['manual'] for row in groups.values())


def test_population_index_uses_one_frozen_bin_definition():
    from waterlot.fen_features.drift import reed_plot_cutpoints, reed_plot_histogram, reed_plot_population_distance
    hauling_estimate_training = [0, 0, 1, 2, None, 1, 3]
    bins = reed_plot_cutpoints(hauling_estimate_training)
    clean = reed_plot_histogram(bins, hauling_estimate_training)
    drifted = reed_plot_histogram(bins, [None] * len(hauling_estimate_training))
    assert len(clean) == len(drifted)
    assert clean[-1] == 1
    assert drifted[-1] == len(hauling_estimate_training)
    assert reed_plot_population_distance(clean, clean) == 0
    assert reed_plot_population_distance(clean, drifted) > .25
    assert reed_plot_population_distance(clean, [0] * len(clean)) is None
    with pytest.raises(ValueError, match='incompatible'):
        reed_plot_population_distance(clean, [1])


def test_group_dispersion_uses_shrinkage_and_names_supported_groups(harvest_round_desk):
    habitat_check_report = harvest_round_desk.habitat_check_signal_summary()
    spread = habitat_check_report['cohorts']
    dispersion = __import__(f'waterlot.fen_features.service', fromlist=['dispersion_report']).dispersion_report(harvest_round_desk.reed_plot_population)
    assert dispersion['support'] == len(harvest_round_desk.reed_plot_population.hauling_estimate_training)
    assert set(dispersion['groups']) == set(harvest_round_desk.hauling_estimate_model.reed_plot_reference.support)
    assert all(0 <= value['value'] < 4 for value in dispersion['groups'].values())
    assert all(value['supported'] for value in dispersion['groups'].values())
    assert dispersion['total_groups'] == len({pair.reed_plot.access_class for pair in harvest_round_desk.reed_plot_population.hauling_estimate_training})


def test_dispersion_refuses_single_row_or_negative_support(harvest_round_desk):
    from waterlot.fen_features.dispersion import target_spread
    with pytest.raises(ValueError, match='invalid_spread_support'):
        target_spread(harvest_round_desk.reed_plot_population.hauling_estimate_training, 0)
    with pytest.raises(ValueError, match='insufficient_target_rows'):
        target_spread(harvest_round_desk.reed_plot_population.hauling_estimate_training[:1])


def test_group_effect_reports_counts_and_requires_live_rows(harvest_round_desk):
    from waterlot.biomass_forest.service import spot_effect
    chosen = next(iter(harvest_round_desk.active_reed_plots.values())).access_class
    habitat_check_report = spot_effect(harvest_round_desk.hauling_estimate_model, harvest_round_desk.active_reed_plots.values(), chosen)
    assert habitat_check_report['chosen'] == chosen
    assert sum(item['rows'] for item in habitat_check_report['groups']) == len(harvest_round_desk.active_reed_plots)
    assert all(item['rows'] > 0 for item in habitat_check_report['groups'])
    with pytest.raises(ValueError, match='too_few_spot_rows'):
        spot_effect(harvest_round_desk.hauling_estimate_model, list(harvest_round_desk.active_reed_plots.values())[:2], chosen)
