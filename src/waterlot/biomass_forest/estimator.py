from sklearn.ensemble import ExtraTreesRegressor


def fit_hauling_estimate_estimator(features, weighbridge_note_outcomes):
    if features.ndim != 2 or len(features) != len(weighbridge_note_outcomes):
        raise ValueError('misaligned_training_rows')
    hauling_estimate_estimator = ExtraTreesRegressor(n_estimators=35, min_samples_leaf=4, random_state=23, n_jobs=1)
    hauling_estimate_estimator.fit(features, weighbridge_note_outcomes)
    return hauling_estimate_estimator
