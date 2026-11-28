import pytest
from dataclasses import replace

from waterlot.workflow import HarvestRoundDesk


@pytest.fixture(scope='session')
def harvest_round_desk():
    return HarvestRoundDesk()


@pytest.fixture
def visible(harvest_round_desk):
    return next(iter(harvest_round_desk.active_reed_plots.values()))


@pytest.fixture
def harvest_round_eligible(harvest_round_desk):
    return next(harvest_round_desk.active_reed_plots[item['key']] for item in harvest_round_desk.harvest_round()['rows'] if item['status'] == 'scheduled')
