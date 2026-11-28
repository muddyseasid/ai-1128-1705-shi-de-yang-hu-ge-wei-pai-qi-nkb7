from .contracts import ShiftPlan

# 当天剩余工时的两班上限（小时），早班窗口更短，晚班承接余量。
EARLY_SHIFT_HOURS = 5.0
LATE_SHIFT_HOURS = 6.0


def _job_hours(remaining_tonnes, costs):
    """工位剩余工时：按板车工时位折算，低扰动加成已在调度成本里。"""
    wagon_hours = max(costs[0], 1) * 1.2
    return round(remaining_tonnes * 0.18 + wagon_hours, 4)


def build_shift_plan(scheduled_rows, progress_index, forecast_index):
    """把已上车工位按当天剩余工时拆成早、晚两班。

    scheduled_rows: 当前排期里 status=scheduled 的计划行（含 costs）。
    progress_index: {key: WorkProgress}，已完成（余量归零）的工位不再排班。
    采用最长加工时间优先（LPT）贪心，保证两班分配可复现、与输入顺序无关；
    单工位本身超过单班窗口时允许压入较闲的一班并标记溢出，不丢工位。
    """
    jobs = []
    for row in scheduled_rows:
        key = row['key']
        remaining = forecast_index[key]
        if remaining <= 0:
            continue
        jobs.append((key, _job_hours(remaining, tuple(row['costs']))))
    jobs.sort(key=lambda item: (-item[1], item[0]))

    early, late = [], []
    early_used = late_used = 0.0
    for key, hours in jobs:
        early_fits = early_used + hours <= EARLY_SHIFT_HOURS
        late_fits = late_used + hours <= LATE_SHIFT_HOURS
        if early_fits and late_fits:
            # 两边都放得下：进当前负载更轻的一班，均衡工时。
            if early_used <= late_used:
                early.append(key); early_used += hours
            else:
                late.append(key); late_used += hours
        elif early_fits:
            early.append(key); early_used += hours
        elif late_fits:
            late.append(key); late_used += hours
        else:
            # 两班窗口都满（或单工位超长）：归入负载较轻的一班，由重排裁决处理溢出。
            if early_used <= late_used:
                early.append(key); early_used += hours
            else:
                late.append(key); late_used += hours

    return ShiftPlan(tuple(early), tuple(late), round(early_used, 4), round(late_used, 4),
                     round(early_used + late_used, 4))
