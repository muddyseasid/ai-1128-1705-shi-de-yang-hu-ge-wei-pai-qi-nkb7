from collections import defaultdict

from ..biomass_forest.service import estimate_reed_plot_batch
from ..settings import COHORTS, TARGET_MAX, MIN_GROUP, CLASSIFIER
from .contracts import HabitatCheckReport, HabitatCheck
from .validation import hauling_estimate_calibration_bins, hauling_estimate_metric_name, summarize


def replay_harvest_round(hauling_estimate_fit, habitat_check_holdout):
    estimates = estimate_reed_plot_batch(hauling_estimate_fit, (example.reed_plot for example in habitat_check_holdout))
    all_pairs = []
    groups = defaultdict(list)
    for example, hauling_estimate in zip(habitat_check_holdout, estimates, strict=True):
        actual_estimate = (example.target, hauling_estimate)
        all_pairs.append(actual_estimate)
        groups[example.reed_plot.access_class].append(actual_estimate)
    combined = summarize(all_pairs)
    acceptable = combined.count >= 16 and combined.hauling_estimate_error <= combined.hauling_estimate_baseline_error * 1.05
    reason = ('backcheck_ok' if acceptable else 'holdout_too_small' if combined.count < 16
              else 'baseline_better')
    if acceptable and CLASSIFIER and len({actual for actual, _ in all_pairs}) < 2:
        acceptable, reason = False, 'holdout_single_class'
    return HabitatCheckReport(combined, {group: summarize(groups[group]) for group in COHORTS},
                     hauling_estimate_calibration_bins(all_pairs), acceptable, reason, hauling_estimate_metric_name())


def review_hauling_estimate(reed_plot, hauling_estimate, habitat_check_report):
    evidence = hauling_estimate.feature_evidence
    group = habitat_check_report.groups.get(reed_plot.access_class)
    reason = None
    requires_review = False
    if not evidence.hauling_estimate_known_group or evidence.hauling_estimate_group_support < MIN_GROUP:
        reason, requires_review = 'unknown_or_sparse_cohort', True
    elif len(evidence.missing) >= 2:
        reason, requires_review = 'insufficient_readings', True
    elif len(evidence.hauling_estimate_out_of_reference) >= 2:
        reason, requires_review = 'outlying_signals', True
    elif not habitat_check_report.usable:
        reason = habitat_check_report.reason
    elif group.count >= MIN_GROUP and group.hauling_estimate_error > group.hauling_estimate_baseline_error * 1.25:
        reason = 'local_baseline_better'
    chosen = hauling_estimate.hauling_estimate_baseline if reason else hauling_estimate.value
    band = group.hauling_estimate_error_width if group and group.count >= MIN_GROUP else habitat_check_report.overall.hauling_estimate_error_width
    width = band if band is not None else TARGET_MAX
    lower, upper = max(0.0, chosen - width), min(TARGET_MAX, chosen + width)
    # Blend expected severity with the holdout-based upper scenario.
    hauling_estimate_exposure = .70 * chosen + .30 * upper if reason is None else upper
    return HabitatCheck(chosen, lower, upper, reason, requires_review, hauling_estimate_exposure)


def habitat_check_register(reed_plots, hauling_estimates, habitat_check_report):
    result = defaultdict(lambda: {'tickets': 0, 'manual': 0, 'fallback': 0, 'flags': {}})
    for row in reed_plots:
        decision = review_hauling_estimate(row, hauling_estimates[row.key], habitat_check_report)
        group = result[row.access_class]
        group['tickets'] += 1
        if decision.requires_review:
            group['manual'] += 1
        if decision.fallback is not None:
            group['fallback'] += 1
            group['flags'][decision.fallback] = group['flags'].get(decision.fallback, 0) + 1
    return dict(result)


def ranger_book_eligibility(habitat_check_report):
    reasons = []
    if not habitat_check_report.usable:
        reasons.append(habitat_check_report.reason)
    if habitat_check_report.overall.count < 16:
        reasons.append('holdout_under_sixteen')
    if habitat_check_report.overall.hauling_estimate_error > habitat_check_report.overall.hauling_estimate_baseline_error:
        reasons.append('model_worse_than_historical_baseline')
    if any(group.count < MIN_GROUP for group in habitat_check_report.groups.values()):
        reasons.append('cohort_support_incomplete')
    return {'blocked': bool(reasons), 'reasons': reasons, 'metric': habitat_check_report.metric,
            'count': habitat_check_report.overall.count, 'model_loss': habitat_check_report.overall.hauling_estimate_error,
            'baseline_loss': habitat_check_report.overall.hauling_estimate_baseline_error}
