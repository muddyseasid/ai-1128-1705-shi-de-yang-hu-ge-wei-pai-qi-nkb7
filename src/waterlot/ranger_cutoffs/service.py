from collections import Counter
from datetime import timedelta

from .contracts import ReedPlotWindowedPopulation, ReedPlotEvidence, RangerAmendmentWindow
from .vintages import index_reed_plots, reed_plot_first_arrival, match_weighbridge_note, weighbridge_note_index, reed_plot_available_at
from ..settings import HISTORIC_SNAPSHOT_HOURS


def reconstruct_reed_plot_history(reed_plots, weighbridge_notes, ranger_amendment_window: RangerAmendmentWindow):
    ticket_history = index_reed_plots(reed_plots)
    calendar = {key: reed_plot_first_arrival(stream) for key, stream in ticket_history.items()}
    receipt_index = weighbridge_note_index(weighbridge_notes)
    harvest_round_eligible = {'training': [], 'holdout': [], 'current': []}
    exclusions = Counter()
    for key in sorted(calendar):
        origin = calendar[key]
        versions = ticket_history[key]
        if any(packet.survey_period != origin.survey_period for packet in versions):
            exclusions['mixed_phase_revision'] += 1
            continue
        if origin.survey_period == 'current':
            last_available = reed_plot_available_at(versions, ranger_amendment_window.ranger_amendment_frozen_at)
            if last_available is not None:
                harvest_round_eligible['current'].append(last_available)
            else:
                exclusions['future_ticket'] += 1
            continue
        time = origin.transect_clock
        if time < ranger_amendment_window.hauling_estimate_fit_end:
            bucket, stop = 'training', ranger_amendment_window.hauling_estimate_fit_end
        elif ranger_amendment_window.habitat_check_holdout_start <= time < ranger_amendment_window.habitat_check_holdout_end:
            bucket, stop = 'holdout', ranger_amendment_window.habitat_check_holdout_end
        else:
            exclusions['embargo' if time < ranger_amendment_window.habitat_check_holdout_start else 'outside_backcheck'] += 1
            continue
        dispatch_point = origin.transect_clock + timedelta(hours=HISTORIC_SNAPSHOT_HOURS)
        closed_copy = reed_plot_available_at(versions, min(dispatch_point, stop))
        if closed_copy is None:
            exclusions['snapshot_absent'] += 1
            continue
        response, problem = match_weighbridge_note(closed_copy, receipt_index, stop)
        if problem:
            exclusions[problem] += 1
            continue
        harvest_round_eligible[bucket].append(ReedPlotEvidence(closed_copy, response))
    order = lambda example: (example.reed_plot.transect_clock, example.reed_plot.key)
    hauling_estimate_training = tuple(sorted(harvest_round_eligible['training'], key=order))
    verification = tuple(sorted(harvest_round_eligible['holdout'], key=order))
    return ReedPlotWindowedPopulation(hauling_estimate_training, verification, tuple(harvest_round_eligible['current']), dict(exclusions), ranger_amendment_window)


def trace_ranger_amendment(reed_plot_population: ReedPlotWindowedPopulation, key: str):
    for role, items in [('training', reed_plot_population.hauling_estimate_training), ('holdout', reed_plot_population.habitat_check_holdout)]:
        for pair in items:
            if pair.reed_plot.key == key:
                return {
                    'role': role, 'revision': pair.reed_plot.ranger_edition,
                    'snapshot_received': pair.reed_plot.supervisor_received.isoformat(),
                    'receipt_received': pair.weighbridge_note.supervisor_received.isoformat(),
                    'known_target': pair.target,
                }
    for item in reed_plot_population.active_reed_plots:
        if item.key == key:
            return {'role': 'current', 'revision': item.ranger_edition, 'snapshot_received': item.supervisor_received.isoformat()}
    return None


def reed_plot_offered_versions(reed_plot_population, reed_plots, key):
    harvest_round_selected = trace_ranger_amendment(reed_plot_population, key)
    events = []
    for row in sorted((r for r in reed_plots if r.key == key), key=lambda item: (item.supervisor_received, item.ranger_edition)):
        if row.supervisor_received > reed_plot_population.ranger_amendment_window.ranger_amendment_frozen_at:
            continue
        events.append({'revision': row.ranger_edition, 'received_at': row.supervisor_received.isoformat(),
                       'observed_at': row.transect_clock.isoformat(), 'locked': row.fence_closed,
                       'selected': harvest_round_selected is not None and harvest_round_selected['revision'] == row.ranger_edition})
    return events


def reed_plot_dispatch_history(reed_plot_population, reed_plots, habitat_zone, limit=18):
    if limit < 1 or limit > 50:
        raise ValueError('invalid_history_limit')
    candidates = sorted((row for row in reed_plots if row.survey_period == 'history' and row.habitat_zone == habitat_zone),
                        key=lambda row: row.transect_clock, reverse=True)
    rows = []
    for row in candidates[:limit]:
        known = next((pair for pair in (*reed_plot_population.hauling_estimate_training, *reed_plot_population.habitat_check_holdout) if pair.reed_plot.key == row.key), None)
        rows.append({'key': row.key, 'observed_at': row.transect_clock.isoformat(),
                     'revision': row.ranger_edition, 'status': 'matured' if known else 'waiting_evidence',
                     'cohort': row.access_class, 'impact': row.conservation_rank})
    return {'area': habitat_zone, 'rows': rows}


def compare_ranger_amendments(first, second):
    if first.key != second.key:
        raise ValueError('different_work_orders')
    if second.ranger_edition <= first.ranger_edition:
        raise ValueError('revision_not_forward')
    def tracked(ticket):
        return {'area': ticket.habitat_zone, 'cohort': ticket.access_class, 'demand': ticket.haul_units, 'impact': ticket.conservation_rank,
                'locked': ticket.fence_closed, 'clearance': ticket.ranger_signed, 'phase': ticket.survey_period}
    prior, later = tracked(first), tracked(second)
    differences = [{'field': field, 'before': initial, 'after': later[field]}
                   for field, initial in prior.items() if initial != later[field]]
    if first.values != second.values:
        differences.append({'field': 'readings', 'before': len(first.values), 'after': len(second.values)})
    created, reed_plot_received = second.transect_clock - first.transect_clock, second.supervisor_received - first.supervisor_received
    return {'key': first.key, 'from': first.ranger_edition, 'to': second.ranger_edition, 'changes': differences,
            'observed_gap_hours': round(created.total_seconds() / 3600, 6),
            'received_gap_hours': round(reed_plot_received.total_seconds() / 3600, 6),
            'corrects_after_entry': reed_plot_received > created}
