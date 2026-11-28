from dataclasses import replace
from datetime import timedelta

import pytest

from waterlot.reed_survey.contracts import WeighbridgeNote
from waterlot.reed_survey.service import load_reed_plot_packet
from waterlot.ranger_cutoffs.contracts import RangerAmendmentWindow
from waterlot.ranger_cutoffs.service import reconstruct_reed_plot_history
from waterlot.workflow import ROOT


def test_trap_41_future_revision_is_not_visible(harvest_round_desk, visible):
    # TRAP-41
    later = replace(visible, ranger_edition=visible.ranger_edition + 1, supervisor_received=harvest_round_desk.ranger_amendment_window.ranger_amendment_frozen_at + timedelta(seconds=1))
    result = reconstruct_reed_plot_history([visible, later], [], harvest_round_desk.ranger_amendment_window)
    assert result.active_reed_plots == (visible,)
    now = replace(later, supervisor_received=harvest_round_desk.ranger_amendment_window.ranger_amendment_frozen_at)
    result = reconstruct_reed_plot_history([visible, now], [], harvest_round_desk.ranger_amendment_window)
    assert result.active_reed_plots == (now,)


def test_trap_42_training_label_at_cutoff_is_mature(harvest_round_desk):
    # TRAP-42
    sample = harvest_round_desk.reed_plot_population.hauling_estimate_training[2]
    edge = replace(sample.weighbridge_note, supervisor_received=harvest_round_desk.ranger_amendment_window.hauling_estimate_fit_end)
    future = replace(edge, supervisor_received=edge.supervisor_received + timedelta(microseconds=1))
    visible = reconstruct_reed_plot_history([sample.reed_plot], [edge], harvest_round_desk.ranger_amendment_window)
    excluded = reconstruct_reed_plot_history([sample.reed_plot], [future], harvest_round_desk.ranger_amendment_window)
    assert visible.hauling_estimate_training[0].weighbridge_note == edge
    assert not excluded.hauling_estimate_training
    assert excluded.excluded == {'late_receipt': 1}


def test_training_and_holdout_partition_disjoint(harvest_round_desk):
    access_class = harvest_round_desk.reed_plot_population
    assert not {p.reed_plot.key for p in access_class.hauling_estimate_training} & {p.reed_plot.key for p in access_class.habitat_check_holdout}
    assert max(p.reed_plot.transect_clock for p in access_class.hauling_estimate_training) < harvest_round_desk.ranger_amendment_window.hauling_estimate_fit_end
    assert min(p.reed_plot.transect_clock for p in access_class.habitat_check_holdout) >= harvest_round_desk.ranger_amendment_window.habitat_check_holdout_start
    for pair in access_class.hauling_estimate_training:
        assert pair.weighbridge_note.supervisor_received <= harvest_round_desk.ranger_amendment_window.hauling_estimate_fit_end
        assert pair.weighbridge_note.weighbridge_note_confirmed_at > pair.reed_plot.transect_clock


def test_trap_23_embargo_membership_is_half_open(harvest_round_desk, visible):
    # TRAP-23
    embargo = harvest_round_desk.ranger_amendment_window.hauling_estimate_fit_end
    historical = replace(visible, survey_period='history', transect_clock=embargo, supervisor_received=embargo)
    result = reconstruct_reed_plot_history([historical], [], harvest_round_desk.ranger_amendment_window)
    assert result.excluded == {'embargo': 1}
    next_phase = replace(historical, transect_clock=harvest_round_desk.ranger_amendment_window.habitat_check_holdout_start,
                         supervisor_received=harvest_round_desk.ranger_amendment_window.habitat_check_holdout_start)
    assert reconstruct_reed_plot_history([next_phase], [], harvest_round_desk.ranger_amendment_window).excluded == {'no_receipt': 1}


