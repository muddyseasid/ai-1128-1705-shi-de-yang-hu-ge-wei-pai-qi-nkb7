from collections import defaultdict

from ..harvest_slots.contracts import HarvestRoundCapacity
from ..harvest_slots.service import prepare_harvest_round, propose_harvest_round_line
from ..fen_replay.service import review_hauling_estimate as make_decision
from ..biomass_forest.service import estimate_reed_plot_batch
from .accounting import hauling_estimate_observed_risk, balance_harvest_round, settle_harvest_round
from .contracts import Comparison, Readout


def harvest_round_replay_shift(reed_plot_observed):
    """同片栖地与作业日期。"""
    ranger_amendment_stamp = reed_plot_observed.transect_clock
    return (ranger_amendment_stamp.date(), reed_plot_observed.habitat_zone.split('-')[0])


def harvest_round_replay_batches(hauling_estimate_fit, habitat_check_report, reed_plot_history, harvest_round_capacity):
    batches = defaultdict(list)
    for event in reed_plot_history:
        batches[harvest_round_replay_shift(event.reed_plot)].append(event)
    for operating_period, events in sorted(batches.items()):
        clock = max(item.reed_plot.supervisor_received for item in events)
        reed_plots = [item.reed_plot for item in events]
        scorecards = estimate_reed_plot_batch(hauling_estimate_fit, reed_plots)
        check = [make_decision(ticket, value, habitat_check_report) for ticket, value in zip(reed_plots, scorecards, strict=True)]
        standard = (hauling_estimate_observed_risk(value.hauling_estimate_baseline) for value in scorecards)
        trial_orders = [propose_harvest_round_line(ticket, result, clock) for ticket, result in zip(reed_plots, check, strict=True)]
        old_orders = [propose_harvest_round_line(ticket, result, clock, risk) for ticket, result, risk in zip(reed_plots, check, standard, strict=True)]
        trial_result = prepare_harvest_round(trial_orders, harvest_round_capacity)
        old_result = prepare_harvest_round(old_orders, harvest_round_capacity)
        balance_harvest_round(trial_result, harvest_round_capacity)
        balance_harvest_round(old_result, harvest_round_capacity)
        yield trial_result, old_result, {line.reed_plot.key: line.target for line in events}


def _aggregate(readouts):
    reed_plot_population = defaultdict(lambda: defaultdict(int))
    for sheet in readouts:
        for group, counters in sheet.per_group.items():
            for name, delta in counters.items():
                reed_plot_population[group][name] += delta
    return Readout(sum(sheet.harvest_round_selected for sheet in readouts), sum(sheet.exposed for sheet in readouts),
                   sum(sheet.missed for sheet in readouts), sum(sheet.held_exposure for sheet in readouts),
                   round(sum(sheet.value for sheet in readouts), 4), {key: dict(value) for key, value in reed_plot_population.items()})


def compare(hauling_estimate_fit, habitat_check_report, reed_plot_history, harvest_round_capacity):
    hauling_estimate_model, hauling_estimate_baseline, gained, lost = [], [], set(), set()
    for hauling_estimate, prior, outcome in harvest_round_replay_batches(hauling_estimate_fit, habitat_check_report, reed_plot_history, harvest_round_capacity):
        hauling_estimate_model.append(settle_harvest_round(hauling_estimate, outcome))
        hauling_estimate_baseline.append(settle_harvest_round(prior, outcome))
        a = {row.propose_harvest_round_line.key for row in hauling_estimate.harvest_round_selected()}
        b = {row.propose_harvest_round_line.key for row in prior.harvest_round_selected()}
        gained.update(a - b)
        lost.update(b - a)
    return Comparison(_aggregate(hauling_estimate_model), _aggregate(hauling_estimate_baseline), tuple(sorted(lost)), tuple(sorted(gained)))


def districts(harvest_round):
    from .accounting import harvest_round_totals
    return harvest_round_totals(harvest_round)


def harvest_round_budget_curve(hauling_estimate_fit, habitat_check_report, reed_plot_history, maximum=30, step=5):
    if not 0 < maximum <= 150 or step < 1:
        raise ValueError('invalid_curve_range')
    curve = []
    for amount in range(0, maximum + 1, step):
        result = compare(hauling_estimate_fit, habitat_check_report, reed_plot_history, HarvestRoundCapacity(amount, tuple([amount * 3] * 3), 6)).json()
        curve.append({'budget': amount, 'selected': result['model']['selected'], 'exposed': result['model']['exposed'],
                      'missed': result['model']['missed'], 'value': result['model']['value'],
                      'delta': result['delta']})
    return curve


def operations_readout(harvest_round, weighbridge_note_outcomes):
    from .audit import harvest_round_channel_summary, hauling_estimate_exposure_by_group, order_key
    accepted = harvest_round.harvest_round_selected()
    ordered = sorted(
        (order_key(row.propose_harvest_round_line.harvest_round_priority, row.propose_harvest_round_line.harvest_round_hours_left, row.propose_harvest_round_line.key) for row in accepted)
    )
    return {'channels': harvest_round_channel_summary(harvest_round), 'groups': hauling_estimate_exposure_by_group(harvest_round.rows, weighbridge_note_outcomes),
            'first_scheduled': ordered[0][2] if ordered else None,
            'last_scheduled': ordered[-1][2] if ordered else None}


def harvest_round_physical_readout(reed_plot, estimate, assignment, reed_plot_reference):
    from .physical_cost import harvest_round_dispatch_evidence
    centers = tuple(scale.center for scale in reed_plot_reference.reed_plot_scales)
    return harvest_round_dispatch_evidence(reed_plot, estimate, assignment.propose_harvest_round_line.harvest_round_resource_units, centers, assignment.status != 'held')
