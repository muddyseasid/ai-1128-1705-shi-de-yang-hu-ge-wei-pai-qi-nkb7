import json

from .shifts import build_shift_plan


def baseline_sheet(desk, budget):
    """把现有 M6 排期包装成天调度的初始基线（首个 applied 版本之前的上一版）。

    直接复用 /api/plan 同一套 harvest_round 行，不重新裁决，保证预览与天调度同源。
    """
    harvest_round = desk.harvest_round(budget)
    remaining_index = {key: round(forecast.chosen, 4) for key, forecast in desk.forecasts.items()}
    scheduled_rows = [item for item in harvest_round['rows'] if item['status'] == 'scheduled']
    shift_plan = build_shift_plan(scheduled_rows, {}, remaining_index)
    shift_of = {key: 'early' for key in shift_plan.early_keys}
    shift_of.update({key: 'late' for key in shift_plan.late_keys})

    rows = []
    for item in harvest_round['rows']:
        rows.append({
            'key': item['key'], 'area': item['area'], 'cohort': item['cohort'],
            'status': item['status'], 'reason': item['reason'], 'costs': list(item['costs']),
            'demand': item['demand'], 'remaining_tonnes': remaining_index.get(item['key'], 0.0),
            'remaining_hours': item['remaining_hours'], 'priority': item['priority'],
            'shift': shift_of.get(item['key']),
        })
    return {
        'budget': budget,
        'rows': rows,
        'remaining_budget': harvest_round['audit']['unused'],
        'channels_remaining': list(harvest_round['audit']['channels_remaining']),
        'shifts': shift_plan.present(),
        'urgent_window': [],
        'releasable_vehicles': [],
        'handover_impact': {'status_flips': 0, 'started_moves': [], 'flip_keys': [],
                            'prior_scheduled': len(scheduled_rows),
                            'candidate_scheduled': len(scheduled_rows)},
    }


def load_last_applied(ledger):
    generation = ledger.current_generation()
    if generation == 0:
        return None
    record = ledger.read_schedule(generation)
    return {'generation': generation, **json.loads(record['body'])}