def test_conflicting_outcomes_not_picked_by_input_order(harvest_round_desk):
    pair = harvest_round_desk.reed_plot_population.hauling_estimate_training[4]
    a, b = pair.weighbridge_note, replace(pair.weighbridge_note, value=pair.weighbridge_note.value + 1)
    x = reconstruct_reed_plot_history([pair.reed_plot], [a, b], harvest_round_desk.ranger_amendment_window)
    y = reconstruct_reed_plot_history([pair.reed_plot], [b, a], harvest_round_desk.ranger_amendment_window)
    assert not x.hauling_estimate_training and not y.hauling_estimate_training
    assert x.excluded == y.excluded == {'conflicting_receipts': 1}


def test_no_cross_phase_revision_can_promote_a_work_order(harvest_round_desk, visible):
    wrong_phase = replace(visible, ranger_edition=2, survey_period='history')
    result = reconstruct_reed_plot_history([visible, wrong_phase], [], harvest_round_desk.ranger_amendment_window)
    assert not result.active_reed_plots
    assert result.excluded == {'mixed_phase_revision': 1}


def test_point_in_time_evidence_does_not_read_the_reinspection(harvest_round_desk):
    reed_plot_intake, weighbridge_notes, _ = load_reed_plot_packet(ROOT / 'sample_data')
    pair = next(row for row in harvest_round_desk.reed_plot_population.hauling_estimate_training if any(r.key == row.reed_plot.key and r.ranger_edition == 2 for r in reed_plot_intake.records))
    active_reed_plots = harvest_round_desk.detail(pair.reed_plot.key)['evidence']
    assert active_reed_plots['revision'] == 1
    assert active_reed_plots['known_target'] == pair.weighbridge_note.value
    assert active_reed_plots['role'] == 'training'


def test_naive_or_inverted_window_refused(harvest_round_desk):
    ranger_amendment_window = harvest_round_desk.ranger_amendment_window
    with pytest.raises(ValueError, match='window_order'):
        RangerAmendmentWindow(ranger_amendment_window.habitat_check_holdout_end, ranger_amendment_window.habitat_check_holdout_start, ranger_amendment_window.ranger_amendment_frozen_at, 5)
    with pytest.raises(ValueError, match='window_timezone_required'):
        replace(ranger_amendment_window, ranger_amendment_frozen_at=ranger_amendment_window.ranger_amendment_frozen_at.replace(tzinfo=None))


def test_area_history_excludes_future_and_unlabelled_orders(harvest_round_desk):
    from waterlot.ranger_cutoffs.service import reed_plot_dispatch_history
    habitat_zone = next(iter(sorted({row.habitat_zone for row in harvest_round_desk.active_reed_plots.values()})))
    before = reed_plot_dispatch_history(harvest_round_desk.reed_plot_population, harvest_round_desk.reed_plot_intake.records, habitat_zone)
    assert before['area'] == habitat_zone
    assert before['rows']
    for row in before['rows']:
        assert row['observed_at'] < harvest_round_desk.ranger_amendment_window.ranger_amendment_frozen_at.isoformat()
        assert row['status'] in {'matured', 'waiting_evidence'}
    with pytest.raises(ValueError, match='invalid_history_limit'):
        reed_plot_dispatch_history(harvest_round_desk.reed_plot_population, harvest_round_desk.reed_plot_intake.records, habitat_zone, 0)


def test_revision_diff_does_not_invent_an_unseen_revision(harvest_round_desk):
    from waterlot.ranger_cutoffs.service import compare_ranger_amendments
    second = next(row for row in harvest_round_desk.reed_plot_intake.records if row.ranger_edition>1)
    first = next(row for row in harvest_round_desk.reed_plot_intake.records if row.key==second.key and row.ranger_edition==1)
    result = compare_ranger_amendments(first, second)
    assert result['key'] == first.key
    assert result['to'] > result['from']
    assert any(item['field']=='impact' for item in result['changes'])
    assert result['received_gap_hours'] == pytest.approx((second.supervisor_received-first.supervisor_received).total_seconds()/3600)
    with pytest.raises(ValueError, match='revision_not_forward'):
        compare_ranger_amendments(second, first)
    with pytest.raises(ValueError, match='different_work_orders'):
        other = next(row for row in harvest_round_desk.reed_plot_intake.records if row.key!=first.key and row.ranger_edition==1)
        compare_ranger_amendments(first, replace(other, ranger_edition=2))
