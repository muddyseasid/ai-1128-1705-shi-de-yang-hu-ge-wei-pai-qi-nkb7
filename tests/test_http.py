import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from waterlot.api import create_app
from waterlot.wetland_book.storage import RangerBook
from waterlot.settings import DEFAULT_BUDGET


@pytest.fixture
def client(harvest_round_desk, tmp_path):
    from waterlot.day_dispatch import DispatchLedger
    return TestClient(create_app(harvest_round_desk,
                                 RangerBook(tmp_path / 'integration.sqlite3'),
                                 DispatchLedger(tmp_path / 'dispatch.sqlite3')))


def test_health_and_model_backcheck(client, harvest_round_desk):
    health = client.get('/healthz').json()
    assert health['status'] == 'ok' and health['live'] == len(harvest_round_desk.active_reed_plots)
    validation = client.get('/api/model/backcheck').json()
    assert validation['usable']
    assert validation['overall']['count'] == len(harvest_round_desk.reed_plot_population.habitat_check_holdout)
    assert client.get('/docs').status_code == 200


def test_http_publish_replay_and_csv_readback(client):
    result = client.get('/api/plan').json()
    payload = {'document': result['document'], 'expected_version': result['version'],
               'budget': result['plan']['budget'], 'operator': '接口回归验证'}
    published = client.post('/api/releases', json=payload)
    assert published.status_code == 200
    retry = client.post('/api/releases', json=payload)
    assert retry.json()['replay']
    frozen = client.get('/api/releases/1').json()
    assert frozen['plan'] == result['plan']
    sheet = client.get('/api/plan.csv')
    assert sheet.status_code == 200
    assert 'attachment' in sheet.headers['content-disposition']
    records = list(csv.reader(io.StringIO(sheet.text.lstrip('\ufeff'))))
    assert len(records) == len(frozen['plan']['rows']) + 1


def test_conflict_and_not_found_have_explicit_codes(client):
    result = client.get('/api/plan').json()
    payload = {'document': result['document'], 'expected_version': 2,
               'budget': result['plan']['budget'], 'operator': '未刷新台账'}
    assert client.post('/api/releases', json=payload).status_code == 409
    assert client.get('/api/releases/99').status_code == 404
    assert client.get('/api/tickets/missing').status_code == 404


def test_http_rejects_invalid_capacity_and_streams_sample_intake(client):
    assert client.get('/api/plan?budget=151').status_code == 422
    assert client.post('/api/inbox/check', content=b'wrong').status_code == 422
    assert client.post('/api/inbox/check', content=b'ab' * (128*1024 + 1)).status_code == 413
    count = client.get('/api/inbox').json()['counts']['training']
    assert count > 200


def test_root_ui_public_surface_matches_delivery(client):
    has_page = (Path(__file__).resolve().parents[1] / 'frontend' / 'index.html').is_file()
    root = client.get('/')
    assert root.status_code == (200 if has_page else 404)
    if has_page:
        assert '<html lang="zh-CN">' in root.text
        assert client.get('/assets/workbench.js').status_code == 200


def test_secondary_workflow_routes_read_actual_observations(client, harvest_round_eligible, harvest_round_desk):
    ranger_edition = client.get(f'/api/tickets/{harvest_round_eligible.key}/observations').json()
    assert ranger_edition['key'] == harvest_round_eligible.key
    assert any(event['selected'] for event in ranger_edition['events'])
    hauling_estimate_sensitivity = client.get(f'/api/tickets/{harvest_round_eligible.key}/sensitivity').json()
    assert len(hauling_estimate_sensitivity['signals']) == 3
    population = client.get('/api/model/population').json()
    assert all(sum(row['current']) == len(harvest_round_desk.active_reed_plots) for row in population['population'])
    delta = client.get('/api/plan/compare?before=0&after=30').json()
    assert delta['after_scheduled'] >= len(delta['in']) and delta['after_scheduled'] > delta['before_scheduled']
    assert client.get('/api/release-compare?before=1&after=2').status_code == 404


def test_release_comparison_only_reads_immutable_issued_versions(client):
    for number, budget in enumerate((DEFAULT_BUDGET, DEFAULT_BUDGET + 1)):
        ranger_amendment_snapshot = client.get('/api/plan', params={'budget': budget}).json()
        payload = {'document': ranger_amendment_snapshot['document'], 'expected_version': number,
                   'budget': budget, 'operator': '当班登记人'}
        assert client.post('/api/releases', json=payload).json()['version'] == number + 1
    over = client.get('/api/release-compare?before=1&after=2').json()
    assert over['from']['version'] == 1
    assert over['to']['version'] == 2
    assert all(item['fields'] for item in over['changed'])
    same = client.get('/api/release-compare?before=1&after=1').json()
    assert same['from'] == same['to']
    assert not same['changed']


def test_audit_endpoints_read_existing_plan_and_model_reports(client):
    from waterlot.settings import DEFAULT_BUDGET
    ranger_book_history = client.get('/api/dispatch-history',params={'area':'东区-1'})
    assert ranger_book_history.status_code == 200 and 'rows' in ranger_book_history.json()
    for path in ['/api/model/dispersion','/api/model/worst-cases?limit=3','/api/model/release-gate','/api/budget-curve?maximum=15&step=5']:
        response = client.get(path)
        assert response.status_code == 200, (path,response.text)
    harvest_round_unmet = client.get('/api/plan/unmet').json()
    assert isinstance(harvest_round_unmet['rows'],list)
    assert client.get('/api/dispatch-history?area=',).status_code == 422
    assert client.get('/api/model/worst-cases?limit=21').status_code == 422
    ranger_amendment_snapshot = client.get('/api/plan').json()
    client.post('/api/releases',json={'document':ranger_amendment_snapshot['document'],'expected_version':0,'budget':DEFAULT_BUDGET,'operator':'核验员'})
    summarize_ranger_book = client.get('/api/releases/1/summary')
    assert summarize_ranger_book.status_code == 200
    assert summarize_ranger_book.json()['issued_at'] and summarize_ranger_book.json()['document'] == ranger_amendment_snapshot['document']
    assert client.get('/api/releases/0/summary').status_code == 404


