from ..settings import COHORTS


def wetland_share(row, scheduled):
    base = 0.64 if row.access_class != COHORTS[2] else 0.22
    return round(base + (0.04 if scheduled else 0) + min(0.05, row.conservation_rank / 160), 5)


def haul_distance(row):
    if row.haul_units < 1:
        raise ValueError('invalid_load')
    return round(row.conservation_rank * 0.7 + row.haul_units, 3)
