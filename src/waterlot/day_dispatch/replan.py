import json
from datetime import datetime, timezone

from dataclasses import replace

from ..harvest_slots.service import prepare_harvest_round, propose_harvest_round_line
from ..wetland_book.export import canonical
from .contracts import ReplanError, ShiftPlan
from .progress import remaining_tonnes
from .shifts import build_shift_plan

# 已开工工位在重排时的优先级抬升量，确保其先于任何候补单锁车。
STARTED_PRIORITY_BOOST = 1_000_000.0



def _forecast_tonnes(desk, key):
    return desk.forecasts[key].chosen


def recompute_demand(desk, ledger, budget):
    """按真实回传余量重算每个工位的剩余清运量与候选行。

    已完成（余量 0）的工位不再申请车辆；其余工位以模型预计量减去累计完成量。
    已开工/完成量以台账为准，候选重算不会改动它们。
    """
    freeze = desk.ranger_amendment_window.ranger_amendment_frozen_at
    progress_index = {item.key: item for item in ledger.all_progress()}
    candidates, remaining_index = [], {}
    for key, row in desk.active_reed_plots.items():
        progress = progress_index.get(key)
        left = remaining_tonnes(_forecast_tonnes(desk, key), progress)
        remaining_index[key] = left
        if left <= 0:
            # 已清完：保留台账事实，但不再生成占车候选。
            continue
        candidate = propose_harvest_round_line(row, desk.forecasts[key], freeze)
        if progress is not None and progress.started:
            candidate = replace(candidate, harvest_round_priority=candidate.harvest_round_priority + STARTED_PRIORITY_BOOST)
        candidates.append(candidate)
    capacity = desk.harvest_round_capacity(budget)
    sheet = prepare_harvest_round(candidates, capacity)
    return sheet, remaining_index, progress_index, capacity


def _frozen_keys(previous_sheet, progress_index):
    """已开工工位 + 已签发班次（上一版排期）共同构成不可动集合。"""
    started = {key for key, item in progress_index.items() if item.started}
    signed = {row['key'] for row in previous_sheet['rows'] if row['status'] == 'scheduled'}
    return started | signed, started, signed


def _window_pressure(row):
    """封窗余量压力：剩余小时越少、保护级别越高，越需要争取上车。"""
    hours = max(0.0, row.propose_harvest_round_line.harvest_round_hours_left)
    rank = row.propose_harvest_round_line.conservation_rank
    return rank / (1.0 + hours)


def _releasable_vehicles(previous_sheet, candidate_sheet, frozen):
    """可让车辆：上一版上车、新方案下车，且不属于不可动集合的工位。"""
    prior_scheduled = {row['key']: row for row in previous_sheet['rows'] if row['status'] == 'scheduled'}
    now_scheduled = {row.propose_harvest_round_line.key for row in candidate_sheet.harvest_round_selected()}
    return [key for key in prior_scheduled if key not in now_scheduled and key not in frozen]


def _handover_impact(previous_sheet, candidate_sheet, frozen_started):
    """交接影响：被挪动的已开工工位数、状态翻转、完工释放与班次稳定性。"""
    before = {row['key']: row['status'] for row in previous_sheet['rows']}
    after = {line.propose_harvest_round_line.key: line.status for line in candidate_sheet.rows}
    flips = [key for key in before if key in after and before[key] != after[key]]
    completed = sorted(key for key in before if key not in after)
    moved_started = sorted(key for key in flips if key in frozen_started)
    return {
        'status_flips': len(flips),
        'started_moves': moved_started,
        'flip_keys': sorted(flips),
        'completed_releases': completed,
        'prior_scheduled': sum(status == 'scheduled' for status in before.values()),
        'candidate_scheduled': sum(status == 'scheduled' for status in after.values()),
    }


def _serialize_sheet(sheet, remaining_index, shift_plan: ShiftPlan | None):
    rows = []
    shift_of = {key: 'early' for key in shift_plan.early_keys} if shift_plan else {}
    if shift_plan:
        shift_of.update({key: 'late' for key in shift_plan.late_keys})
    for line in sheet.rows:
        item = line.propose_harvest_round_line
        rows.append({
            'key': item.key, 'area': item.habitat_zone, 'cohort': item.access_class,
            'status': line.status, 'reason': line.reason, 'costs': list(item.harvest_round_resource_units),
            'demand': item.haul_units, 'remaining_tonnes': remaining_index.get(item.key, 0.0),
            'remaining_hours': item.harvest_round_hours_left, 'priority': round(item.harvest_round_priority, 4),
            'shift': shift_of.get(item.key),
        })
    return {
        'rows': rows,
        'remaining_budget': sheet.remaining,
        'channels_remaining': list(sheet.harvest_round_unused_channels),
        'shifts': shift_plan.present() if shift_plan else None,
    }


