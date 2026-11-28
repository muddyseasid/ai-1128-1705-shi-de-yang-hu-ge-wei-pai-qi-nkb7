import csv
from datetime import datetime, timezone
from math import isfinite
from unicodedata import normalize

from .contracts import ReedPlot, WeighbridgeNote
from ..settings import SIGNALS, COHORTS, CLASSIFIER

FIELDS = tuple(field[0] for field in SIGNALS)
BASE_FIELDS = (
    'key', 'revision', 'area', 'cohort', 'observed_at', 'received_at', 'due_at',
    'demand', 'impact', 'locked', 'clearance', 'phase',
)
READING_FIELDS = (*BASE_FIELDS, *FIELDS)
RECEIPT_FIELDS = ('key', 'revision', 'confirmed_at', 'received_at', 'value')


NATIVE_READING_COLUMNS = ('survey_plot', 'ranger_edition', 'habitat_zone', 'access_class', 'transect_clock', 'supervisor_received', 'daylight_limit', 'haul_units', 'conservation_rank', 'fence_closed', 'ranger_signed', 'survey_period') + FIELDS
NATIVE_RECEIPT_COLUMNS = ('survey_plot', 'ranger_edition', 'weighed_at', 'supervisor_recorded', 'cleared_tonnes')


def instant(text: str) -> datetime:
    value = datetime.fromisoformat(text.strip())
    if value.utcoffset() is None:
        raise ValueError('timezone_required')
    return value.astimezone(timezone.utc)


def unsigned(text: str, low: int, high: int, label: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise ValueError(label) from exc
    if not low <= value <= high:
        raise ValueError(label)
    return value


def flag(token: str) -> bool:
    value = token.strip().lower()
    if value not in {'yes', 'no'}:
        raise ValueError('invalid_flag')
    return value == 'yes'


def number(raw: str) -> float:
    value = float(normalize('NFKC', raw.strip()))
    if not isfinite(value):
        raise ValueError('nonfinite_measurement')
    return value


def _reading_cells(row):
    mapped = {}
    for input_name, native_name in zip(READING_FIELDS, NATIVE_READING_COLUMNS, strict=True):
        mapped[native_name] = row[input_name]
    return mapped


def _result_cells(row):
    return {
        'survey_plot': row['key'],
        'ranger_edition': row['revision'],
        'weighed_at': row['confirmed_at'],
        'supervisor_recorded': row['received_at'],
        'cleared_tonnes': row['value'],
    }


def _signal(token, label, low, high):
    text = token.strip()
    if text in ('', 'NA', 'NULL'):
        return None
    measured = number(text)
    if low <= measured <= high:
        return measured
    raise ValueError(f'outside_range:{label}')


def parse_reed_plot(row: dict[str, str]) -> ReedPlot:
    cells = row if 'survey_plot' in row else _reading_cells(row)
    key, habitat_zone = cells['survey_plot'].strip(), cells['habitat_zone'].strip()
    if not key or not habitat_zone or len(key) > 48 or any(c in key for c in '\r\n\t'):
        raise ValueError('invalid_ticket_key')
    survey_period = cells['survey_period']
    if survey_period not in {'history', 'current'}:
        raise ValueError('invalid_phase')
    reed_plot_observed, reed_plot_received, due = (instant(cells[name]) for name in ('transect_clock', 'supervisor_received', 'daylight_limit'))
    if reed_plot_received < reed_plot_observed or due <= reed_plot_observed:
        raise ValueError('invalid_date_order')
    reed_height = _signal(row['reed_height'], 'reed_height', 25.0, 200.0)
    plot_area = _signal(row['plot_area'], 'plot_area', 1.0, 68.0)
    surface_water = _signal(row['surface_water'], 'surface_water', 0.0, 42.0)
    access_class = cells['access_class'].strip()
    if not access_class:
        raise ValueError('missing_cohort')
    if survey_period == 'history' and access_class not in COHORTS:
        raise ValueError('unknown_training_cohort')
    return ReedPlot(
        key=key, ranger_edition=unsigned(cells['ranger_edition'], 1, 999, 'invalid_revision'),
        habitat_zone=habitat_zone, access_class=access_class, transect_clock=reed_plot_observed, supervisor_received=reed_plot_received, daylight_limit=due,
        values=(reed_height, plot_area, surface_water), haul_units=unsigned(cells['haul_units'], 1, 24, 'invalid_demand'),
        conservation_rank=unsigned(cells['conservation_rank'], 1, 9, 'invalid_impact'), fence_closed=flag(cells['fence_closed']),
        ranger_signed=flag(cells['ranger_signed']), survey_period=survey_period,
    )


def parse_weighbridge_note(row: dict[str, str]) -> WeighbridgeNote:
    cells = row if 'survey_plot' in row else _result_cells(row)
    key = cells['survey_plot'].strip()
    confirmed, reed_plot_received = (instant(cells[field]) for field in ('weighed_at', 'supervisor_recorded'))
    value = number(cells['cleared_tonnes'])
    if not key or reed_plot_received < confirmed or value < 0 or (CLASSIFIER and value not in (0, 1)):
        raise ValueError('invalid_receipt')
    return WeighbridgeNote(key, unsigned(cells['ranger_edition'], 1, 999, 'invalid_revision'), confirmed, reed_plot_received, value)


def reed_plot_csv_stream(lines, reed_plot_columns):
    reader = csv.DictReader(lines, strict=True)
    if not reader.fieldnames:
        raise ValueError('empty_file')
    reader.fieldnames[0] = reader.fieldnames[0].lstrip('\ufeff')
    fields = reader.fieldnames
    if len(fields) != len(set(fields)):
        raise ValueError('invalid_header')
    native = NATIVE_READING_COLUMNS if reed_plot_columns == READING_FIELDS else NATIVE_RECEIPT_COLUMNS
    if set(fields) not in (set(native), set(reed_plot_columns)):
        raise ValueError('invalid_header')
    return reader


def reed_plot_layout_matches(row):
    return None not in row and all(value is not None for value in row.values())


def inbound_key(row):
    return row.get('survey_plot') or row.get('key') or ''
