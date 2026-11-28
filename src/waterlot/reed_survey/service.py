from collections import Counter
import csv
from io import StringIO
from pathlib import Path

from .contracts import ReedPlotIntake, ReedPlotRejection
from .csvio import READING_FIELDS, RECEIPT_FIELDS, reed_plot_csv_stream, inbound_key, parse_weighbridge_note, parse_reed_plot, reed_plot_layout_matches


def _packet_lines(text, fields, conversion, label, exceptions):
    incoming = reed_plot_csv_stream(StringIO(text), fields)
    try:
        for entry in incoming:
            try:
                if reed_plot_layout_matches(entry):
                    yield incoming.line_num, conversion(entry)
                else:
                    raise ValueError('invalid_columns')
            except ValueError as error:
                exceptions[incoming.line_num] = ReedPlotRejection(incoming.line_num, inbound_key(entry), str(error))
    except csv.Error as error:
        raise ValueError(f'{label} at line {incoming.line_num}') from error


def import_reed_plots(text):
    ranger_amendment_conflicts, bad_lines, reed_plot_reference = set(), {}, {}
    packet_by_ticket = {}
    delivery_counts = Counter()
    for number, reed_plot in _packet_lines(text, READING_FIELDS, parse_reed_plot, 'malformed_csv', bad_lines):
        record_id = reed_plot.reed_plot_identity
        original_line, original = reed_plot_reference.setdefault(record_id, (number, reed_plot))
        if original_line == number:
            packet_by_ticket.setdefault(reed_plot.key, []).append(reed_plot)
        elif record_id in ranger_amendment_conflicts or original != reed_plot:
            ranger_amendment_conflicts.add(record_id)
            bad_lines.setdefault(original_line, ReedPlotRejection(original_line, reed_plot.key, 'conflicting_revision'))
            bad_lines[number] = ReedPlotRejection(number, reed_plot.key, 'conflicting_revision')
        else:
            delivery_counts[record_id] += 1
    unresolved_keys = {record_id[0] for record_id in ranger_amendment_conflicts}
    sorted_tickets = [sorted(packet_by_ticket[key], key=lambda item: item.ranger_edition)
                      for key in sorted(packet_by_ticket) if key not in unresolved_keys]
    verified = tuple(item for packet in sorted_tickets for item in packet)
    return ReedPlotIntake(verified, tuple(bad_lines[line] for line in sorted(bad_lines)), delivery_counts.total())


def import_weighbridge_notes(text):
    errors = {}
    deliveries = (entry for line, entry in _packet_lines(text, RECEIPT_FIELDS, parse_weighbridge_note, 'malformed_receipts', errors))
    completed = tuple(deliveries)
    return completed, tuple(errors.values())


def load_reed_plot_packet(directory: Path):
    source, weighbridge_notes = (directory.joinpath(filename).read_text(encoding='utf-8')
                        for filename in ('reed_survey.csv', 'ranger_cutoffs_receipts.csv'))
    accepted, reed_plot_rejections = import_weighbridge_notes(weighbridge_notes)
    return import_reed_plots(source), accepted, reed_plot_rejections
