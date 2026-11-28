from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class ReedPlot:
    key: str
    ranger_edition: int
    habitat_zone: str
    access_class: str
    transect_clock: datetime
    supervisor_received: datetime
    daylight_limit: datetime
    values: tuple[float | None, ...]
    haul_units: int
    conservation_rank: int
    fence_closed: bool
    ranger_signed: bool
    survey_period: str

    @property
    def reed_plot_identity(self) -> tuple[str, int]:
        return self.key, self.ranger_edition


@dataclass(frozen=True, slots=True)
class WeighbridgeNote:
    key: str
    ranger_edition: int
    weighbridge_note_confirmed_at: datetime
    supervisor_received: datetime
    value: float


@dataclass(frozen=True, slots=True)
class ReedPlotRejection:
    line: int
    key: str
    reason: str


@dataclass(frozen=True, slots=True)
class ReedPlotIntake:
    records: tuple[ReedPlot, ...]
    reed_plot_rejections: tuple[ReedPlotRejection, ...]
    reed_plot_retries: int = 0
