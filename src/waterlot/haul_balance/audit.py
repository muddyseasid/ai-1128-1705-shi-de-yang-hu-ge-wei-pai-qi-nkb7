from collections import defaultdict
from math import fsum


def harvest_round_channel_summary(harvest_round):
    opening = harvest_round.harvest_round_unused_channels
    if len(opening) != 3:
        raise ValueError('unexpected_channel_count')
    accepted = harvest_round.harvest_round_selected()
    used = [sum(row.propose_harvest_round_line.harvest_round_resource_units[index] for row in accepted) for index in range(3)]
    result = []
    for index, name in enumerate(('primary', 'secondary', 'transport')):
        left = opening[index]
        result.append({'channel': name, 'used': used[index], 'reserved': harvest_round.harvest_round_protected_units[index],
                       'remaining': left, 'opening': used[index] + left + harvest_round.harvest_round_protected_units[index]})
    return result


def order_key(harvest_round_priority, hours, key):
    if hours < 0:
        raise ValueError('negative_dispatch_window')
    return (-harvest_round_priority, hours, key)


def hauling_estimate_exposure_by_group(rows, weighbridge_note_outcomes):
    groups = defaultdict(list)
    for row in rows:
        if row.propose_harvest_round_line.key not in weighbridge_note_outcomes:
            raise ValueError('outcome_not_matched')
        groups[row.propose_harvest_round_line.access_class].append((row.status, weighbridge_note_outcomes[row.propose_harvest_round_line.key], row.propose_harvest_round_line.conservation_rank))
    result = {}
    for name, values in groups.items():
        total = len(values)
        accepted = sum(status == 'scheduled' for status, _, _ in values)
        weighted = fsum(risk * conservation_rank for status, risk, conservation_rank in values if status == 'scheduled')
        result[name] = {'orders': total, 'accepted': accepted,
                        'share': round(accepted / total, 5),
                        'weighted_risk': round(weighted, 3)}
    return result


def decision_lag(first_available, released_at):
    if released_at < first_available:
        raise ValueError('release_before_availability')
    return round((released_at - first_available).total_seconds() / 3600, 4)
