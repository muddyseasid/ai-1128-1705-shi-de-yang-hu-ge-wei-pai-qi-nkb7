from dataclasses import dataclass


class DispatchError(ValueError):
    """进度回传或重排可拒绝的业务错误。"""


class ReceiptError(DispatchError):
    """回传单据本身不合法。"""


class ReplanError(DispatchError):
    """重排无法安全落地，调用方应保留上一版排期。"""


@dataclass(frozen=True, slots=True)
class ProgressReceipt:
    """一次现场进度回传。

    receipt_id 是上游回执的业务去重键；同一份回传（含重试）必须拿到同一结果，
    且只能占一次车。cleared_tonnes 是截至 reported_at 的累计完成量，
    started 标记工位是否已开工。
    """

    receipt_id: str
    key: str
    reported_at: str
    cleared_tonnes: float
    started: bool
    operator: str
    replay: bool = False


@dataclass(frozen=True, slots=True)
class WorkProgress:
    """某个工位在台账里的累计状态，只能随新回传单调向前。"""

    key: str
    latest_receipt: str
    reported_at: str
    cleared_tonnes: float
    started: bool
    updates: int

    def present(self):
        return {
            'key': self.key,
            'latest_receipt': self.latest_receipt,
            'reported_at': self.reported_at,
            'cleared_tonnes': round(self.cleared_tonnes, 4),
            'started': self.started,
            'updates': self.updates,
        }


@dataclass(frozen=True, slots=True)
class ShiftPlan:
    """早晚两班的工时与工位分配。"""

    early_keys: tuple[str, ...]
    late_keys: tuple[str, ...]
    early_hours: float
    late_hours: float
    total_hours: float

    def present(self):
        return {
            'early': {'shift': '早班', 'hours': round(self.early_hours, 2), 'keys': list(self.early_keys)},
            'late': {'shift': '晚班', 'hours': round(self.late_hours, 2), 'keys': list(self.late_keys)},
            'total_hours': round(self.total_hours, 2),
        }


@dataclass(frozen=True, slots=True)
class ReplanVerdict:
    """重排裁决结果。applied=False 时 current 仍指向上一版排期。"""

    applied: bool
    reason: str | None
    generation: int
    current: dict
    candidate: dict
    protected: tuple[str, ...]
    handover_impact: dict

    def present(self):
        return {
            'applied': self.applied,
            'reason': self.reason,
            'generation': self.generation,
            'protected_keys': list(self.protected),
            'handover_impact': self.handover_impact,
            'current': self.current,
            'candidate': self.candidate,
        }
