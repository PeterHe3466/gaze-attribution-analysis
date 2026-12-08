"""Descriptive post-stop screen-gaze probe; never changes extraction or exclusions."""
import hashlib
from io import BytesIO
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .common import require, write_csv, write_json
from .inputs import REQUIRED

REVIEW_REFERENCE = 0.5


def measure_poststop_screen_gaze(data, start_ms, end_ms, screen_roi):
    """Integrate observed screen gaze in [stop trigger, recording end).

    A sample supports at most one median sample interval and never extends past
    the next sample. Sampling gaps and invalid gaze remain unknown. No gap repair,
    400-ms visit threshold, restarted stop rule or final-frame padding is applied.
    """
    require(np.isfinite(start_ms) and np.isfinite(end_ms) and end_ms >= start_ms,
            'Invalid post-stop window')
    times = pd.to_numeric(data.frame_time, errors='raise').to_numpy(float)
    frames = pd.to_numeric(data.frame_no, errors='raise').to_numpy(float)
    require(len(times) >= 2 and np.isfinite(times).all() and np.isfinite(frames).all()
            and (np.diff(times) > 0).all() and (np.diff(frames) > 0).all(),
            'Probe requires increasing timestamps and frame numbers')
    require(start_ms >= times[0] - 1e-6 and end_ms <= times[-1] + 1e-6,
            'Post-stop window lies outside recorded frames')
    nominal = float(np.median(np.diff(times) / np.diff(frames)))
    require(np.isfinite(nominal) and nominal > 0, 'Invalid sample interval')
    left = np.maximum(times[:-1], start_ms)
    right = np.minimum(np.minimum(times[1:], times[:-1] + nominal), end_ms)
    weights = np.maximum(0., right - left) / 1000.
    x = pd.to_numeric(data.filtered_gaze_pos_x, errors='raise').to_numpy(float)[:-1]
    y = pd.to_numeric(data.filtered_gaze_pos_y, errors='raise').to_numpy(float)[:-1]
    pupil = pd.to_numeric(data['Screen-Space_pupil'], errors='raise').to_numpy(float)[:-1]
    tracked = np.isfinite(x) & np.isfinite(y) & np.isfinite(pupil) & (pupil > 0)
    inside = (tracked & (x >= screen_roi['x_min']) & (x <= screen_roi['x_max'])
              & (y >= screen_roi['y_min']) & (y <= screen_roi['y_max']))
    duration = (end_ms - start_ms) / 1000.
    looking = float(weights[inside].sum())
    outside = float(weights[tracked & ~inside].sum())
    sampling_gap = max(0., duration - float(weights.sum()))
    tracking_loss = float(weights[~tracked].sum())
    unknown = max(0., duration - looking - outside)
    require(np.isclose(looking + outside + unknown, duration, atol=1e-9, rtol=0),
            'Post-stop time accounting failed')
    return dict(observed_extra_screen_looking_s=looking,
                tracked_outside_screen_s=outside, unknown_delay_gaze_s=unknown,
                sampling_gap_s=sampling_gap, invalid_gaze_support_s=tracking_loss,
                delay_tracking_coverage=(looking + outside) / duration if duration > 0 else np.nan,
                nominal_sample_interval_ms=nominal)


def _read_probe_source(trial, data_root, expected_hashes):
    original = str(trial.source)
    candidates = [Path(original)]
    if data_root is not None:
        parts = Path(original).parts
        for index, part in enumerate(parts):
            if part.endswith('mo_data_pre'):
                relocated = Path(data_root).joinpath(*parts[index:])
                if relocated not in candidates:
                    candidates.append(relocated)
                break
    expected_hash = expected_hashes.get(original)
    any_present = False
    for path in candidates:
        if not path.is_file():
            continue
        any_present = True
        payload = path.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        if expected_hash is not None and digest != expected_hash:
            continue
        data = pd.read_csv(BytesIO(payload), usecols=REQUIRED)
        require(data.stimulus_file.dropna().unique().tolist() == [trial.expected_stimulus],
                'Probe source stimulus differs from trial record')
        require(data.trial_label.dropna().unique().tolist() == [f'Gaze_{trial.trial}'],
                'Probe source trial label differs from trial record')
        number = int(str(trial.participant).removeprefix('P'))
        require(set(pd.to_numeric(data.subject_code)) == {number},
                'Probe source participant differs from trial record')
        require(np.isclose(float(data.frame_time.iloc[-1]), trial.trial_end_ms, atol=1e-6, rtol=0),
                'Probe source end differs from trial record')
        return data, str(path), digest, expected_hash is not None
    if any_present:
        raise ValueError('Source file does not match the saved input checksum')
    raise FileNotFoundError('Post-processed trial source is unavailable')