def arbitrate_replan(desk, ledger, budget, previous_sheet, *, allow_signed_demotion=False):
    """按封窗余量、可让车辆和交接影响裁决一次重排。

    硬性安全条件（不满足则拒绝，保留上一版）：
    - 已开工工位与已完成量不得回退或被删；
    - 已签发未开工班次默认保持上车（allow_signed_demotion 仅显式放开）；
    - 已存在生效排期后，作业中不得变更预算；
    - 候选排期必须通过既有容量/渠道/片区校验。
    裁决通过后把新版与两班分配一起落库，失败只登记 applied=0 的候选。
    """
    if previous_sheet.get('generation') is not None and budget != previous_sheet.get('budget', budget):
        raise ReplanError('budget_cannot_change_mid_shift')

    candidate_sheet, remaining_index, progress_index, capacity = recompute_demand(desk, ledger, budget)
    frozen, started, signed = _frozen_keys(previous_sheet, progress_index)

    candidate_rows = {line.propose_harvest_round_line.key: line for line in candidate_sheet.rows}
    # 已清完工位不在候选里，属于正常完成，不算删除。
    dropped_started = sorted(key for key in started if key in candidate_rows and candidate_rows[key].status != 'scheduled')
    demoted_signed = sorted(
        key for key in signed if key not in started and key in candidate_rows and candidate_rows[key].status != 'scheduled'
    )

    blockers = []
    if dropped_started:
        blockers.append('started_work_order_demoted')
    if demoted_signed and not allow_signed_demotion:
        blockers.append('signed_shift_must_hold')

    releasable = _releasable_vehicles(previous_sheet, candidate_sheet, frozen)
    handover = _handover_impact(previous_sheet, candidate_sheet, started)

    # 封窗压力：高风险且临近封窗却仍未上车的工位。
    urgent = [
        {'key': line.propose_harvest_round_line.key, 'pressure': round(_window_pressure(line), 4),
         'hours_left': line.propose_harvest_round_line.harvest_round_hours_left,
         'rank': line.propose_harvest_round_line.conservation_rank}
        for line in candidate_sheet.rows
        if line.status != 'scheduled' and line.propose_harvest_round_line.harvest_round_hours_left <= 6
    ]
    urgent.sort(key=lambda item: (-item['pressure'], item['key']))

    scheduled_rows = [
        {'key': line.propose_harvest_round_line.key, 'costs': list(line.propose_harvest_round_line.harvest_round_resource_units)}
        for line in candidate_sheet.harvest_round_selected()
    ]
    shift_plan = build_shift_plan(scheduled_rows, progress_index, remaining_index)
    candidate_body = _serialize_sheet(candidate_sheet, remaining_index, shift_plan)
    candidate_body['budget'] = budget
    candidate_body['urgent_window'] = urgent
    candidate_body['releasable_vehicles'] = releasable
    candidate_body['handover_impact'] = handover

    applied = not blockers
    reason = None if applied else blockers[0]
    stamp = datetime.now(timezone.utc).isoformat()
    generation = ledger.append_schedule(stamp, applied, reason, canonical(candidate_body))
    current_generation = ledger.current_generation()

    if applied:
        current = {'generation': generation, **candidate_body}
    else:
        last = ledger.read_schedule(current_generation)
        current = {'generation': current_generation, **(json.loads(last['body']) if last else previous_sheet)}

    return _verdict(applied, reason, generation, current, candidate_body,
                    tuple(sorted(frozen)), handover, urgent, releasable)


def _verdict(applied, reason, generation, current, candidate, frozen, handover, urgent, releasable):
    from .contracts import ReplanVerdict
    candidate = {**candidate, 'urgent_window': urgent, 'releasable_vehicles': releasable}
    return ReplanVerdict(applied, reason, generation, current, candidate, frozen, handover)
