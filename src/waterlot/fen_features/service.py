from collections import Counter

from .contracts import ReedPlotFeatureVector, ReedPlotFeatureReference
from .scaling import fit_reed_plot_scales, reed_plot_clip_scaled
from .indicators import DERIVED_SIGNALS, derived_profile
from ..settings import SIGNALS, COHORTS


def fit_reed_plot_reference(reed_plots) -> ReedPlotFeatureReference:
    rows = tuple(reed_plots)
    if len(rows) < 12:
        raise ValueError('too_few_training_tickets')
    names = tuple(signal[0] for signal in SIGNALS)
    out = (*names, *(f'missing:{name}' for name in names),
           *(item[0] for item in DERIVED_SIGNALS),
           *(f'cohort:{name}' for name in COHORTS))
    return ReedPlotFeatureReference(fit_reed_plot_scales(rows), dict(Counter(r.access_class for r in rows)), out)


def describe_hauling_estimate_inputs(reed_plot_reference: ReedPlotFeatureReference):
    return {
        'cohort_support': reed_plot_reference.support,
        'feature_order': reed_plot_reference.names,
        'training_bounds': {
            name: {'center': stats.center, 'scale': stats.span, 'p05': stats.lower,
                   'p95': stats.upper, 'nonmissing': stats.nonmissing}
            for (name, *_), stats in zip(SIGNALS, reed_plot_reference.reed_plot_scales, strict=True)
        },
    }


def encode_reed_plot(reed_plot_reference: ReedPlotFeatureReference, reed_plot, replacement=None):
    values = list(reed_plot.values)
    if replacement is not None:
        index, value = replacement
        values[index] = value
    normalized = []
    missing = []
    beyond = []
    reed_plot_missing_flags = []
    for item, scale, (name, *_) in zip(values, reed_plot_reference.reed_plot_scales, SIGNALS, strict=True):
        if item is None:
            missing.append(name)
            normalized.append(0.0)
            reed_plot_missing_flags.append(1.0)
        else:
            normalized.append(reed_plot_clip_scaled(scale.position(item)))
            reed_plot_missing_flags.append(0.0)
            if not scale.covers(item):
                beyond.append(name)
    interactions = [trace['feature'] for trace in derived_profile(reed_plot_reference.reed_plot_scales, values)]
    known = reed_plot.access_class in reed_plot_reference.support
    cohort_encoding = [float(known and reed_plot.access_class == name) for name in COHORTS]
    return ReedPlotFeatureVector(tuple([*normalized, *reed_plot_missing_flags, *interactions, *cohort_encoding]), tuple(missing), tuple(beyond), known,
                    reed_plot_reference.support.get(reed_plot.access_class, 0))


def drift_report(hauling_estimate_training, active_reed_plots):
    from .drift import population
    return population((pair.reed_plot for pair in hauling_estimate_training), active_reed_plots)


def dispersion_report(reed_plot_population):
    from .dispersion import target_spread
    labels = {pair.reed_plot.access_class for pair in reed_plot_population.hauling_estimate_training}
    spread = target_spread(reed_plot_population.hauling_estimate_training)
    return {'support': len(reed_plot_population.hauling_estimate_training), 'total_groups': len(labels),
            'groups': {name: {'value': value, 'supported': name in labels} for name, value in sorted(spread.items())}}


def explain_indicators(reed_plot_reference, reed_plot):
    return derived_profile(reed_plot_reference.reed_plot_scales, reed_plot.values)
