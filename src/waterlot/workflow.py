from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

from .reed_survey.service import load_reed_plot_packet
from .ranger_cutoffs.contracts import RangerAmendmentWindow
from .ranger_cutoffs.service import trace_ranger_amendment, reconstruct_reed_plot_history
from .fen_features.service import describe_hauling_estimate_inputs, explain_indicators
from .biomass_forest.service import fit, estimate_reed_plot
from .fen_replay.service import replay_harvest_round, review_hauling_estimate
from .harvest_slots.contracts import HarvestRoundCapacity
from .harvest_slots.service import prepare_harvest_round, propose_harvest_round_line
from .haul_balance.service import compare, districts, harvest_round_physical_readout, balance_harvest_round
from .wetland_book.export import digest
from .settings import AREA_LIMIT, CHANNELS, CHANNEL_LIMITS, DEFAULT_BUDGET, SIGNALS, TARGET_NAME
from .settings import EVALUATION_END, FREEZE, VALIDATION_START, EMBARGO_HOURS, MODEL_LABEL, CAPACITY_LABEL

ROOT = Path(__file__).resolve().parents[2]


class HarvestRoundDesk:
    def __init__(self, records=ROOT / 'sample_data', ranger_amendment_window=None):
        self.ranger_amendment_window = ranger_amendment_window or RangerAmendmentWindow(VALIDATION_START, EVALUATION_END, FREEZE, EMBARGO_HOURS)
        self.reed_plot_intake, weighbridge_notes, self.weighbridge_note_rejections = load_reed_plot_packet(records)
        self.reed_plot_population = reconstruct_reed_plot_history(self.reed_plot_intake.records, weighbridge_notes, self.ranger_amendment_window)
        self.hauling_estimate_model = fit(self.reed_plot_population.hauling_estimate_training)
        self.habitat_check_report = replay_harvest_round(self.hauling_estimate_model, self.reed_plot_population.habitat_check_holdout)
        self.active_reed_plots = {row.key: row for row in self.reed_plot_population.active_reed_plots}
        self.hauling_estimates = {key: estimate_reed_plot(self.hauling_estimate_model, reed_plot, attribution=True) for key, reed_plot in self.active_reed_plots.items()}
        self.forecasts = {key: review_hauling_estimate(self.active_reed_plots[key], hauling_estimate, self.habitat_check_report)
                          for key, hauling_estimate in self.hauling_estimates.items()}
        self.replay = lru_cache(maxsize=16)(self._replay)

    def _replay(self, budget):
        return compare(self.hauling_estimate_model, self.habitat_check_report, self.reed_plot_population.habitat_check_holdout, self.harvest_round_capacity(budget)).json()

    def harvest_round_capacity(self, budget):
        if not isinstance(budget, int) or not 0 <= budget <= 150:
            raise ValueError('budget_out_of_range')
        return HarvestRoundCapacity(budget, CHANNEL_LIMITS, AREA_LIMIT)

    def harvest_round(self, budget=DEFAULT_BUDGET):
        harvest_round_capacity = self.harvest_round_capacity(budget)
        choices = [propose_harvest_round_line(row, self.forecasts[key], self.ranger_amendment_window.ranger_amendment_frozen_at) for key, row in self.active_reed_plots.items()]
        harvest_round = prepare_harvest_round(choices, harvest_round_capacity)
        audit = balance_harvest_round(harvest_round, harvest_round_capacity)
        rows = []
        for item in harvest_round.rows:
            key = item.propose_harvest_round_line.key
            rows.append({**item.reed_plot_reference(), **self.forecasts[key].serialize(),
                         'revision': self.active_reed_plots[key].ranger_edition, 'impact': self.active_reed_plots[key].conservation_rank,
                         'operational_evidence': harvest_round_physical_readout(self.active_reed_plots[key], self.forecasts[key].chosen, item, self.hauling_estimate_model.reed_plot_reference)})
        return {'budget': budget, 'freeze': self.ranger_amendment_window.ranger_amendment_frozen_at.isoformat(), 'audit': audit,
                'model_validated': self.habitat_check_report.usable, 'rows': rows, 'districts': districts(harvest_round)}

    def preview_harvest_round(self, budget=DEFAULT_BUDGET):
        harvest_round = self.harvest_round(budget)
        return {'plan': harvest_round, 'document': digest(harvest_round), 'backcheck': self.habitat_check_report.serialize(),
                'replay': self.replay(budget), 'dataset': self.reed_plot_population.counts(),
                'model': MODEL_LABEL, 'capacity_label': CAPACITY_LABEL, 'target': TARGET_NAME, 'channels': CHANNELS}

    def survey(self):
        return {'counts': self.reed_plot_population.counts(), 'retries': self.reed_plot_intake.reed_plot_retries,
                'rejected': [asdict(entry) for entry in self.reed_plot_intake.reed_plot_rejections],
                'invalid_receipts': [asdict(entry) for entry in self.weighbridge_note_rejections]}

    def detail(self, key):
        if key not in self.active_reed_plots:
            evidence = trace_ranger_amendment(self.reed_plot_population, key)
            return {'key': key, 'evidence': evidence} if evidence else None
        row = self.active_reed_plots[key]
        measurements = {label: value for (_, label, *_), value in zip(SIGNALS, row.values, strict=True)}
        return {'key': key, 'area': row.habitat_zone, 'cohort': row.access_class, 'due_at': row.daylight_limit.isoformat(),
                'evidence': trace_ranger_amendment(self.reed_plot_population, key), 'measurements': measurements,
                'indicators': explain_indicators(self.hauling_estimate_model.reed_plot_reference, row),
                'estimator': self.hauling_estimates[key].display(), 'review': self.forecasts[key].serialize()}

    def harvest_round_channel_audit(self):
        from .haul_balance.service import operations_readout
        from .harvest_slots.service import prepare_harvest_round, propose_harvest_round_line
        choices = [propose_harvest_round_line(row, self.forecasts[key], self.ranger_amendment_window.ranger_amendment_frozen_at) for key, row in self.active_reed_plots.items()]
        sheet = prepare_harvest_round(choices, self.harvest_round_capacity(DEFAULT_BUDGET))
        weighbridge_note_outcomes = {key: hauling_estimate.value for key, hauling_estimate in self.hauling_estimates.items()}
        return operations_readout(sheet, weighbridge_note_outcomes)

    def features(self):
        return describe_hauling_estimate_inputs(self.hauling_estimate_model.reed_plot_reference)

    def hauling_estimate_stability(self, key):
        from .biomass_forest.service import hauling_estimate_sensitivity
        reed_plot = self.active_reed_plots.get(key)
        return hauling_estimate_sensitivity(self.hauling_estimate_model, reed_plot) if reed_plot else None

    def stamps(self, key):
        from .ranger_cutoffs.service import reed_plot_offered_versions
        return reed_plot_offered_versions(self.reed_plot_population, self.reed_plot_intake.records, key)

    def habitat_check_signal_summary(self):
        from .fen_features.service import drift_report
        from .fen_replay.service import habitat_check_register
        return {'population': drift_report(self.reed_plot_population.hauling_estimate_training, self.active_reed_plots.values()),
                'cohorts': habitat_check_register(self.active_reed_plots.values(), self.hauling_estimates, self.habitat_check_report)}

    def alternatives(self, before, after):
        from .harvest_slots.service import scenario
        harvest_round_candidates = [propose_harvest_round_line(row, self.forecasts[key], self.ranger_amendment_window.ranger_amendment_frozen_at) for key, row in self.active_reed_plots.items()]
        return scenario(harvest_round_candidates, self.harvest_round_capacity(before), self.harvest_round_capacity(after))

    # ---- 当天进度回传与早晚班重排 ----

    def day_baseline(self, budget=DEFAULT_BUDGET):
        from .day_dispatch.baseline import baseline_sheet
        return baseline_sheet(self, budget)

    def day_progress(self, ledger):
        from .day_dispatch.baseline import load_last_applied
        return {
            'progress': [item.present() for item in ledger.all_progress()],
            'current_schedule': load_last_applied(ledger),
            'generation': ledger.current_generation(),
        }

    def accept_day_receipt(self, ledger, receipt):
        from .day_dispatch.progress import accept_progress_receipt
        return accept_progress_receipt(ledger, receipt, set(self.active_reed_plots))

    def day_replan(self, ledger, budget=DEFAULT_BUDGET, *, allow_signed_demotion=False):
        from .day_dispatch.baseline import load_last_applied
        from .day_dispatch.replan import arbitrate_replan
        previous = load_last_applied(ledger) or self.day_baseline(budget)
        verdict = arbitrate_replan(self, ledger, budget, previous,
                                   allow_signed_demotion=allow_signed_demotion)
        return verdict.present()
