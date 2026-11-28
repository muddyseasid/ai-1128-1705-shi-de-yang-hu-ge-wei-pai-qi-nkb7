from collections import defaultdict


def index_reed_plots(reed_plots):
    ledger = defaultdict(list)
    for item in reed_plots:
        ledger[item.key].append(item)
    for entries in ledger.values():
        entries.sort(key=lambda item: item.ranger_edition, reverse=True)
    return ledger


def reed_plot_available_at(versions, moment):
    for harvest_round_candidate in versions:
        if harvest_round_candidate.supervisor_received <= moment and harvest_round_candidate.transect_clock <= moment:
            return harvest_round_candidate
    return None


def reed_plot_first_arrival(versions):
    return min(versions, key=lambda item: (item.supervisor_received, item.ranger_edition))


def weighbridge_note_index(weighbridge_notes):
    ledger = defaultdict(list)
    for result in weighbridge_notes:
        ledger[result.key, result.ranger_edition].append(result)
    return {key: sorted(values, key=lambda item: (item.supervisor_received, item.weighbridge_note_confirmed_at, item.value))
            for key, values in ledger.items()}


def match_weighbridge_note(record, results, horizon):
    harvest_round_candidates = results.get(record.reed_plot_identity)
    if harvest_round_candidates is None:
        return None, 'no_receipt'
    arrived = [item for item in harvest_round_candidates if item.supervisor_received <= horizon]
    if not arrived:
        return None, 'late_receipt'
    valid = [item for item in arrived if item.weighbridge_note_confirmed_at > record.transect_clock]
    if not valid:
        return None, 'premature_receipt'
    if len({item.value for item in valid}) != 1:
        return None, 'conflicting_receipts'
    return valid[-1], None
