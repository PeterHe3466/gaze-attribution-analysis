from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from gaze_pipeline.audit import delay_looking_comparison, termination_table, write_audit
from gaze_pipeline.configuration import load_config
from main import publish_primary_files

ROOT = Path(__file__).resolve().parents[1]
PATHS = dict(data_root=ROOT.parent/'data_pre', order_file=ROOT.parent/'data_pre/Gaze-Order.xlsx', output_root=ROOT.parent/'Analysis output')
_, CONFIG = load_config(ROOT/'config.json', ROOT, paths=PATHS)


def trial(number, **overrides):
    row = dict(participant_id='8mo_SYNTHETIC', age_months=8, participant='SYNTHETIC', condition='Con',
               trial=f'Test{number}', pair_number=(number+1)//2, event='New' if number % 2 else 'Old',
               source='synthetic.csv', validation_pass=True, total_status='valid', first_status='valid', total_s=5.,
               stop_reason='recording_end', trial_end_ms=18000., analysis_end_ms=18000.,
               first_pair_retained=number <= 2, total_pair_retained=number <= 2)
    return {**row, **overrides}


class AuditTests(unittest.TestCase):
    def test_total_delay_and_half_looking_threshold_are_participant_specific(self):
        table = pd.DataFrame([
            trial(1, total_s=10., stop_reason='two_second_offscreen', trial_end_ms=38000.),
            trial(2, total_s=20., stop_reason='two_second_offscreen', trial_end_ms=53000.),
            trial(3, total_s=30.), trial(4, total_s=40.),
            *[trial(number, participant_id='8mo_OTHER', total_s=25.,
                    stop_reason='two_second_offscreen', trial_end_ms=30500.) for number in [1, 2, 3, 4]]])
        comparison = delay_looking_comparison(table, termination_table(table, CONFIG['rules'])).set_index('participant_id')
        person = comparison.loc['8mo_SYNTHETIC']
        self.assertEqual(person.total_delay_s, 55.)
        self.assertEqual(person.total_looking_time_s, 100.)
        self.assertAlmostEqual(person.delay_looking_ratio, .55)
        self.assertTrue(person.delay_exceeds_half_observed_looking_time)
        self.assertTrue(person.comparison_complete)
        self.assertEqual(person.comparison_status, 'above_half')
        # A separate participant has exactly 50%, which must not be flagged.
        self.assertEqual(comparison.loc['8mo_OTHER'].total_delay_s, 50.)
        self.assertFalse(comparison.loc['8mo_OTHER'].delay_exceeds_half_observed_looking_time)
        people = pd.DataFrame([dict(participant_id=ident, age_months=8, group='8mo_CON',
                                    first_pairs_retained=1, total_pairs_retained=1)
                               for ident in ['8mo_SYNTHETIC', '8mo_OTHER']])
        record = dict(run_id='synthetic_run', started_utc='2026-12-08T00:00:00Z', git=dict(commit='test', dirty=False),
                      executed_analyses=['looking_time'])
        test_root = ROOT/'.test-tmp'
        test_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=test_root) as temporary:
            output = Path(temporary)
            summary = write_audit(table, people, {}, CONFIG, record, {}, output)
            self.assertEqual(summary['termination']['total_delay_s'], 105.)
            self.assertNotIn('maximum_delay_s', summary['termination'])
            self.assertEqual(summary['delay_vs_looking']['participants_above_half_complete'], 1)
            text = (output/'audit.md').read_text(encoding='utf-8')
            self.assertIn('Total delay (s)', text)
            self.assertNotIn('Maximum delay (s)', text)
            self.assertIn('105.000 s', text)
            self.assertTrue((output/'delay_looking_comparison.csv').is_file())

    def test_partial_looking_times_are_flagged_as_partial_not_zero_filled(self):
        table = pd.DataFrame([
            trial(1, total_s=10., stop_reason='two_second_offscreen', trial_end_ms=29000.),
            trial(2, total_s=10., stop_reason='two_second_offscreen'),
            trial(3, source=None, total_s=np.nan, validation_pass=False, total_status='missing_trial'),
            trial(4, total_s=500., validation_pass=False, total_status='validation_failed')])
        result = delay_looking_comparison(table, termination_table(table, CONFIG['rules'])).iloc[0]
        self.assertEqual(result.total_delay_s, 11.)
        self.assertEqual(result.total_looking_time_s, 20.)
        self.assertEqual(result.trials_with_total_looking_time, 2)
        self.assertEqual(result.expected_trial_count, 4)
        self.assertFalse(result.comparison_complete)
        self.assertTrue(result.delay_exceeds_half_observed_looking_time)
        self.assertEqual(result.comparison_status, 'partial_above_half')

    def test_zero_or_unavailable_looking_time_does_not_create_a_ratio(self):
        for duration in [0., np.nan]:
            with self.subTest(duration=duration):
                table = pd.DataFrame([trial(number, total_s=duration, stop_reason='two_second_offscreen')
                                      for number in [1, 2, 3, 4]])
                result = delay_looking_comparison(table, termination_table(table, CONFIG['rules'])).iloc[0]
                self.assertEqual(result.total_delay_s, 0.)
                self.assertTrue(np.isnan(result.delay_looking_ratio))
                self.assertIsNone(result.delay_exceeds_half_observed_looking_time)
                self.assertEqual(result.comparison_status, 'not_assessed_no_positive_looking_time')

    def test_individually_valid_unpaired_trials_contribute_to_looking_sum(self):
        table = pd.DataFrame([trial(number, total_s=float(number),
                                    first_pair_retained=False, total_pair_retained=False)
                              for number in [1, 2, 3, 4]])
        result = delay_looking_comparison(table, termination_table(table, CONFIG['rules'])).iloc[0]
        self.assertEqual(result.total_looking_time_s, 10.)
        self.assertEqual(result.trials_with_total_looking_time, 4)
        self.assertTrue(result.comparison_complete)

    def test_early_is_review_only_and_delay_uses_rule_trigger(self):
        table = pd.DataFrame([
            trial(1, stop_reason='two_second_offscreen', analysis_end_ms=15000.),
            trial(2),
            trial(3, stop_reason='two_second_offscreen', analysis_end_ms=18000.),
            trial(4, stop_reason='measurement_end', analysis_end_ms=16000.)])
        audit = termination_table(table, CONFIG['rules'])
        self.assertEqual(audit.status.tolist(), ['delayed_termination', 'possible_early_termination_review',
                                                'rule_reached_at_recording_end', 'not_assessed_measurement_cap'])
        self.assertEqual(audit.iloc[0].delay_s, 3.)
        self.assertEqual(audit.iloc[0].rule_stop_s, 15.)
        self.assertTrue(audit.iloc[1].total_used)
        self.assertTrue(np.isnan(audit.iloc[1].delay_s))

    def test_missing_and_excluded_counts_are_separate(self):
        table = pd.DataFrame([
            trial(1, stop_reason='two_second_offscreen', analysis_end_ms=15000.), trial(2),
            trial(3, source=None, validation_pass=False, total_status='missing_trial', first_status='missing_trial'),
            trial(4, validation_pass=False, total_status='validation_failed', first_status='validation_failed')])
        people = pd.DataFrame([dict(participant_id='8mo_SYNTHETIC', age_months=8, group='8mo_CON',
                                     first_pairs_retained=1, total_pairs_retained=1)])
        record = dict(run_id='synthetic_run', started_utc='2026-11-18T00:00:00Z', git=dict(commit='test', dirty=False),
                      executed_analyses=['looking_time'])
        test_root = ROOT/'.test-tmp'
        test_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=test_root) as temporary:
            self.assertTrue(Path(temporary).resolve().is_relative_to(test_root.resolve()))
            ratios = {'roi_total': pd.DataFrame([dict(participant_id='8mo_SYNTHETIC', proportion_valid_pair_count=0)])}
            summary = write_audit(table, people, ratios, CONFIG, record, {}, Path(temporary))
            self.assertEqual(summary['trials']['missing'], 1)
            self.assertEqual(summary['trials']['total_present_but_excluded'], 1)
            self.assertEqual(summary['participants']['excluded_total'], 0)
            self.assertEqual(summary['termination']['possible_early_trials'], 1)
            self.assertEqual(summary['termination']['delayed_trials'], 1)
            self.assertEqual(summary['proportions']['roi_total']['participants_excluded'], 1)
            self.assertEqual(summary['proportion_pair_reductions'][0]['participant_id'], '8mo_SYNTHETIC')
            self.assertIn('Possible early termination', (Path(temporary)/'audit.md').read_text(encoding='utf-8'))

    def test_only_two_primary_files_are_published_and_snapshot_is_retained(self):
        test_root = ROOT/'.test-tmp'
        test_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=test_root) as temporary:
            root = Path(temporary)
            self.assertTrue(root.resolve().is_relative_to(test_root.resolve()))
            snapshot = root/'details'/'synthetic_run'
            snapshot.mkdir(parents=True)
            for name in ['analysis_ready.csv', 'audit.md', 'termination_trials.csv']:
                (snapshot/name).write_text('new run', encoding='utf-8')
            (root/'analysis_ready.csv').write_text('previous run', encoding='utf-8')
            publish_primary_files(snapshot, root)
            self.assertEqual(sorted(p.name for p in root.iterdir()), ['analysis_ready.csv', 'audit.md', 'details'])
            self.assertEqual((root/'analysis_ready.csv').read_text(), 'new run')
            self.assertTrue((snapshot/'analysis_ready.csv').is_file())
            self.assertFalse((root/'termination_trials.csv').exists())


if __name__ == '__main__':
    unittest.main()
