from math import isfinite

from .scaling import reed_plot_clip_scaled

DERIVED_SIGNALS = (('standing_reed_mass', '测绘区立苇体量代理值', (0, 1)), ('wet_access_load', '有积水区的板车负担', (1, 2)))


def _indicators(values):
    reed_height, plot_area, surface_water = values
    standing_reed_mass = reed_height * plot_area / 100
    wet_access_load = plot_area * surface_water / 42
    return standing_reed_mass, wet_access_load


def derived_profile(reed_plot_scales, values):
    centers = tuple(scale.center for scale in reed_plot_scales)
    filled = tuple(center if raw is None else raw for raw, center in zip(values, centers, strict=True))
    raw_indicators = _indicators(filled)
    reference_indicators = _indicators(centers)
    width = 136
    return tuple({'signal': name, 'label': label, 'value': round(value, 5),
                   'uses_imputation': any(values[index] is None for index in indices),
                   'feature': reed_plot_clip_scaled((value - center) / max(minimum_width, abs(center)))}
                 for (name, label, indices), value, center, minimum_width in zip(
                     DERIVED_SIGNALS, raw_indicators, reference_indicators, (width / 6, .5), strict=True)
                 if isfinite(value))
