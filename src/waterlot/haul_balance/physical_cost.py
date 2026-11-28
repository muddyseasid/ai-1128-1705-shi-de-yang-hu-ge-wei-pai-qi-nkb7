from ..settings import SIGNALS


def physical_projection(reed_plot, hauling_estimate, harvest_round_channels, centers=(112.5, 34.5, 21.0)):
    reed_plots = tuple(value if value is not None else fallback for value, fallback in zip(reed_plot.values, centers, strict=True))
    stalk_cm, plot_hectometres, pool_cm = reed_plots
    planned_trips = harvest_round_channels[0]
    load_per_trip = hauling_estimate / planned_trips if planned_trips else 0
    accessible_plot = max(0, plot_hectometres * (1 - min(1, pool_cm / 42)))
    return {'wet_access_area': accessible_plot, 'cut_stalk_mass_proxy': stalk_cm * accessible_plot / 100,
            'tons_per_trip': load_per_trip, 'low_disturbance_slots': harvest_round_channels[1]}


def harvest_round_dispatch_evidence(reed_plot, hauling_estimate, assigned, centers, enabled=True):
    """Return the native proof attached to a decision and its immutable release."""
    substituted = tuple(spec[1] for value, spec in zip(reed_plot.values, SIGNALS, strict=True) if value is None)
    if not enabled:
        physical = {}
    else:
        physical = physical_projection(reed_plot, hauling_estimate, assigned, centers)
    return {'name': '割苇清运荷载', 'unit': '吨', 'missing_inputs': substituted,
             'quantities': {metric: round(quantity, 4) for metric, quantity in physical.items()}}
