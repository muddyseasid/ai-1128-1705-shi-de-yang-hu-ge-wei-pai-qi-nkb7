from bisect import bisect_right
from math import log

from .scaling import reed_plot_percentile
from ..settings import SIGNALS


def reed_plot_cutpoints(values):
    valid = [item for item in values if item is not None]
    if not valid:
        return ()
    return tuple(sorted({reed_plot_percentile(valid, mark) for mark in (.1, .25, .5, .75, .9)}))


def reed_plot_histogram(points, data):
    cells = [0] * (2 + len(points))
    for value in data:
        index = len(cells) - 1 if value is None else bisect_right(points, value)
        cells[index] += 1
    return cells


def reed_plot_population_distance(reed_plot_reference, active_reed_plots):
    if len(reed_plot_reference) != len(active_reed_plots) or not reed_plot_reference:
        raise ValueError('incompatible_distribution_buckets')
    if min(reed_plot_reference) < 0 or min(active_reed_plots) < 0:
        raise ValueError('negative_bucket_count')
    if not sum(active_reed_plots) or not sum(reed_plot_reference):
        return None
    before = sum(reed_plot_reference) + .5 * len(reed_plot_reference)
    after = sum(active_reed_plots) + .5 * len(active_reed_plots)
    total = 0.0
    for expected, result in zip(reed_plot_reference, active_reed_plots, strict=True):
        old_share, new_share = (expected + .5) / before, (result + .5) / after
        total += (new_share - old_share) * log(new_share / old_share)
    return total


def population(hauling_estimate_training, active_reed_plots):
    earlier, now = tuple(hauling_estimate_training), tuple(active_reed_plots)
    result = []
    for column, descriptor in enumerate(SIGNALS):
        before = [item.values[column] for item in earlier]
        after = [item.values[column] for item in now]
        points = reed_plot_cutpoints(before)
        expected = reed_plot_histogram(points, before)
        reed_plot_observed = reed_plot_histogram(points, after)
        psi = reed_plot_population_distance(expected, reed_plot_observed)
        stable = len(earlier) >= 24 and len(now) >= 12
        result.append({'signal': descriptor[0], 'label': descriptor[1], 'breakpoints': points,
                       'reference': expected, 'current': reed_plot_observed, 'psi': round(psi, 5) if psi is not None else None,
                       'state': 'low_support' if not stable else ('review' if psi is not None and psi >= .25 else 'ok'),
                       'missing_then': expected[-1], 'missing_now': reed_plot_observed[-1]})
    return result
