import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, StrictInt

from .reed_survey.service import import_reed_plots
from .wetland_book.contracts import PublishError, StalePlan
from .wetland_book.export import export_harvest_round_csv
from .wetland_book.service import compare_ranger_book_entries, active_reed_plots, summarize_ranger_book, ranger_book_history, sign_harvest_round, read_ranger_book
from .wetland_book.storage import RangerBook
from .day_dispatch import DispatchLedger, ProgressReceipt, ReceiptError, ReplanError
from .settings import DEFAULT_BUDGET, TITLE
from .workflow import HarvestRoundDesk


def _versions(harvest_round_desk):
    from .ranger_cutoffs.vintages import index_reed_plots
    return [rows for key, rows in sorted(index_reed_plots(harvest_round_desk.reed_plot_intake.records).items()) if key in harvest_round_desk.active_reed_plots]


class PublishRequest(BaseModel):
    budget: StrictInt = Field(ge=0, le=150)
    expected_version: StrictInt = Field(ge=0)
    document: str = Field(pattern=r'^[0-9a-f]{64}$')
    operator: str = Field(min_length=1, max_length=40)


class DayReceiptRequest(BaseModel):
    receipt_id: str = Field(min_length=1, max_length=64)
    key: str = Field(min_length=1, max_length=32)
    reported_at: str = Field(min_length=16, max_length=40)
    cleared_tonnes: float = Field(ge=0)
    started: bool = False
    operator: str = Field(min_length=1, max_length=40)


class DayReplanRequest(BaseModel):
    budget: StrictInt = Field(default=DEFAULT_BUDGET, ge=0, le=150)
    allow_signed_demotion: bool = False


