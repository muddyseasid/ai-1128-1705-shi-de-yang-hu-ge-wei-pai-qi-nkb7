from collections import Counter, defaultdict
from math import fsum

from ..settings import HIGH_FIRST, TARGET_MAX, EXPOSURE_LIMIT
from .contracts import Readout


def hauling_estimate_observed_risk(value):
    return value if HIGH_FIRST else TARGET_MAX - value


def balance_harvest_round(harvest_round, harvest_round_capacity):
    statuses = [row.status for row in harvest_round.rows]
    admitted = tuple(row.propose_harvest_round_line for row in harvest_round.harvest_round_selected())
    if any(state not in ('held', 'scheduled', 'queued') for state in statuses):
        raise ValueError('invalid_decision_status')
    spent = harvest_round_capacity.total - harvest_round.remaining
    if spent != sum(job.haul_units for job in admitted) or not 0 <= spent <= harvest_round_capacity.total:
        raise ValueError('dispatch_capacity_mismatch')
    zone = Counter(job.habitat_zone for job in admitted)
    harvest_round_consumed = []
    for index, opening in enumerate(harvest_round_capacity.harvest_round_channels):
        ending = harvest_round.harvest_round_unused_channels[index]
        expected = opening - ending - harvest_round.harvest_round_protected_units[index]
        debit = sum(job.harvest_round_resource_units[index] for job in admitted)
        if ending < 0 or debit != expected:
            raise ValueError(f'channel_balance_mismatch:{index}')
        harvest_round_consumed.append(debit)
    if zone and zone.most_common(1)[0][1] > harvest_round_capacity.area_limit:
        raise ValueError('area_cap_mismatch')
    return {'counts': dict(scheduled=statuses.count('scheduled'), held=statuses.count('held'), queued=statuses.count('queued')),
            'capacity': harvest_round_capacity.total, 'spent': spent, 'unused': harvest_round.remaining,
            'channels_used': tuple(harvest_round_consumed), 'channels_remaining': harvest_round.harvest_round_unused_channels,
            'reserved': harvest_round.harvest_round_protected_units, 'opening': harvest_round_capacity.harvest_round_channels}


def settle_harvest_round(schedule, weighbridge_note_outcomes):
    by_cohort = defaultdict(list)
    for issued in schedule.rows:
        request = issued.propose_harvest_round_line
        try:
            adverse_outcome = hauling_estimate_observed_risk(weighbridge_note_outcomes[request.key])
        except KeyError as missing:
            raise ValueError('outcome_not_matched') from missing
        by_cohort[request.access_class].append((issued.status, adverse_outcome, request.conservation_rank))
    stats = {}
    uncovered = Counter()
    captured = []
    for category, items in by_cohort.items():
        high = [(state, value * weight) for state, value, weight in items if value >= EXPOSURE_LIMIT]
        served = [weighted for state, weighted in high if state == 'scheduled']
        uncovered.update(state for state, _ in high if state != 'scheduled')
        captured.extend(served)
        stats[category] = {'observed': len(items), 'high_risk': len(high), 'caught': len(served)}
    exposure_count = sum(rollup['high_risk'] for rollup in stats.values())
    return Readout(len(schedule.harvest_round_selected()), exposure_count, uncovered.total(), uncovered['held'],
                   round(fsum(captured), 4), stats)


def harvest_round_totals(harvest_round):
    districts = {}
    for row in harvest_round.rows:
        ticket = row.propose_harvest_round_line
        item = districts.setdefault(ticket.habitat_zone, {'scheduled': 0, 'held': 0, 'queued': 0, 'unserved_priority': 0.0,
                                                 'spent': 0, 'channel_use': [0] * len(ticket.harvest_round_resource_units)})
        item[row.status] += 1
        if row.status == 'scheduled':
            item['spent'] += ticket.haul_units
            for index, cost in enumerate(ticket.harvest_round_resource_units):
                item['channel_use'][index] += cost
        elif row.status == 'queued':
            item['unserved_priority'] += ticket.harvest_round_priority
    for item in districts.values():
        item['unserved_priority'] = round(item['unserved_priority'], 4)
    return dict(sorted(districts.items()))
