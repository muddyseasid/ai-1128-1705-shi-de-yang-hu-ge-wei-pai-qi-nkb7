from math import floor
from statistics import median

from .contracts import Scale
from ..settings import SIGNALS


def reed_plot_percentile(items, rank):
    if not items:
        raise ValueError('quantile_of_empty_signal')
    if not 0 <= rank <= 1:
        raise ValueError('invalid_quantile')
    ordered = sorted(items)
    offset = (len(ordered) - 1) * rank
    left = floor(offset)
    right = min(left + 1, len(ordered) - 1)
    return ordered[left] + (ordered[right] - ordered[left]) * (offset - left)


def reed_plot_scale_for(values, field):
    name, _, low, high = field
    finite = [v for v in values if v is not None]
    if not finite:
        raise ValueError(f'training_signal_empty:{name}')
    mid = median(finite)
    ascending = sorted(finite)
    trim = len(ascending) // 8
    if trim:
        ascending = ascending[trim:-trim]
    spread = (ascending[-1] - ascending[0]) / 1.5
    spread = max(spread, (high - low) / 120)
    return Scale(mid, spread, reed_plot_percentile(finite, 0.05), reed_plot_percentile(finite, 0.95), len(finite))


def fit_reed_plot_scales(reed_plots):
    result = []
    for i, field in enumerate(SIGNALS):
        result.append(reed_plot_scale_for((row.values[i] for row in reed_plots), field))
    return tuple(result)


def reed_plot_clip_scaled(normalized, high=5.0):
    return max(-high, min(high, normalized))