def add_chronological_context(probe_trials, looking_trials):
    """Keep earlier-trial diagnostics; these are not the primary Pair 2 prompt."""
    result = probe_trials.copy()
    for name in ['exposure_context_review', 'has_later_recorded_test_trial']:
        result[name] = False
    result['context_review_status'] = ''
    source = looking_trials.set_index(['participant_id', 'trial'])
    for ident, block in result.groupby('participant_id', sort=False):
        observed_numbers = block.loc[block.recording_present, 'trial_number']
        last_recorded = int(observed_numbers.max()) if len(observed_numbers) else 0
        extra = delay = unknown = prior_looking = 0.
        prior_count = prior_valid_looking = prior_unassessed = 0
        for index in block.sort_values('trial_number').index:
            row = result.loc[index]
            original = source.loc[(ident, row.trial)]
            current_valid = (bool(original.validation_pass) and original.total_status == 'valid'
                             and np.isfinite(original.total_s) and original.total_s > 0)
            ratio = extra / prior_looking if prior_looking > 0 else np.nan
            above_reference = bool(current_valid and np.isfinite(ratio) and ratio > REVIEW_REFERENCE)
            status = ('no_prior_test_trial' if prior_count == 0 else
                      'current_looking_time_unavailable' if not current_valid else
                      'prior_looking_reference_unavailable' if not np.isfinite(ratio) else
                      'soft_review_only' if above_reference else 'descriptive_only')
            values = dict(cumulative_extra_looking_before_trial_s=extra,
                          cumulative_delay_before_trial_s=delay,
                          cumulative_unknown_delay_gaze_before_trial_s=unknown,
                          prior_valid_looking_time_s=prior_looking if prior_valid_looking else np.nan,
                          prior_test_trial_count=prior_count,
                          prior_trials_with_looking_time=prior_valid_looking,
                          prior_probe_unassessed_trial_count=prior_unassessed,
                          prior_extra_to_looking_ratio=ratio,
                          exposure_context_review=above_reference,
                          context_review_status=status,
                          has_later_recorded_test_trial=int(row.trial_number) < last_recorded)
            for name, value in values.items():
                result.loc[index, name] = value
            if np.isfinite(row.observed_extra_screen_looking_s):
                extra += float(row.observed_extra_screen_looking_s)
            if np.isfinite(row.delay_duration_s):
                delay += float(row.delay_duration_s)
            if np.isfinite(row.unknown_delay_gaze_s):
                unknown += float(row.unknown_delay_gaze_s)
            if not row.probe_assessed:
                prior_unassessed += 1
            if current_valid:
                prior_looking += float(original.total_s)
                prior_valid_looking += 1
            prior_count += 1
    for name in ['exposure_context_review', 'has_later_recorded_test_trial']:
        result[name] = result[name].astype(bool)
    for name in ['prior_test_trial_count', 'prior_trials_with_looking_time', 'prior_probe_unassessed_trial_count']:
        result[name] = result[name].astype(int)
    return result


