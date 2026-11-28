from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class HarvestRoundCapacity:
    total: int
    harvest_round_channels: tuple[int, ...]
    area_limit: int

    def __post_init__(self):
        if self.total < 0 or self.area_limit < 1 or any(value < 0 for value in self.harvest_round_channels):
            raise ValueError('invalid_capacity')


@dataclass(frozen=True, slots=True)
class HarvestRoundCandidate:
    key: str
    habitat_zone: str
    access_class: str
    harvest_round_resource_units: tuple[int, ...]
    haul_units: int
    harvest_round_priority: float
    harvest_round_hold_reason: str | None
    rule: str
    harvest_round_hours_left: float
    conservation_rank: int

    def __post_init__(self):
        if len(self.harvest_round_resource_units) != 3 or self.haul_units < 1 or any(cost < 0 for cost in self.harvest_round_resource_units):
            raise ValueError('invalid_work_cost')


@dataclass(frozen=True, slots=True)
class HarvestRoundLine:
    propose_harvest_round_line: HarvestRoundCandidate
    status: str
    reason: str

    def reed_plot_reference(self):
        item = self.propose_harvest_round_line
        return {
            'key': item.key, 'area': item.habitat_zone, 'cohort': item.access_class,
            'costs': item.harvest_round_resource_units, 'demand': item.haul_units, 'status': self.status, 'reason': self.reason,
            'priority': round(item.harvest_round_priority, 4), 'rule': item.rule, 'remaining_hours': item.harvest_round_hours_left,
        }


@dataclass(frozen=True, slots=True)
class HarvestRound:
    rows: tuple[HarvestRoundLine, ...]
    remaining: int
    harvest_round_unused_channels: tuple[int, ...]
    harvest_round_protected_units: tuple[int, ...]

    def harvest_round_selected(self):
        return tuple(row for row in self.rows if row.status == 'scheduled')
