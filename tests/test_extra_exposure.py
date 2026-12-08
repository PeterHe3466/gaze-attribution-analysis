"""Independent interval and chronology examples for the descriptive audit probe."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from gaze_pipeline.audit import write_audit
from gaze_pipeline.configuration import load_config
from gaze_pipeline.extra_exposure import (add_chronological_context,
                                          extract_extra_exposure_probe,
                                          measure_poststop_screen_gaze,
                                          summarize_pair1_pair2_exposure)

ROOT = Path(__file__).resolve().parents[1]
PATHS = dict(data_root=ROOT.parent/'data_pre', order_file=ROOT.parent/'data_pre/Gaze-Order.xlsx',
             output_root=ROOT.parent/'Analysis output')
_, CONFIG = load_config(ROOT/'config.json', ROOT, paths=PATHS)
ROI = CONFIG['rules']['screen_roi']


def frames(times, numbers=None):
    return pd.DataFrame(dict(frame_time=times,
                             frame_no=numbers if numbers is not None else np.arange(len(times)),
                             filtered_gaze_pos_x=.5, filtered_gaze_pos_y=.5,
                             **{'Screen-Space_pupil': 4.}))


def examples(folder, delayed=(1,)):
    trials = []
    for number in [1, 2, 3, 4]:
        event = 'New' if number % 2 else 'Old'
        stimulus = f'Con-Left-{event}.mp4'
        path = folder / f'001_Gaze_Test{number}.csv'
        data = frames(np.arange(0., 101., 20.))
        data['stimulus_file'] = stimulus
        data['trial_label'] = f'Gaze_Test{number}'
        data['subject_code'] = 1
        data.to_csv(path, index=False)
        trials.append(dict(participant_id='8mo_P001', participant='P001', age_months=8,
                           condition='Con', trial=f'Test{number}', pair_number=(number+1)//2,
                           event=event, source=str(path), expected_stimulus=stimulus,
                           validation_pass=True, first_status='valid', total_status='valid',
                           total_s=.02, first_pair_retained=True, total_pair_retained=True,
                           stop_reason='two_second_offscreen', trial_end_ms=100.,
                           analysis_end_ms=60. if number in delayed else 100.))
    people = pd.DataFrame([dict(participant_id='8mo_P001', age_months=8, group='8mo_CON',
                                first_pairs_retained=2, total_pairs_retained=2)])
    return pd.DataFrame(trials), people


class ExtraExposureTests(unittest.TestCase):
    def temporary(self):
        directory = ROOT/'.test-tmp'
        directory.mkdir(exist_ok=True)
        return tempfile.TemporaryDirectory(dir=directory)

    def test_exact_boundaries_unknown_tracking_and_no_last_frame_padding(self):
        data = frames([0., 20., 40., 60., 80., 100.])
        data.loc[2, ['filtered_gaze_pos_x', 'Screen-Space_pupil']] = np.nan
        data.loc[3, 'filtered_gaze_pos_x'] = 1.2
        result = measure_poststop_screen_gaze(data, 10., 90., ROI)
        self.assertAlmostEqual(result['observed_extra_screen_looking_s'], .04)
        self.assertAlmostEqual(result['tracked_outside_screen_s'], .02)
        self.assertAlmostEqual(result['unknown_delay_gaze_s'], .02)
        self.assertAlmostEqual(result['delay_tracking_coverage'], .75)
        final = measure_poststop_screen_gaze(data, 80., 100., ROI)
        self.assertAlmostEqual(final['observed_extra_screen_looking_s'], .02)

    def test_large_sampling_gap_is_unknown_not_interpolated_looking(self):
        data = frames([0., 20., 40., 1040., 1060.], [0, 1, 2, 52, 53])
        result = measure_poststop_screen_gaze(data, 0., 1060., ROI)
        self.assertAlmostEqual(result['observed_extra_screen_looking_s'], .08)
        self.assertAlmostEqual(result['unknown_delay_gaze_s'], .98)
        self.assertAlmostEqual(result['sampling_gap_s'], .98)

    def test_invalid_pupil_marker_is_not_classified_as_observed_looking_away(self):
        data = frames([0., 20., 40.])
        data['filtered_gaze_pos_x'] = 1.2
        data['Screen-Space_pupil'] = np.nan
        result = measure_poststop_screen_gaze(data, 0., 40., ROI)
        self.assertEqual(result['observed_extra_screen_looking_s'], 0.)
        self.assertEqual(result['tracked_outside_screen_s'], 0.)
        self.assertAlmostEqual(result['unknown_delay_gaze_s'], .04)

    def test_exposure_after_final_recorded_trial_does_not_flag_earlier_trials(self):
        with self.temporary() as temporary:
            folder = Path(temporary)
            trials, people = examples(folder, delayed=(4,))
            before = trials.copy(deep=True)
            trace, participants, summary = extract_extra_exposure_probe(trials, people, CONFIG['rules'], folder)
            self.assertAlmostEqual(participants.iloc[0].observed_extra_screen_looking_s, .04)
            self.assertEqual(participants.iloc[0].extra_looking_before_later_recorded_test_s, 0.)
            self.assertAlmostEqual(participants.iloc[0].extra_looking_after_last_recorded_test_s, .04)
            self.assertFalse(trace.exposure_context_review.any())
            self.assertEqual(summary['context_review_trials'], 0)
            self.assertEqual(trace.cumulative_extra_looking_before_trial_s.tolist(), [0., 0., 0., 0.])
            pd.testing.assert_frame_equal(trials, before)

    def test_chronological_ratio_uses_previous_looking_not_current_outcome(self):
        with self.temporary() as temporary:
            folder = Path(temporary)
            trials, people = examples(folder, delayed=(1,))
            trace, _, _ = extract_extra_exposure_probe(trials, people, CONFIG['rules'], folder)
            self.assertEqual(trace.exposure_context_review.tolist(), [False, True, True, True])
            self.assertAlmostEqual(trace.iloc[1].prior_extra_to_looking_ratio, 2.)
            changed = trials.copy(deep=True)
            changed.loc[changed.trial.eq('Test2'), 'total_s'] = 100.
            recalculated = add_chronological_context(trace, changed)
            self.assertEqual(recalculated.iloc[1].prior_extra_to_looking_ratio, trace.iloc[1].prior_extra_to_looking_ratio)
            self.assertFalse(recalculated.iloc[2].exposure_context_review)
            # Exactly 50% is a descriptive value, not a review prompt.
            boundary = trials.copy(deep=True)
            boundary.loc[boundary.trial.eq('Test1'), 'total_s'] = .08
            exact = add_chronological_context(trace, boundary)
            self.assertAlmostEqual(exact.iloc[1].prior_extra_to_looking_ratio, .5)
            self.assertFalse(exact.iloc[1].exposure_context_review)

    def test_unavailable_or_changed_source_remains_unknown_without_dropping_data(self):
        with self.temporary() as temporary:
            folder = Path(temporary)
            trials, people = examples(folder)
            bad = [dict(path=trials.iloc[0].source, sha256='0'*64)]
            trace, participants, summary = extract_extra_exposure_probe(trials, people, CONFIG['rules'], folder, manifest=bad)
            self.assertEqual(len(trace), 4)
            self.assertEqual(len(participants), 1)
            self.assertEqual(summary['source_or_window_errors'], 1)
            self.assertTrue(np.isnan(trace.iloc[0].observed_extra_screen_looking_s))
            self.assertAlmostEqual(trace.iloc[0].unknown_delay_gaze_s, .04)
            self.assertFalse(trace.exposure_context_review.any())

    def test_pair1_dose_excludes_pair2_exposure_and_preserves_input(self):
        with self.temporary() as temporary:
            folder = Path(temporary)
            trials, people = examples(folder, delayed=(1, 3, 4))
            before = trials.copy(deep=True)
            trace, _, summary = extract_extra_exposure_probe(trials, people, CONFIG['rules'], folder)
            comparison = pd.read_csv(folder/'pair1_pair2_exposure.csv')
            pair = comparison.iloc[0]
            self.assertAlmostEqual(pair.pair1_observed_extra_screen_looking_s, .04)
            self.assertAlmostEqual(pair.pair1_formal_looking_s, .04)
            self.assertAlmostEqual(pair.pair1_extra_to_formal_looking_ratio, 1.)
            self.assertTrue(pair.pair2_review_suggested)
            self.assertEqual(summary['pair1_to_pair2']['pair2_review_suggested'], 1)
            trace.loc[trace.trial.isin(['Test3', 'Test4']), 'observed_extra_screen_looking_s'] = 999.
            again = summarize_pair1_pair2_exposure(trace, trials, people)
            self.assertEqual(again.iloc[0].pair1_extra_to_formal_looking_ratio, 1.)
            pd.testing.assert_frame_equal(trials, before)

    def test_pair2_outcome_values_do_not_determine_review_or_denominator(self):
        with self.temporary() as temporary:
            folder = Path(temporary)
            trials, people = examples(folder)
            trace, _, _ = extract_extra_exposure_probe(trials, people, CONFIG['rules'], folder)
            changed = trials.copy(deep=True)
            changed.loc[changed.trial.eq('Test3'), 'total_s'] = 100.
            changed.loc[changed.trial.eq('Test4'), 'total_s'] = 200.
            pair = summarize_pair1_pair2_exposure(trace, changed, people).iloc[0]
            self.assertEqual(pair.pair1_extra_to_formal_looking_ratio, 1.)
            self.assertTrue(pair.pair2_review_suggested)
            self.assertEqual(pair.pair2_formal_looking_s, 300.)
            self.assertEqual(pair.pair2_new_minus_old_s, -100.)
            self.assertAlmostEqual(pair.pair2_minus_pair1_formal_looking_s, 299.96)
            self.assertEqual(pair.pair2_minus_pair1_new_minus_old_s, -100.)

    def test_pair_threshold_is_strict_and_uses_sum_not_average(self):
        with self.temporary() as temporary:
            folder = Path(temporary)
            trials, people = examples(folder)
            trace, _, _ = extract_extra_exposure_probe(trials, people, CONFIG['rules'], folder)
            trials.loc[trials.trial.isin(['Test1', 'Test2']), 'total_s'] = .04
            exact = summarize_pair1_pair2_exposure(trace, trials, people).iloc[0]
            self.assertEqual(exact.pair1_extra_to_formal_looking_ratio, .5)
            self.assertFalse(exact.pair2_review_suggested)
            trials.loc[trials.trial.eq('Test1'), 'total_s'] = .039
            above = summarize_pair1_pair2_exposure(trace, trials, people).iloc[0]
            self.assertTrue(above.pair2_review_suggested)

    def test_high_pair1_exposure_without_retained_pair2_does_not_exclude_pair1(self):
        with self.temporary() as temporary:
            folder = Path(temporary)
            trials, people = examples(folder)
            trials.loc[trials.trial.isin(['Test3', 'Test4']), 'total_pair_retained'] = False
            trace, _, summary = extract_extra_exposure_probe(trials, people, CONFIG['rules'], folder)
            pair = summarize_pair1_pair2_exposure(trace, trials, people).iloc[0]
            self.assertTrue(pair.pair1_total_retained)
            self.assertTrue(pair.pair1_observed_ratio_above_reference)
            self.assertFalse(pair.pair2_review_suggested)
            self.assertEqual(pair.pair2_review_status, 'pair2_outcome_unavailable')
            self.assertTrue(np.isnan(pair.pair2_new_total_s))
            self.assertEqual(summary['pair1_to_pair2']['high_ratio_without_retained_pair2'], 1)
            self.assertEqual(len(trace), 4)

    def test_pair1_missing_reference_cannot_be_replaced_with_partial_trial_or_zero(self):
        with self.temporary() as temporary:
            folder = Path(temporary)
            trials, people = examples(folder)
            trace, _, _ = extract_extra_exposure_probe(trials, people, CONFIG['rules'], folder)
            trials.loc[trials.trial.eq('Test2'), ['total_s']] = np.nan
            trials.loc[trials.trial.eq('Test2'), 'validation_pass'] = False
            trials.loc[trials.trial.isin(['Test1', 'Test2']), 'total_pair_retained'] = False
            pair = summarize_pair1_pair2_exposure(trace, trials, people).iloc[0]
            self.assertAlmostEqual(pair.pair1_available_formal_looking_s, .02)
            self.assertTrue(np.isnan(pair.pair1_formal_looking_s))
            self.assertTrue(np.isnan(pair.pair1_extra_to_formal_looking_ratio))
            self.assertEqual(pair.pair2_review_status, 'pair1_formal_reference_unavailable')
            self.assertFalse(pair.pair2_review_suggested)

    def test_unassessed_pair1_exposure_is_missing_and_partial_high_sum_is_labelled(self):
        with self.temporary() as temporary:
            folder = Path(temporary)
            trials, people = examples(folder)
            trials.loc[trials.trial.isin(['Test1', 'Test2']), 'stop_reason'] = 'recording_end'
            trace, _, _ = extract_extra_exposure_probe(trials, people, CONFIG['rules'], folder)
            missing = summarize_pair1_pair2_exposure(trace, trials, people).iloc[0]
            self.assertTrue(np.isnan(missing.pair1_observed_extra_screen_looking_s))
            self.assertTrue(np.isnan(missing.pair1_extra_to_formal_looking_ratio))
            self.assertEqual(missing.pair2_review_status, 'pair1_extra_exposure_unavailable')
            trials.loc[trials.trial.eq('Test1'), 'stop_reason'] = 'two_second_offscreen'
            trace, _, _ = extract_extra_exposure_probe(trials, people, CONFIG['rules'], folder)
            partial = summarize_pair1_pair2_exposure(trace, trials, people).iloc[0]
            self.assertTrue(partial.pair2_review_suggested)
            self.assertEqual(partial.pair1_assessed_poststop_trial_count, 1)
            self.assertEqual(partial.pair1_unassessed_trial_count, 1)
            self.assertFalse(partial.pair1_exposure_windows_assessed)
            trials.loc[trials.trial.isin(['Test1', 'Test2']), 'total_s'] = 1.
            low = summarize_pair1_pair2_exposure(trace, trials, people).iloc[0]
            self.assertEqual(low.pair2_review_status, 'partial_exposure_coverage_no_high_observed_ratio')
            self.assertFalse(low.pair2_review_suggested)

    def test_source_checksums_and_audit_keep_inclusion_decisions(self):
        with self.temporary() as temporary:
            folder = Path(temporary)
            trials, people = examples(folder)
            manifest = [dict(path=trials.iloc[0].source,
                             sha256=hashlib.sha256(Path(trials.iloc[0].source).read_bytes()).hexdigest())]
            (folder/'input_manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
            record = dict(run_id='synthetic', started_utc='2026-12-08T00:00:00Z',
                          git=dict(commit='test', dirty=False), executed_analyses=['looking_time'])
            config_before = deepcopy(CONFIG)
            summary = write_audit(trials, people, {}, CONFIG, record, {}, folder)
            self.assertEqual(summary['participants']['excluded_total'], 0)
            self.assertEqual(summary['trials']['total_retained'], 4)
            self.assertEqual(summary['extra_exposure_probe']['source_files_verified'], 1)
            self.assertEqual(summary['extra_exposure_probe']['policy'], 'descriptive_only_no_automatic_exclusions')
            self.assertEqual(CONFIG, config_before)
            self.assertIn('no automatic exclusion', (folder/'audit.md').read_text(encoding='utf-8'))
            self.assertTrue((folder/'extra_exposure_trials.csv').is_file())
            self.assertTrue((folder/'pair1_pair2_exposure.csv').is_file())
            self.assertEqual(summary['extra_exposure_probe']['pair1_to_pair2']['pair2_review_suggested'], 1)
            self.assertIn('Pair 1 -> Pair 2', (folder/'audit.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
