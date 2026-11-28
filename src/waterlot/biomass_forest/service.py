from collections import defaultdict
from math import isfinite
from statistics import fmean, median

import numpy as np

from ..fen_features.service import encode_reed_plot, fit_reed_plot_reference
from ..settings import CLASSIFIER, SIGNALS, TARGET_MAX
from .contracts import HaulingEstimateFit, HaulingEstimate
from .estimator import fit_hauling_estimate_estimator


def historical_reference(weighbridge_note_outcomes):
    ordered = sorted(weighbridge_note_outcomes)
    trimmed = len(ordered) // 10
    usable = ordered[trimmed:len(ordered) - trimmed]
    return fmean(usable)


def fit(reed_plot_history):
    pairs = tuple(reed_plot_history)
    if len(pairs) < 24:
        raise ValueError('insufficient_fit_history')
    reed_plot_reference = fit_reed_plot_reference(pair.reed_plot for pair in pairs)
    weighbridge_note_outcomes = [pair.target for pair in pairs]
    if CLASSIFIER and len(set(weighbridge_note_outcomes)) < 2:
        raise ValueError('single_class_history')
    if not all(isfinite(value) and 0 <= value <= TARGET_MAX for value in weighbridge_note_outcomes):
        raise ValueError('outcome_outside_target')
    pooled = historical_reference(weighbridge_note_outcomes)
    grouped = defaultdict(list)
    for pair in pairs:
        grouped[pair.reed_plot.access_class].append(pair.target)
    baselines = {group: (historical_reference(values) * len(values) + 6 * pooled) / (len(values) + 6)
                 for group, values in grouped.items()}
    matrix = np.asarray([encode_reed_plot(reed_plot_reference, pair.reed_plot).vector for pair in pairs], dtype=float)
    hauling_estimate_model = fit_hauling_estimate_estimator(matrix, np.asarray(weighbridge_note_outcomes))
    return HaulingEstimateFit(hauling_estimate_model, reed_plot_reference, pooled, baselines, len(pairs))


def bulk(hauling_estimate_fit, entries):
    array = np.asarray(entries, dtype=float)
    hauling_estimate = hauling_estimate_fit.hauling_estimate_estimator.predict_proba(array)[:, 1] if CLASSIFIER else hauling_estimate_fit.hauling_estimate_estimator.predict(array)
    return np.clip(hauling_estimate, 0, TARGET_MAX).tolist()


def estimate_reed_plot(hauling_estimate_fit, reed_plot, attribution=False):
    actual = encode_reed_plot(hauling_estimate_fit.reed_plot_reference, reed_plot)
    variants = [actual.vector]
    if attribution:
        for index, scale in enumerate(hauling_estimate_fit.reed_plot_reference.reed_plot_scales):
            variants.append(encode_reed_plot(hauling_estimate_fit.reed_plot_reference, reed_plot, (index, scale.center)).vector)
    predicted, *counterfactual = bulk(hauling_estimate_fit, variants)
    if not isfinite(predicted):
        raise ValueError('nonfinite_prediction')
    differences = [(signal[1], predicted - result) for signal, result in zip(SIGNALS, counterfactual)]
    ordered = tuple(sorted(differences, key=lambda item: (-abs(item[1]), item[0])))
    return HaulingEstimate(reed_plot.key, predicted, hauling_estimate_fit.baseline_for(reed_plot.access_class), actual, ordered)


def estimate_reed_plot_batch(hauling_estimate_fit, reed_plots):
    rows = tuple(reed_plots)
    if not rows:
        return ()
    encodings = [encode_reed_plot(hauling_estimate_fit.reed_plot_reference, reed_plot) for reed_plot in rows]
    values = bulk(hauling_estimate_fit, [item.vector for item in encodings])
    return tuple(HaulingEstimate(row.key, value, hauling_estimate_fit.baseline_for(row.access_class), reed_plot_vector, ())
                 for row, value, reed_plot_vector in zip(rows, values, encodings, strict=True))


def hauling_estimate_sensitivity(hauling_estimate_fit, reed_plot, fractions=(.1, .25)):
    from .sensitivity import signed_perturbations, summarize_perturbation
    base = estimate_reed_plot(hauling_estimate_fit, reed_plot).value
    result = []
    for field, reed_plot_observed, raw_probes, probes in signed_perturbations(reed_plot, hauling_estimate_fit.reed_plot_reference, fractions):
        variations = estimate_reed_plot_batch(hauling_estimate_fit, probes)
        result.append({'signal': field, **summarize_perturbation(base, variations, raw_probes, fractions, reed_plot_observed)})
    return {'key': reed_plot.key, 'base': base, 'signals': result}


def spot_effect(hauling_estimate_fit, reed_plots, chosen):
    from .spotcheck import group_effect
    return group_effect(hauling_estimate_fit, reed_plots, chosen)


def worst_cases(hauling_estimate_fit, habitat_check_holdout, limit=6):
    if not 1 <= limit <= 20:
        raise ValueError('invalid_failure_limit')
    rows = []
    for pair in habitat_check_holdout:
        result = estimate_reed_plot(hauling_estimate_fit, pair.reed_plot)
        error = abs(result.value - pair.target)
        hauling_estimate_baseline = abs(result.hauling_estimate_baseline - pair.target)
        if error > hauling_estimate_baseline:
            rows.append({'key': pair.reed_plot.key, 'cohort': pair.reed_plot.access_class,
                         'estimate': round(result.value, 3), 'baseline': round(result.hauling_estimate_baseline, 3),
                         'residual': round(result.value - pair.target, 3), 'miss': round(error, 3)})
    return sorted(rows, key=lambda row: (-row['miss'], row['key']))[:limit]
