from dataclasses import dataclass

from ..fen_features.contracts import ReedPlotFeatureVector, ReedPlotFeatureReference


@dataclass(frozen=True, slots=True)
class HaulingEstimate:
    key: str
    value: float
    hauling_estimate_baseline: float
    feature_evidence: ReedPlotFeatureVector
    effects: tuple[tuple[str, float], ...]

    def display(self):
        return {
            'estimate': round(self.value, 4), 'baseline': round(self.hauling_estimate_baseline, 4),
            'effects': [{'signal': name, 'delta': round(value, 4)} for name, value in self.effects],
            **self.feature_evidence.evidence(),
        }


@dataclass(frozen=True, slots=True)
class HaulingEstimateFit:
    hauling_estimate_estimator: object
    reed_plot_reference: ReedPlotFeatureReference
    pooled: float
    hauling_estimate_group_reference: dict[str, float]
    hauling_estimate_training_size: int

    def baseline_for(self, access_class):
        return self.hauling_estimate_group_reference.get(access_class, self.pooled)


def names(reed_plots):
    return tuple(signal[0] for signal in SIGNALS)