def test_operations_audit_routes_have_real_payloads(client, harvest_round_desk):
    harvest_round_channels = client.get('/api/plan/channels')
    assert harvest_round_channels.status_code == 200
    assert [item['opening'] for item in harvest_round_channels.json()['channels']] == list(harvest_round_desk.harvest_round_capacity(harvest_round_desk.harvest_round()['budget']).harvest_round_channels)
    ranger_edition = client.get('/api/vintages')
    assert ranger_edition.status_code == 200
    assert ranger_edition.json()['to'] > ranger_edition.json()['from']
    assert len(ranger_edition.json()['changes']) >= 1


def test_native_evidence_survives_export_and_immutable_release(client):
    harvest_round = client.get('/api/plan').json()
    rows = harvest_round['plan']['rows']
    scheduled = next(row for row in rows if row['status'] == 'scheduled')
    fence_closed = next(row for row in rows if row['status'] == 'held')
    proof = scheduled['operational_evidence']
    assert len(proof['quantities']) == 4
    assert all(isinstance(amount, (int, float)) and amount >= 0 for amount in proof['quantities'].values())
    assert not fence_closed['operational_evidence']['quantities']
    details = client.get('/api/tickets/' + scheduled['key']).json()
    assert len(details['indicators']) == 2
    assert all({'signal', 'label', 'value', 'uses_imputation'} <= item.keys() for item in details['indicators'])
    reed_plot_columns = next(csv.reader(io.StringIO(client.get('/api/plan.csv').text.lstrip('\ufeff'))))
    assert proof['name'] == reed_plot_columns[-1]
    request = {'budget': harvest_round['plan']['budget'], 'document': harvest_round['document'],
               'expected_version': harvest_round['version'], 'operator': '原始表字段验收'}
    assert client.post('/api/releases', json=request).status_code == 200
    issued = client.get('/api/releases/1').json()['plan']['rows']
    assert next(row for row in issued if row['key'] == scheduled['key'])['operational_evidence'] == proof


def test_day_dispatch_baseline_shifts_and_progress_readback(client):
    baseline = client.get('/api/day/baseline').json()
    scheduled = [row for row in baseline['rows'] if row['status'] == 'scheduled']
    assert scheduled and baseline['shifts']['early']['keys']
    assert set(baseline['shifts']['early']['keys']).isdisjoint(baseline['shifts']['late']['keys'])
    progress = client.get('/api/day/progress').json()
    assert progress['generation'] == 0 and progress['progress'] == []
    assert client.get('/api/day/schedules/99').status_code == 404


def test_day_receipt_replay_is_idempotent_and_replan_reads_back(client):
    baseline = client.get('/api/day/baseline').json()
    key = next(row['key'] for row in baseline['rows'] if row['status'] == 'scheduled')
    payload = {'receipt_id': 'http-1', 'key': key, 'reported_at': '2026-10-15T13:00:00+00:00',
               'cleared_tonnes': 0.75, 'started': True, 'operator': '接口值班员'}
    first = client.post('/api/day/receipts', json=payload)
    assert first.status_code == 200 and first.json()['replay'] is False
    retry = client.post('/api/day/receipts', json=payload)
    assert retry.status_code == 200 and retry.json()['replay'] is True
    progress = client.get('/api/day/progress').json()
    assert len(progress['progress']) == 1 and progress['progress'][0]['updates'] == 1

    verdict = client.post('/api/day/replan', json={'budget': baseline['budget']})
    assert verdict.status_code == 200
    body = verdict.json()
    assert body['applied'] is True and body['generation'] >= 1
    readback = client.get(f"/api/day/schedules/{body['generation']}").json()
    assert readback['applied'] is True
    assert readback['plan']['rows'] == body['current']['rows']
    # 签发与导出回读同一排期：天调度基线与 /api/plan 同源。
    plan_keys = {row['key'] for row in client.get('/api/plan').json()['plan']['rows']}
    assert {row['key'] for row in baseline['rows']} == plan_keys


def test_day_receipt_validation_and_failed_replan_conflict(client):
    baseline = client.get('/api/day/baseline').json()
    bad = client.post('/api/day/receipts', json={
        'receipt_id': 'bad', 'key': 'NO-SUCH', 'reported_at': '2026-10-15T13:00:00+00:00',
        'cleared_tonnes': 1, 'started': False, 'operator': 'x'})
    assert bad.status_code == 422
    queued = next(row['key'] for row in baseline['rows'] if row['status'] == 'queued')
    client.post('/api/day/receipts', json={
        'receipt_id': 'kick', 'key': queued, 'reported_at': '2026-10-15T13:00:00+00:00',
        'cleared_tonnes': 0.2, 'started': True, 'operator': '现场'})
    rejected = client.post('/api/day/replan', json={'budget': baseline['budget']})
    assert rejected.status_code == 200
    assert rejected.json()['applied'] is False
    assert rejected.json()['reason'] == 'signed_shift_must_hold'
