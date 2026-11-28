import csv
import io
from concurrent.futures import ThreadPoolExecutor

import pytest

from waterlot.wetland_book.contracts import PublishError, StalePlan
from waterlot.wetland_book.export import digest, export_harvest_round_csv, spreadsheet
from waterlot.wetland_book.service import active_reed_plots, ranger_book_history, sign_harvest_round, read_ranger_book
from waterlot.wetland_book.storage import RangerBook
from waterlot.settings import DEFAULT_BUDGET


@pytest.fixture
def archive(tmp_path):
    return RangerBook(tmp_path / 'work' / 'register.sqlite3')


def test_trap_26_stale_version_preserves_signed_document(archive, harvest_round_desk):
    # TRAP-26
    before = harvest_round_desk.harvest_round(DEFAULT_BUDGET)
    after = harvest_round_desk.harvest_round(DEFAULT_BUDGET + 3)
    issued = sign_harvest_round(archive, before, digest(before), 0, '样例值班员')
    assert issued['version'] == 1
    with pytest.raises(StalePlan, match='register_changed'):
        sign_harvest_round(archive, after, digest(after), 0, '第二位值班员')
    assert ranger_book_history(archive)[0]['document'] == digest(before)
    assert digest(read_ranger_book(archive, 1)['plan']) == digest(before)


def test_retry_same_document_reuses_existing_version(archive, harvest_round_desk):
    data = harvest_round_desk.harvest_round()
    first = sign_harvest_round(archive, data, digest(data), 0, '第一堂班')
    retry = sign_harvest_round(archive, data, digest(data), 0, '第二堂班')
    assert retry == first | {'replay': True}
    assert len(ranger_book_history(archive)) == 1


def test_two_different_submissions_cannot_both_win(archive, harvest_round_desk):
    sheets = [harvest_round_desk.harvest_round(), harvest_round_desk.harvest_round(DEFAULT_BUDGET + 1)]
    def submit(sheet):
        try:
            return sign_harvest_round(archive, sheet, digest(sheet), 0, '当班复核员')['version']
        except StalePlan:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(submit, sheets))
    assert sorted(x for x in results if x is not None) == [1]
    assert len(ranger_book_history(archive)) == 1
    assert active_reed_plots(archive) == 1


def test_content_digest_checks_budget_and_decisions(archive, harvest_round_desk):
    original = harvest_round_desk.harvest_round()
    wrong = original | {'budget': 150}
    assert digest(original) != digest(wrong)
    with pytest.raises(StalePlan, match='plan_changed'):
        sign_harvest_round(archive, wrong, digest(original), 0, '调度员')
    assert active_reed_plots(archive) == 0


def test_empty_plan_and_blank_operator_cannot_be_signed(archive, harvest_round_desk):
    harvest_round = harvest_round_desk.harvest_round(0)
    with pytest.raises(PublishError, match='nothing_to_publish'):
        sign_harvest_round(archive, harvest_round, digest(harvest_round), 0, '试验席')
    with pytest.raises(PublishError, match='invalid_operator'):
        sign_harvest_round(archive, harvest_round, digest(harvest_round), 0, '   ')
    assert not ranger_book_history(archive)


def test_export_does_not_lose_held_and_queued_records(harvest_round_desk):
    harvest_round = harvest_round_desk.harvest_round()
    output = csv.DictReader(io.StringIO(export_harvest_round_csv(harvest_round).lstrip('\ufeff')))
    result = {row['单据']: row for row in output}
    assert len(result) == len(harvest_round['rows'])
    for item in harvest_round['rows']:
        assert result[item['key']]['状态'] == item['status']
        assert result[item['key']]['原因'] == item['reason']


@pytest.mark.parametrize('content', ['=3+2', '+1+2', '-1+2', ' @SUM(A1:B1)'])
def test_spreadsheet_cells_with_formulas_are_neutralized(content):
    assert spreadsheet(content).startswith("'")
    assert spreadsheet(13) == 13


def test_history_paginates_newest_first_and_reads_exact_version(archive, harvest_round_desk):
    v1, v2 = harvest_round_desk.harvest_round(), harvest_round_desk.harvest_round(DEFAULT_BUDGET + 1)
    sign_harvest_round(archive, v1, digest(v1), 0, '第一班')
    sign_harvest_round(archive, v2, digest(v2), 1, '第二班')
    assert ranger_book_history(archive, limit=1)[0]['version'] == 2
    assert ranger_book_history(archive, before=2)[0]['version'] == 1
    assert read_ranger_book(archive, 3) is None


def test_release_summary_is_a_read_only_view_of_the_immutable_plan(harvest_round_desk):
    from pathlib import Path
    from waterlot.wetland_book.export import ranger_book_signed_summary
    data = harvest_round_desk.harvest_round()
    ranger_book_entry = {'version':1,'document':digest(data),'operator':'值班员','issued_at':'2026-11-28T00:00:00Z','budget':data['budget'],'replay':False}
    summarize_ranger_book = ranger_book_signed_summary(ranger_book_entry, data)
    assert summarize_ranger_book['version'] == 1
    assert summarize_ranger_book['document'] == digest(data)
    assert sum(summarize_ranger_book['status_counts'].values()) == len(data['rows'])
    assert summarize_ranger_book['areas'] == len(data['districts'])
    assert not summarize_ranger_book['replayed']


def test_signed_summary_does_not_reopen_the_register_on_a_missing_version(archive):
    assert ranger_book_history(archive, limit=10) == []
    assert active_reed_plots(archive) == 0