def create_app(harvest_round_desk=None, ranger_book=None, dispatch_ledger=None):
    harvest_round_desk = harvest_round_desk if harvest_round_desk is not None else HarvestRoundDesk()
    ranger_book = ranger_book if ranger_book is not None else RangerBook(Path(os.environ.get('APP_STATE', '.state')) / 'registrar.sqlite3')
    dispatch_ledger = dispatch_ledger if dispatch_ledger is not None else DispatchLedger(Path(os.environ.get('APP_STATE', '.state')) / 'dispatch.sqlite3')
    app = FastAPI(title=TITLE, version='1.0.0', description='样例训练、业务裁决与签发登记')


    @app.get('/healthz')
    def health():
        return {'status': 'ok', 'service': TITLE, 'live': len(harvest_round_desk.active_reed_plots), 'version': active_reed_plots(ranger_book)}

    @app.get('/api/plan')
    def harvest_round(budget: int = Query(DEFAULT_BUDGET, ge=0, le=150)):
        return {**harvest_round_desk.preview_harvest_round(budget), 'version': active_reed_plots(ranger_book)}

    @app.get('/api/inbox')
    def inbox():
        return harvest_round_desk.survey()

    @app.post('/api/inbox/check')
    async def check_csv(request: Request):
        content = bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content) > 256 * 1024:
                raise HTTPException(413, '本次校验最多接收 256 KiB 文本')
        try:
            habitat_check_report = import_reed_plots(content.decode('utf-8-sig'))
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return {'accepted': len(habitat_check_report.records), 'rejected': habitat_check_report.reed_plot_rejections, 'retries': habitat_check_report.reed_plot_retries}

    @app.get('/api/tickets/{key}')
    def detail(key: str):
        item = harvest_round_desk.detail(key)
        if item is None:
            raise HTTPException(404, '未找到可见单据')
        return item

    @app.get('/api/tickets/{key}/observations')
    def timestamps(key: str):
        if harvest_round_desk.detail(key) is None:
            raise HTTPException(404, '未找到可见单据')
        return {'key': key, 'events': harvest_round_desk.stamps(key)}

    @app.get('/api/tickets/{key}/sensitivity')
    def hauling_estimate_sensitivity(key: str):
        item = harvest_round_desk.hauling_estimate_stability(key)
        if item is None:
            raise HTTPException(404, '未找到当前单据')
        return item

    @app.get('/api/model/population')
    def population():
        return harvest_round_desk.habitat_check_signal_summary()

    @app.get('/api/plan/compare')
    def budget_replay(before: int = Query(DEFAULT_BUDGET, ge=0, le=150), after: int = Query(0, ge=0, le=150)):
        return harvest_round_desk.alternatives(before, after)

    @app.get('/api/release-compare')
    def release_replay(before: int = Query(ge=1), after: int = Query(ge=1)):
        changes = compare_ranger_book_entries(ranger_book, before, after)
        if changes is None:
            raise HTTPException(404, '至少一份签发版本不存在')
        return changes

    @app.get('/api/dispatch-history')
    def reed_plot_dispatch_history(habitat_zone: str = Query(min_length=1, max_length=32, alias='area')):
        from .ranger_cutoffs.service import reed_plot_dispatch_history as history_of_area
        return history_of_area(harvest_round_desk.reed_plot_population, harvest_round_desk.reed_plot_intake.records, habitat_zone)

    @app.get('/api/model/dispersion')
    def dispersion():
        from .fen_features.service import dispersion_report
        return dispersion_report(harvest_round_desk.reed_plot_population)

    @app.get('/api/model/worst-cases')
    def hauling_estimate_residuals(limit: int = Query(6, ge=1, le=20)):
        from .biomass_forest.service import worst_cases
        return {'rows': worst_cases(harvest_round_desk.hauling_estimate_model, harvest_round_desk.reed_plot_population.habitat_check_holdout, limit)}

    @app.get('/api/model/release-gate')
    def release_gate_gate():
        from .fen_replay.service import ranger_book_eligibility
        return ranger_book_eligibility(harvest_round_desk.habitat_check_report)

    @app.get('/api/plan/unmet')
    def unmet_review():
        from .harvest_slots.service import harvest_round_unmet
        from .harvest_slots.service import prepare_harvest_round, propose_harvest_round_line
        candidates = [propose_harvest_round_line(row, harvest_round_desk.forecasts[key], harvest_round_desk.ranger_amendment_window.ranger_amendment_frozen_at) for key, row in harvest_round_desk.active_reed_plots.items()]
        return {'rows': harvest_round_unmet(candidates, prepare_harvest_round(candidates, harvest_round_desk.harvest_round_capacity(DEFAULT_BUDGET)))}

    @app.get('/api/budget-curve')
    def curve(maximum: int = Query(30, ge=5, le=80), step: int = Query(5, ge=1, le=15)):
        from .haul_balance.service import harvest_round_budget_curve
        return {'rows': harvest_round_budget_curve(harvest_round_desk.hauling_estimate_model, harvest_round_desk.habitat_check_report, harvest_round_desk.reed_plot_population.habitat_check_holdout, maximum, step)}

    @app.get('/api/releases/{version}/summary')
    def release_summary(version: int):
        result = summarize_ranger_book(ranger_book, version)
        if result is None:
            raise HTTPException(404, '未找到签发版本')
        return result

    @app.get('/api/vintages')
    def vintage_overview():
        from .ranger_cutoffs.service import compare_ranger_amendments
        found = next((rows for rows in _versions(harvest_round_desk) if len(rows) > 1), None)
        if not found:
            raise HTTPException(404, '没有可供比较的修订')
        return compare_ranger_amendments(*sorted(found, key=lambda row: row.ranger_edition))

    @app.get('/api/plan/channels')
    def harvest_round_channels():
        return harvest_round_desk.harvest_round_channel_audit()

    @app.get('/api/ledger/rule')
    def ledger_rule():
        from .wetland_book.tax_rule import wetland_share
        candidates = tuple(harvest_round_desk.active_reed_plots.values())
        scheduled = {item['key'] for item in harvest_round_desk.harvest_round()['rows'] if item['status'] == 'scheduled'}
        return {'rule': '湿地保护比例',
                'rows': [{'key': row.key, 'share': wetland_share(row, row.key in scheduled)} for row in candidates]}

    @app.get('/api/model/reference')
    def reed_plot_reference():
        return harvest_round_desk.features()

    @app.get('/api/model/backcheck')
    def validation():
        return harvest_round_desk.habitat_check_report.serialize()

    @app.get('/api/plan.csv')
    def csv_plan(budget: int = Query(DEFAULT_BUDGET, ge=0, le=150)):
        body = export_harvest_round_csv(harvest_round_desk.harvest_round(budget))
        return Response(body, media_type='text/csv; charset=utf-8', headers={
            'Content-Disposition': 'attachment; filename="waterlot-plan.csv"', 'Cache-Control': 'no-store',
        })

    @app.get('/api/releases')
    def releases(limit: int = Query(30, ge=1, le=100), before: int | None = Query(None, ge=1)):
        return {'version': active_reed_plots(ranger_book), 'items': ranger_book_history(ranger_book, limit, before)}

    @app.get('/api/releases/{version}')
    def released(version: int):
        data = read_ranger_book(ranger_book, version)
        if data is None:
            raise HTTPException(404, '未找到签发版本')
        return data

    @app.post('/api/releases')
    def issue(request: PublishRequest):
        try:
            return sign_harvest_round(ranger_book, harvest_round_desk.harvest_round(request.budget), request.document, request.expected_version, request.operator)
        except StalePlan as exc:
            raise HTTPException(409, str(exc)) from exc
        except PublishError as exc:
            raise HTTPException(422, str(exc)) from exc

    # ---- 当天进度回传与早晚班重排 ----

    @app.get('/api/day/baseline')
    def day_baseline(budget: int = Query(DEFAULT_BUDGET, ge=0, le=150)):
        return harvest_round_desk.day_baseline(budget)

    @app.get('/api/day/progress')
    def day_progress():
        return harvest_round_desk.day_progress(dispatch_ledger)

    @app.post('/api/day/receipts')
    def day_receipt(request: DayReceiptRequest):
        receipt = ProgressReceipt(request.receipt_id.strip(), request.key.strip(), request.reported_at,
                                  request.cleared_tonnes, request.started, request.operator.strip())
        try:
            return harvest_round_desk.accept_day_receipt(dispatch_ledger, receipt)
        except ReceiptError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post('/api/day/replan')
    def day_replan(request: DayReplanRequest):
        try:
            return harvest_round_desk.day_replan(dispatch_ledger, request.budget,
                                                 allow_signed_demotion=request.allow_signed_demotion)
        except ReplanError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get('/api/day/schedules/{generation}')
    def day_schedule(generation: int):
        record = dispatch_ledger.read_schedule(generation)
        if record is None:
            raise HTTPException(404, '未找到该排期版本')
        import json as _json
        return {'generation': record['generation'], 'applied': bool(record['applied']),
                'reason': record['reason'], 'created_at': record['created_at'],
                'plan': _json.loads(record['body'])}

    return app
