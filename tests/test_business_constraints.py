from dataclasses import replace
from datetime import timedelta

import pytest

from waterlot.harvest_slots.domain import harvest_round_eligibility
from waterlot.harvest_slots.service import propose_harvest_round_line
from waterlot.settings import COHORTS


@pytest.mark.parametrize('case', ((0, (135, 50, 34), 9, 'high_water_pause', (1, 1, 1)), (0, (135, 50, 31), 9, None, (2, 1, 1))))
def test_specific_domain_transition(case, harvest_round_desk, harvest_round_eligible):
    group, values, remaining, expected_hold, expected_channels = case
    due = harvest_round_desk.ranger_amendment_window.ranger_amendment_frozen_at + timedelta(hours=remaining)
    row = replace(harvest_round_eligible, access_class=COHORTS[group], values=values, haul_units=3,
                  fence_closed=False, ranger_signed=True, daylight_limit=due)
    harvest_round_channels, hold, rule, multiplier = harvest_round_eligibility(row, remaining)
    assert harvest_round_channels == expected_channels
    assert hold == expected_hold
    assert rule.strip()
    assert multiplier > 0
    dispatched = propose_harvest_round_line(row, harvest_round_desk.forecasts[harvest_round_eligible.key], harvest_round_desk.ranger_amendment_window.ranger_amendment_frozen_at)
    assert dispatched.harvest_round_resource_units == expected_channels
    assert dispatched.harvest_round_hold_reason == expected_hold
    assert dispatched.rule == rule
    assert dispatched.harvest_round_hours_left == remaining


def test_domain_hold_cannot_consume_capacity(harvest_round_desk, harvest_round_eligible):
    from waterlot.harvest_slots.service import prepare_harvest_round
    config = harvest_round_desk.harvest_round_capacity(80)
    group, values, hours, hold, _ = (0, (135, 50, 34), 9, 'high_water_pause', (1, 1, 1))
    reed_plot = replace(harvest_round_eligible, access_class=COHORTS[group], values=values, haul_units=3,
                      fence_closed=False, ranger_signed=True,
                      daylight_limit=harvest_round_desk.ranger_amendment_window.ranger_amendment_frozen_at + timedelta(hours=hours))
    habitat_check = harvest_round_desk.forecasts[harvest_round_eligible.key]
    job = propose_harvest_round_line(reed_plot, habitat_check, harvest_round_desk.ranger_amendment_window.ranger_amendment_frozen_at)
    decision = prepare_harvest_round([job], config)
    assert decision.rows[0].reason == hold
    assert decision.rows[0].status == 'held'
    assert decision.remaining == config.total
    assert tuple(a+b for a,b in zip(decision.harvest_round_unused_channels,decision.harvest_round_protected_units)) == config.harvest_round_channels
