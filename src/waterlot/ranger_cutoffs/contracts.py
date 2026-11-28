from dataclasses import dataclass
from datetime import datetime, timedelta

from ..reed_survey.contracts import ReedPlot, WeighbridgeNote


@dataclass(frozen=True, slots=True)
class RangerAmendmentWindow:
    habitat_check_holdout_start: datetime
    habitat_check_holdout_end: datetime
    ranger_amendment_frozen_at: datetime
    embargo_hours: int

    def __post_init__(self):
        dates = (self.habitat_check_holdout_start, self.habitat_check_holdout_end, self.ranger_amendment_frozen_at)
        if any(point.utcoffset() is None for point in dates):
            raise ValueError('window_timezone_required')
        if not self.habitat_check_holdout_start < self.habitat_check_holdout_end <= self.ranger_amendment_frozen_at or self.embargo_hours < 0:
            raise ValueError('window_order')

    @property
    def hauling_estimate_fit_end(self):
        return self.habitat_check_holdout_start - timedelta(hours=self.embargo_hours)


@dataclass(frozen=True, slots=True)
class ReedPlotEvidence:
    reed_plot: ReedPlot
    weighbridge_note: WeighbridgeNote

    @property
    def target(self):
        return self.weighbridge_note.value


@dataclass(frozen=True, slots=True)
class ReedPlotWindowedPopulation:
    hauling_estimate_training: tuple[ReedPlotEvidence, ...]
    habitat_check_holdout: tuple[ReedPlotEvidence, ...]
    active_reed_plots: tuple[ReedPlot, ...]
    excluded: dict[str, int]
    ranger_amendment_window: RangerAmendmentWindow

    def counts(self):
        return {
            'training': len(self.hauling_estimate_training), 'holdout': len(self.habitat_check_holdout),
            'current': len(self.active_reed_plots), 'excluded': dict(sorted(self.excluded.items())),
        }