def summarize_pair1_pair2_exposure(probe_trials, looking_trials, people):
    """Describe Pair 1 exposure before Pair 2 without changing pair eligibility.

    The denominator is the sum of retained, valid Test1/Test2 total-looking
    durations. Pair 2 outcomes never determine the dose or reference ratio.
    Unmeasured exposure stays missing; partial observed sums are labelled.
    """
    require(not looking_trials.duplicated(['participant_id', 'trial']).any(),
            'Duplicate trials in Pair 1 to Pair 2 exposure probe')
    require(not probe_trials.duplicated(['participant_id', 'trial']).any(),
            'Duplicate exposure records in Pair 1 to Pair 2 probe')
    rows = []
    for person in people.itertuples():
        source = looking_trials[looking_trials.participant_id.eq(person.participant_id)]
        probe = probe_trials[probe_trials.participant_id.eq(person.participant_id)
                             & probe_trials.trial.isin(['Test1', 'Test2'])]
        row = dict(participant_id=person.participant_id, group=person.group)
        for number, labels in [(1, ['Test1', 'Test2']), (2, ['Test3', 'Test4'])]:
            pair = source[source.trial.isin(labels)]
            valid = (pair.validation_pass & pair.total_status.eq('valid')
                     & np.isfinite(pair.total_s) & pair.total_s.gt(0))
            complete = len(pair) == 2 and set(pair.event) == {'New', 'Old'} and bool(valid.all())
            retained = bool(complete and pair.total_pair_retained.all())
            row[f'pair{number}_total_retained'] = retained
            row[f'pair{number}_valid_total_trial_count'] = int(valid.sum())
            row[f'pair{number}_recorded_trial_count'] = int(pair.source.notna().sum())
            row[f'pair{number}_available_formal_looking_s'] = float(pair.loc[valid, 'total_s'].sum(min_count=1))
            row[f'pair{number}_formal_looking_s'] = float(pair.total_s.sum()) if retained else np.nan
            for event in ['New', 'Old']:
                row[f'pair{number}_{event.lower()}_total_s'] = (
                    float(pair.loc[pair.event.eq(event), 'total_s'].iloc[0]) if retained else np.nan)
            row[f'pair{number}_new_minus_old_s'] = (
                row[f'pair{number}_new_total_s'] - row[f'pair{number}_old_total_s'])
        extra = float(probe.observed_extra_screen_looking_s.sum(min_count=1))
        delay = float(probe.delay_duration_s.sum(min_count=1))
        unknown = float(probe.unknown_delay_gaze_s.sum(min_count=1))
        outside = float(probe.tracked_outside_screen_s.sum(min_count=1))
        reference = row['pair1_formal_looking_s']
        ratio = extra / reference if np.isfinite(extra) and np.isfinite(reference) and reference > 0 else np.nan
        above = bool(np.isfinite(ratio) and ratio > REVIEW_REFERENCE)
        review = bool(above and row['pair2_total_retained'])
        assessed = int(probe.probe_assessed.sum())
        coverage_complete = len(probe) == 2 and assessed == 2
        status = ('pair1_formal_reference_unavailable' if not np.isfinite(reference) else
                  'pair1_extra_exposure_unavailable' if not np.isfinite(extra) else
                  'pair2_outcome_unavailable' if not row['pair2_total_retained'] else
                  'soft_review_pair2' if review else
                  'partial_exposure_coverage_no_high_observed_ratio' if not coverage_complete else
                  'observed_ratio_not_above_reference')
        row.update(pair1_observed_extra_screen_looking_s=extra,
                   pair1_known_poststop_delay_s=delay,
                   pair1_unknown_delay_gaze_s=unknown,
                   pair1_tracked_outside_screen_s=outside,
                   pair1_assessed_poststop_trial_count=assessed,
                   pair1_unassessed_trial_count=2 - assessed,
                   pair1_exposure_windows_assessed=coverage_complete,
                   pair1_delay_tracking_coverage=(extra + outside) / delay
                       if np.isfinite(delay) and delay > 0 else np.nan,
                   pair1_extra_to_formal_looking_ratio=ratio,
                   pair1_observed_ratio_above_reference=above,
                   pair2_review_suggested=review,
                   pair2_review_status=status,
                   pair2_minus_pair1_formal_looking_s=(row['pair2_formal_looking_s'] - reference),
                   pair2_minus_pair1_new_minus_old_s=(row['pair2_new_minus_old_s'] - row['pair1_new_minus_old_s']))
        rows.append(row)
    return pd.DataFrame(rows)


