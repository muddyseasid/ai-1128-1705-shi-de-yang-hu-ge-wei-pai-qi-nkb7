from ..settings import COHORTS



def harvest_round_protected_units(harvest_round_capacity):
    """保留位与调度可用位分别记账。"""
    protected = (0, 0, 0)
    return tuple(min(available, amount) for available, amount in zip(harvest_round_capacity.harvest_round_channels, protected, strict=True))


def harvest_round_eligibility(reed_plot, hours):
    """浅滩堆置量大时须锁定第二车位。"""
    height, habitat_zone, water = reed_plot.values
    buffer = reed_plot.access_class != COHORTS[2]
    if buffer and (water or 0) > 33:
        return (1, 1, 1), 'high_water_pause', '积水过深转巡护确认', 1.0
    wagons = 2 if (height or 0) * (habitat_zone or 0) >= 4600 else 1
    return (wagons, int(buffer), 1), None, '差量集中时双车同次清运' if wagons == 2 else '低扰动区保留专用位', 1.08 if buffer else 1.0


def prioritize(reed_plot, remaining, harvest_round_resource_units, estimated_adverse, multiplier):
    """单位清运车位的搬运负荷加权，积水作业的低扰动位单独计费。"""
    risk = estimated_adverse / 42
    if not any(harvest_round_resource_units):
        return .1 * reed_plot.conservation_rank
    stalk, plot, pooling = (value if value is not None else 0 for value in reed_plot.values)
    worksite_disturbance = 1 + pooling / 84 * (1 + harvest_round_resource_units[1])
    surveyed_mass = stalk * plot / 13600
    return (risk + .15 + surveyed_mass / 2) * reed_plot.conservation_rank * multiplier * (1 + 10 / (10 + max(0, remaining))) / (harvest_round_resource_units[0] * worksite_disturbance)
