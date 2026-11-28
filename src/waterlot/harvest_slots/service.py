from .contracts import HarvestRound, HarvestRoundCapacity, HarvestRoundLine, HarvestRoundCandidate
from .domain import harvest_round_eligibility, prioritize, harvest_round_protected_units
from ..settings import MAX_AREA_SHARES


def propose_harvest_round_line(reed_plot, habitat_check, ranger_amendment_frozen_at, hauling_estimate_baseline=None):
    remaining = (reed_plot.daylight_limit - ranger_amendment_frozen_at).total_seconds() / 3600
    harvest_round_resource_units, local_hold, rule, multiplier = harvest_round_eligibility(reed_plot, remaining)
    harvest_round_protective_hold = ('custody_locked' if reed_plot.fence_closed else 'missing_clearance' if not reed_plot.ranger_signed
                       else 'missed_window' if remaining <= 0 else 'requires_evidence' if habitat_check.requires_review
                       else local_hold)
    effect = habitat_check.action_risk if hauling_estimate_baseline is None else hauling_estimate_baseline
    harvest_round_priority = prioritize(reed_plot, remaining, harvest_round_resource_units, effect, multiplier)
    return HarvestRoundCandidate(reed_plot.key, reed_plot.habitat_zone, reed_plot.access_class, harvest_round_resource_units, reed_plot.haul_units, harvest_round_priority,
                  harvest_round_protective_hold, rule, round(remaining, 2), reed_plot.conservation_rank)


def _resources_for(propose_harvest_round_line):
    yield 'budget_exhausted', propose_harvest_round_line.haul_units
    for channel_id, request in enumerate(propose_harvest_round_line.harvest_round_resource_units):
        yield f'channel_exhausted:{channel_id}', request
    yield ('area_limit', propose_harvest_round_line.habitat_zone), 1
    if propose_harvest_round_line.access_class in MAX_AREA_SHARES:
        yield ('cohort_limit', propose_harvest_round_line.access_class), 1


def prepare_harvest_round(harvest_round_candidates, harvest_round_capacity):
    lots = sorted(harvest_round_candidates, key=lambda lot: (-lot.harvest_round_priority, lot.harvest_round_hours_left, lot.key))
    if len({lot.key for lot in lots}) < len(lots):
        raise ValueError('duplicate_dispatch_key')
    secured = harvest_round_protected_units(harvest_round_capacity)
    resource_book = {'budget_exhausted': harvest_round_capacity.total}
    dimensions = tuple(f'channel_exhausted:{i}' for i in range(len(secured)))
    for channel, opening, protected in zip(dimensions, harvest_round_capacity.harvest_round_channels, secured, strict=True):
        resource_book[channel] = opening - protected
    resource_book.update({('area_limit', lot.habitat_zone): harvest_round_capacity.area_limit for lot in lots})
    resource_book.update({('cohort_limit', group): quota for group, quota in MAX_AREA_SHARES.items()})
    harvest_round_items = []
    for lot in lots:
        if lot.harvest_round_hold_reason:
            harvest_round_items.append(HarvestRoundLine(lot, 'held', lot.harvest_round_hold_reason))
            continue
        requested = dict(_resources_for(lot))
        overdrawn = {code for code, quantity in requested.items() if quantity > resource_book[code]}
        # Warehouse stock is never promised when the global allowance is exhausted.
        denial = next((code for code in ('budget_exhausted', ('cohort_limit', lot.access_class),
                                        ('area_limit', lot.habitat_zone), *dimensions) if code in overdrawn), None)
        if denial is not None:
            reason = denial[0] if isinstance(denial, tuple) else denial
            harvest_round_items.append(HarvestRoundLine(lot, 'queued', reason))
        else:
            for code, quantity in requested.items():
                resource_book[code] -= quantity
            harvest_round_items.append(HarvestRoundLine(lot, 'scheduled', 'assigned'))
    final_stock = tuple(resource_book[channel] for channel in dimensions)
    return HarvestRound(tuple(harvest_round_items), resource_book['budget_exhausted'], final_stock, secured)


def scenario(harvest_round_candidates, regular: HarvestRoundCapacity, amended: HarvestRoundCapacity):
    original, proposed = prepare_harvest_round(harvest_round_candidates, regular), prepare_harvest_round(harvest_round_candidates, amended)
    hauling_estimate_baseline = {row.propose_harvest_round_line.key: row for row in original.rows}
    moved = []
    for row in proposed.rows:
        before = hauling_estimate_baseline[row.propose_harvest_round_line.key]
        if (before.status, before.reason) == (row.status, row.reason):
            continue
        moved.append({'key': row.propose_harvest_round_line.key, 'area': row.propose_harvest_round_line.habitat_zone,
                      'was': before.status, 'now': row.status, 'before_reason': before.reason,
                      'new_reason': row.reason, 'demand': row.propose_harvest_round_line.haul_units})
    return {
        'initial': regular.total, 'proposed': amended.total, 'changes': moved,
        'before_scheduled': len(original.harvest_round_selected()), 'after_scheduled': len(proposed.harvest_round_selected()),
        'in': [row['key'] for row in moved if row['now'] == 'scheduled' and row['was'] != 'scheduled'],
        'out': [row['key'] for row in moved if row['now'] != 'scheduled' and row['was'] == 'scheduled'],
    }


def harvest_round_unmet(harvest_round_candidates, harvest_round):
    accepted = {row.propose_harvest_round_line.key: row for row in harvest_round.rows}
    findings = []
    for item in sorted(harvest_round_candidates, key=lambda ticket: (-ticket.harvest_round_priority, ticket.key)):
        if accepted[item.key].status == 'scheduled':
            continue
        for nearby in harvest_round_candidates:
            if nearby.key == item.key or nearby.habitat_zone != item.habitat_zone or accepted[nearby.key].status != 'scheduled':
                continue
            if nearby.harvest_round_priority > item.harvest_round_priority and item.harvest_round_resource_units[2] < nearby.harvest_round_resource_units[2]:
                findings.append({'blocked': item.key, 'used': nearby.key, 'area': nearby.habitat_zone,
                                 'priority_gap': round(nearby.harvest_round_priority - item.harvest_round_priority, 4),
                                 'channel_gap': [used - blocked for used, blocked in zip(nearby.harvest_round_resource_units, item.harvest_round_resource_units)]})
                break
    return findings[:20]
