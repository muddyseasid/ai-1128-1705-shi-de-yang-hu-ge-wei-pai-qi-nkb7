from .contracts import ProgressReceipt, ReceiptError
from .storage import DispatchLedger


def accept_progress_receipt(ledger: DispatchLedger, receipt: ProgressReceipt, known_keys=None):
    """登记一份现场进度回传。

    规则：
    - 同 receipt_id 的重复提交（含网络重试）直接回放原记录，不再次占车、不新增更新；
    - 完成量只能单调增加，已开工状态不能被后续回传抹掉；
    - 回传时间不能早于该工位已登记的最新回传。
    """
    if not receipt.receipt_id.strip() or not receipt.key.strip():
        raise ReceiptError('receipt_identity_required')
    if not receipt.operator.strip():
        raise ReceiptError('operator_required')
    if receipt.cleared_tonnes < 0:
        raise ReceiptError('negative_cleared_tonnes')
    if known_keys is not None and receipt.key not in known_keys:
        raise ReceiptError('unknown_ticket')

    duplicate = ledger.find_receipt(receipt.receipt_id)
    if duplicate is not None:
        if (duplicate['ticket_key'], duplicate['cleared_tonnes'], bool(duplicate['started']),
                duplicate['reported_at']) != (receipt.key, receipt.cleared_tonnes, receipt.started, receipt.reported_at):
            raise ReceiptError('receipt_id_reused_with_different_payload')
        return {
            'receipt_id': receipt.receipt_id, 'key': receipt.key, 'replay': True,
            'cleared_tonnes': duplicate['cleared_tonnes'], 'started': bool(duplicate['started']),
            'reported_at': duplicate['reported_at'],
        }

    current = ledger.progress_for(receipt.key)
    if current is not None:
        if receipt.reported_at < current.reported_at:
            raise ReceiptError('receipt_out_of_order')
        if receipt.cleared_tonnes < current.cleared_tonnes:
            raise ReceiptError('cleared_tonnes_regressed')
        if current.started and not receipt.started:
            raise ReceiptError('started_flag_cannot_revert')

    with ledger.transaction() as db:
        ledger.record_receipt(db, receipt, replay=False)
    return {
        'receipt_id': receipt.receipt_id, 'key': receipt.key, 'replay': False,
        'cleared_tonnes': receipt.cleared_tonnes, 'started': receipt.started,
        'reported_at': receipt.reported_at,
    }


def remaining_tonnes(forecast_tonnes, progress: 'WorkProgress | None'):
    """按真实回传余量重算；未回传的工位沿用模型预计量。"""
    cleared = 0.0 if progress is None else progress.cleared_tonnes
    return round(max(0.0, forecast_tonnes - cleared), 4)