def extract_extra_exposure_probe(trials, people, rules, output, *, data_root=None, manifest=None):
    """Write trial/participant diagnostics while keeping all original data decisions."""
    hashes = {item['path']: item['sha256'] for item in (manifest or []) if 'sha256' in item}
    group_by_id = people.set_index('participant_id').group.to_dict()
    rows = []
    for trial in trials.itertuples():
        present = pd.notna(trial.source)
        trigger = trial.stop_reason == 'two_second_offscreen' and bool(trial.validation_pass)
        duration = max(0., (trial.trial_end_ms - trial.analysis_end_ms) / 1000.) if trigger else np.nan
        row = dict(participant_id=trial.participant_id, group=group_by_id[trial.participant_id],
                   trial=trial.trial, trial_number=int(str(trial.trial).removeprefix('Test')),
                   recording_present=present, total_looking_s=trial.total_s,
                   total_pair_retained=bool(trial.total_pair_retained),
                   delay_duration_s=duration, probe_assessed=False,
                   probe_status='not_assessed_missing_trial' if not present else 'not_assessed_no_stop_trigger',
                   source_path=None, source_sha256=None, source_verified_against_manifest=False,
                   observed_extra_screen_looking_s=np.nan, tracked_outside_screen_s=np.nan,
                   unknown_delay_gaze_s=duration, sampling_gap_s=np.nan,
                   invalid_gaze_support_s=np.nan, delay_tracking_coverage=np.nan,
                   nominal_sample_interval_ms=np.nan, probe_error=None)
        if trigger and present:
            if duration <= 1e-9:
                row.update(probe_assessed=True, probe_status='no_poststop_delay',
                           observed_extra_screen_looking_s=0., tracked_outside_screen_s=0.,
                           unknown_delay_gaze_s=0., sampling_gap_s=0., invalid_gaze_support_s=0.)
            else:
                try:
                    data, path, digest, verified = _read_probe_source(trial, data_root, hashes)
                    row.update(measure_poststop_screen_gaze(data, trial.analysis_end_ms,
                                                           trial.trial_end_ms, rules['screen_roi']))
                    row.update(probe_assessed=True, probe_status='assessed', source_path=path,
                               source_sha256=digest, source_verified_against_manifest=verified)
                except (OSError, ValueError, KeyError, TypeError) as error:
                    row.update(probe_status='not_assessed_source_or_window_error', probe_error=str(error))
        rows.append(row)
    probe_trials = add_chronological_context(pd.DataFrame(rows), trials)
    participants = []
    for person in people.itertuples():
        block = probe_trials[probe_trials.participant_id.eq(person.participant_id)]
        source = trials[trials.participant_id.eq(person.participant_id)]
        valid = source.validation_pass & source.total_status.eq('valid') & source.total_s.gt(0)
        looking = float(source.loc[valid, 'total_s'].sum(min_count=1))
        exposure = float(block.observed_extra_screen_looking_s.sum())
        earlier = float(block.loc[block.has_later_recorded_test_trial, 'observed_extra_screen_looking_s'].sum())
        later = exposure - earlier
        ratio = exposure / looking if np.isfinite(looking) and looking > 0 else np.nan
        context_trials = block.loc[block.exposure_context_review, 'trial'].tolist()
        participants.append(dict(participant_id=person.participant_id, group=person.group,
                                 total_delay_s=float(block.delay_duration_s.sum()),
                                 observed_extra_screen_looking_s=exposure,
                                 extra_looking_before_later_recorded_test_s=earlier,
                                 extra_looking_after_last_recorded_test_s=later,
                                 unknown_delay_gaze_s=float(block.unknown_delay_gaze_s.sum()),
                                 tracked_outside_screen_s=float(block.tracked_outside_screen_s.sum()),
                                 total_valid_trial_looking_s=looking,
                                 trials_with_total_looking_time=int(valid.sum()),
                                 expected_trial_count=len(source),
                                 descriptive_extra_to_looking_ratio=ratio,
                                 descriptive_ratio_above_half=bool(np.isfinite(ratio) and ratio > REVIEW_REFERENCE),
                                 exposure_context_review=bool(context_trials),
                                 context_review_trials=', '.join(context_trials),
                                 assessed_poststop_trial_count=int(block.probe_assessed.sum()),
                                 unassessed_poststop_window_count=int((block.delay_duration_s.gt(0) & ~block.probe_assessed).sum())))
    probe_people = pd.DataFrame(participants)
    pair_comparison = summarize_pair1_pair2_exposure(probe_trials, trials, people)
    pair_flags = pair_comparison[pair_comparison.pair2_review_suggested]
    context_flags = probe_trials[probe_trials.exposure_context_review]
    summary = dict(
        policy='descriptive_only_no_automatic_exclusions', review_reference_fraction=REVIEW_REFERENCE,
        definition='Valid on-screen gaze after the observed stop-rule trigger and before recording end; a proxy for extra visual exposure, not a fatigue diagnosis.',
        integration='Timestamp intervals clipped to the post-stop window and capped at one median sample interval; finite coordinates and positive finite pupil marker required. No gap repair or final-frame padding.',
        chronology='Primary review: Test1 + Test2 observed extra looking relative to their retained formal total looking; review applies only to retained Pair 2. Earlier-trial cumulative fields remain secondary diagnostics. Test3/Test4 exposure never enters the Pair 1 dose.',
        scope='Test phase only. Inter-trial gaps, familiarization exposure and actual on-screen content during delay are not verified. Missing tracking remains unknown, not observed looking-away.',
        threshold_note='50% is an exploratory descriptive reference, not a validated fatigue cutoff. No absolute-time cutoff or exclusion is introduced.',
        total_poststop_delay_s=float(probe_people.total_delay_s.sum()),
        observed_extra_screen_looking_s=float(probe_people.observed_extra_screen_looking_s.sum()),
        unknown_delay_gaze_s=float(probe_people.unknown_delay_gaze_s.sum()),
        tracked_outside_screen_s=float(probe_people.tracked_outside_screen_s.sum()),
        extra_looking_before_later_recorded_test_s=float(probe_people.extra_looking_before_later_recorded_test_s.sum()),
        extra_looking_after_last_recorded_test_s=float(probe_people.extra_looking_after_last_recorded_test_s.sum()),
        context_review_participants=int(context_flags.participant_id.nunique()),
        context_review_trials=len(context_flags),
        source_or_window_errors=int(probe_trials.probe_status.eq('not_assessed_source_or_window_error').sum()),
        source_files_verified=int(probe_trials.source_verified_against_manifest.sum()),
        flagged_trials=json.loads(context_flags.to_json(orient='records')),
        trial_context_note='Legacy earlier-trial diagnostic flags only; the primary audit prompt is pair1_to_pair2.pair2_review_suggested.',
        pair1_to_pair2=dict(
            reference_fraction=REVIEW_REFERENCE,
            denominator='Sum of valid, retained Test1 and Test2 total_s, not their mean, first-looking time, or any Pair 2 outcome.',
            numerator='Observed extra screen looking after the stop trigger in Test1 and Test2 only.',
            missingness='No-stop-trigger or unavailable sources are unassessed. Partial sums are labelled; all-unassessed exposure is missing. Unknown gaze is not treated as looking-away. A low observed ratio does not rule out unobserved exposure.',
            action='A strictly greater than 50% observed ratio prompts review of retained Pair 2 only. No automatic exclusion or fatigue diagnosis. High ratios without usable Pair 2 are recorded without a Pair 2 prompt.',
            participants=len(pair_comparison),
            both_pairs_retained=int((pair_comparison.pair1_total_retained & pair_comparison.pair2_total_retained).sum()),
            pair2_outcome_unavailable=int((~pair_comparison.pair2_total_retained).sum()),
            pair1_exposure_windows_assessed=int(pair_comparison.pair1_exposure_windows_assessed.sum()),
            pair1_observed_ratio_above_reference=int(pair_comparison.pair1_observed_ratio_above_reference.sum()),
            pair2_review_suggested=int(pair_comparison.pair2_review_suggested.sum()),
            high_ratio_without_retained_pair2=int((pair_comparison.pair1_observed_ratio_above_reference & ~pair_comparison.pair2_total_retained).sum()),
            status_counts=pair_comparison.pair2_review_status.value_counts().to_dict(),
            flagged_pairs=json.loads(pair_flags.to_json(orient='records')),
            high_ratio_without_pair2=json.loads(pair_comparison[
                pair_comparison.pair1_observed_ratio_above_reference & ~pair_comparison.pair2_total_retained
            ].to_json(orient='records'))))
    require(np.isclose(summary['observed_extra_screen_looking_s'] + summary['unknown_delay_gaze_s']
                       + summary['tracked_outside_screen_s'], summary['total_poststop_delay_s'],
                       atol=1e-8, rtol=0), 'Probe aggregate time accounting failed')
    write_csv(probe_trials, output / 'extra_exposure_trials.csv')
    write_csv(probe_people, output / 'extra_exposure_participants.csv')
    write_csv(pair_comparison, output / 'pair1_pair2_exposure.csv')
    write_json(output / 'extra_exposure_probe.json', summary)
    return probe_trials, probe_people, summary
