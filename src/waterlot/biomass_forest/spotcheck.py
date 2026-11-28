from collections import defaultdict
from math import fsum

from .service import estimate_reed_plot_batch


def group_effect(hauling_estimate_fit, reed_plots, chosen):
    rows = tuple(reed_plots)
    if len(rows) < 4:
        raise ValueError('too_few_spot_rows')
    estimates = estimate_reed_plot_batch(hauling_estimate_fit, (row for row in rows))
    buckets = defaultdict(list)
    for row, estimate in zip(rows, estimates, strict=True):
        buckets[row.access_class].append(estimate.value - estimate.hauling_estimate_baseline)
    result = []
    for access_class in sorted(buckets):
        values = buckets[access_class]
        result.append({'cohort': access_class, 'rows': len(values), 'mean_shift': round(fsum(values) / len(values), 5)})
    ordered = {entry['cohort']: entry for entry in result}
    if chosen not in ordered:
        raise ValueError('unknown_spot_group')
    return {'chosen': chosen, 'groups': result, 'completed': ordered[chosen]['rows'] >= 2}
