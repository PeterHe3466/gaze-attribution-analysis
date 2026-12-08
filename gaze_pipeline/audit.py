"""A concise human-readable audit, plus detailed sample/trial records."""
import json

import numpy as np
import pandas as pd

from .common import write_csv, write_json
from .extra_exposure import extract_extra_exposure_probe


def termination_table(trials, rules):
    """Describe recording ends; do not infer button presses or exclude trials."""
    rows = []
    for tr in trials.itertuples():
        source_present = pd.notna(tr.source)
        delay = rule_stop = np.nan
        if not source_present:
            status = 'not_assessed_missing_trial'
        elif not tr.validation_pass:
            status = 'not_assessed_validation_failed'
        elif tr.total_status == 'no_measurement_frames':
            status = 'not_assessed_no_measurement_frames'
        elif tr.stop_reason == 'two_second_offscreen':
            rule_stop = tr.analysis_end_ms / 1000
            delay = max(0., (tr.trial_end_ms-tr.analysis_end_ms) / 1000)
            status = 'delayed_termination' if delay > 1e-9 else 'rule_reached_at_recording_end'
        elif tr.stop_reason == 'measurement_end':
            # A configured analysis cap does not establish an early recording end.
            status = 'not_assessed_measurement_cap'
        else:
            status = 'possible_early_termination_review'
        rows.append(dict(participant_id=tr.participant_id, age_months=tr.age_months,
                         group=f'{tr.age_months}mo_{rules["condition_labels"][tr.condition]}',
                         trial=tr.trial, pair_number=tr.pair_number, event=tr.event,
                         status=status, recording_end_s=tr.trial_end_ms/1000,
                         rule_stop_s=rule_stop, delay_s=delay,
                         validation_pass=bool(tr.validation_pass),
                         first_used=bool(tr.first_pair_retained), total_used=bool(tr.total_pair_retained)))
    return pd.DataFrame(rows)


def delay_looking_comparison(trials, terminations):
    """Compare observed positive delays with summed valid trial looking times.

    Use trial-level total looking, including individually valid unpaired trials,
    rather than first looks or participant event means. Partial trial coverage is
    explicit and cannot establish a complete four-trial comparison.
    """
    rows = []
    for ident, block in trials.groupby('participant_id', sort=False):
        endings = terminations[terminations.participant_id.eq(ident)]
        delays = endings.loc[endings.status.eq('delayed_termination'), 'delay_s']
        valid = block.validation_pass & block.total_status.eq('valid')
        durations = block.loc[valid, 'total_s']
        durations = durations[np.isfinite(durations) & durations.ge(0)]
        total_looking = float(durations.sum(min_count=1))
        total_delay = float(delays.sum())
        complete = len(durations) == len(block)
        assessable = np.isfinite(total_looking) and total_looking > 0
        ratio = total_delay / total_looking if assessable else np.nan
        above_half = bool(total_delay > 0.5 * total_looking) if assessable else None
        status = ('not_assessed_no_positive_looking_time' if not assessable else
                  ('above_half' if above_half else 'not_above_half') if complete else
                  ('partial_above_half' if above_half else 'partial_not_above_half'))
        rows.append(dict(participant_id=ident, age_months=int(block.age_months.iloc[0]),
                         group=endings.group.iloc[0],
                         expected_trial_count=len(block),
                         trials_with_total_looking_time=len(durations),
                         positive_delay_trial_count=len(delays),
                         total_delay_s=total_delay, total_looking_time_s=total_looking,
                         delay_looking_ratio=ratio,
                         delay_exceeds_half_observed_looking_time=above_half,
                         comparison_complete=complete, comparison_status=status))
    return pd.DataFrame(rows)


def _records(table):
    # pandas serializes NaN as JSON null and numpy scalars as native numbers.
    return json.loads(table.to_json(orient='records'))


def _trial_names(table):
    return ', '.join(table.sort_values('trial').trial.tolist()) or '—'


def _table(headers, rows):
    def cell(value):
        return str(value).replace('|', '/').replace('\n', ' ')
    return ['| '+' | '.join(headers)+' |', '| '+' | '.join(['---']*len(headers))+' |'] + [
        '| '+' | '.join(cell(v) for v in row)+' |' for row in rows]


def comparison_audit_lines(comparison, comparison_directory, revision_note=None):
    """Render a comparison section without rerunning extraction or other audits."""
    def display(value,digits=2):
        return f'{value:.{digits}f}' if value is not None else 'unavailable'
    lines=['', '## 4. Object-side ROI specified group comparisons', '',
           '**Ball proportion = object-side ROI looking / (object-side ROI + empty-side ROI looking).** '
           'Trial ratios are calculated before averaging retained same-event trials within each infant. Group summaries weight infants equally.',
           f'Available infants: {comparison["participants_available"]} of {comparison["participants"]}. '
           'Zero denominators are missing; genuine zero proportions remain zero. Complete-pair prefix rules and exposure-review status do not change.', '',
           f'**Reported p-value adjustment: {comparison["p_value_adjustment"]}.** '
           f'The report contains {comparison["event_comparison_count"]} specified New/Old comparisons and '
           f'{comparison["supporting_event_contrast_count"]} supporting paired event-contrast comparisons. '
           'Unadjusted p-values apply per comparison and do not claim familywise error control across the report. '
           'Nominal bootstrap intervals are not simultaneous intervals.', '']
    if revision_note:
        lines += [revision_note,'']
    lines += _table(['Group','Outcome','Infants','Mean','Nominal CI','Unit'],
                    [[r['group'],r['outcome'],r['n_available'],display(r['mean']),
                      f'{display(r["ci_low"])} to {display(r["ci_high"])}',r['unit']] for r in comparison['descriptive']])
    for title,key in [('Specified New/Old comparisons','event_comparisons'),
                      ('Supporting New-minus-Old comparisons','supporting_event_contrasts')]:
        lines += ['', title+':','']
        lines += _table(['Contrast','Outcome','Group A','Group B','A minus B (pp)','Nominal effect CI','Reported p'],
                        [[r['contrast_name'],r['outcome'],r['group_a'],r['group_b'],display(r['effect_pp']),
                          f'{display(r["effect_ci_low_pp"])} to {display(r["effect_ci_high_pp"])}',
                          display(r['p_reported'],6)] for r in comparison[key]])
    lines += ['', 'A significant result in one event and a nonsignificant one in the other do not establish an event interaction. '
              'Inspect the supporting comparisons of New-minus-Old directly. A nonsignificant result does not establish equivalence.',
              f'Full tables, declared settings, methods and figure: `{comparison_directory}/`. Start with `comparison_report.md`.', '']
    return lines


def write_audit(trials, people, proportions, config, record, checks, output, *, comparison_summary=None):
    rules = config['rules']
    present = trials.source.notna()
    terminations = termination_table(trials, rules)
    early = terminations[terminations.status.eq('possible_early_termination_review')]
    delayed = terminations[terminations.status.eq('delayed_termination')]
    delay_comparison = delay_looking_comparison(trials, terminations)
    above_half = delay_comparison[delay_comparison.delay_exceeds_half_observed_looking_time.eq(True)]
    manifest_path = output / 'input_manifest.json'
    source_manifest = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.is_file() else None
    exposure_trials, exposure_people, exposure_probe = extract_extra_exposure_probe(
        trials, people, rules, output, data_root=config['paths']['data_root'], manifest=source_manifest)
    exclusions = trials[~trials.first_pair_retained | ~trials.total_pair_retained].copy()
    sample_status = people[['participant_id', 'age_months', 'group', 'first_pairs_retained', 'total_pairs_retained']].copy()
    proportion_reductions = []
    total_pair_counts = people.set_index('participant_id').total_pairs_retained
    for name, table in proportions.items():
        mapping = table.set_index('participant_id').proportion_valid_pair_count
        sample_status[name+'_pairs_retained'] = sample_status.participant_id.map(mapping)
        for person in table.itertuples():
            time_pairs = int(total_pair_counts.loc[person.participant_id])
            ratio_pairs = int(person.proportion_valid_pair_count)
            if ratio_pairs < time_pairs:
                proportion_reductions.append(dict(denominator=name, participant_id=person.participant_id,
                                                  total_time_pairs=time_pairs, proportion_pairs=ratio_pairs))
    summary = {
        'run_id': record['run_id'], 'parameters': rules, 'selection': config['selection'],
        'analyses': record['executed_analyses'], 'paths': config['paths'],
        'participants': {
            'recorded': len(people),
            'with_missing_test_trials': int(trials.loc[~present, 'participant_id'].nunique()),
            'excluded_first': int(people.first_pairs_retained.eq(0).sum()),
            'excluded_total': int(people.total_pairs_retained.eq(0).sum()),
            'first_retained': int(people.first_pairs_retained.gt(0).sum()),
            'total_retained': int(people.total_pairs_retained.gt(0).sum()),
            'group_counts': {str(k): int(v) for k, v in people.groupby('group').size().items()}
        },
        'trials': {
            'expected_slots': len(trials), 'present': int(present.sum()), 'missing': int((~present).sum()),
            'validation_failed': int((present & ~trials.validation_pass).sum()),
            'first_retained': int(trials.first_pair_retained.sum()),
            'total_retained': int(trials.total_pair_retained.sum()),
            'first_present_but_excluded': int((present & ~trials.first_pair_retained).sum()),
            'total_present_but_excluded': int((present & ~trials.total_pair_retained).sum()),
            'total_valid_but_unpaired': int((present & trials.total_status.eq('valid') & ~trials.total_pair_retained).sum())
        },
        'pairs': {metric: {'retained': int(people[f'{metric}_pairs_retained'].sum()),
                           'not_retained': int(len(people)*2-people[f'{metric}_pairs_retained'].sum())}
                  for metric in ['first', 'total']},
        'proportions': {
            name: {'participants_retained': int(table.proportion_valid_pair_count.gt(0).sum()),
                   'participants_excluded': int(table.proportion_valid_pair_count.eq(0).sum()),
                   'pairs_retained': int(table.proportion_valid_pair_count.sum()),
                   'additional_pairs_unavailable_vs_total_time': int(people.total_pairs_retained.sum()-table.proportion_valid_pair_count.sum())}
            for name, table in proportions.items()
        },
        'termination': {
            'status_counts': {str(k): int(v) for k, v in terminations.status.value_counts().items()},
            'possible_early_trials': len(early), 'possible_early_participants': int(early.participant_id.nunique()),
            'delayed_trials': len(delayed), 'delayed_participants': int(delayed.participant_id.nunique()),
            'total_delay_s': float(delayed.delay_s.sum()),
            'median_delay_s': float(delayed.delay_s.median()) if len(delayed) else None,
            'note': 'Possible early = recording ends before the total-looking nonlooking rule is observed; review only. Delay = last recorded time minus observed rule-trigger time, including the wait for the rule. No new exclusions; no independent button-press timing.',
            'flagged_trials': _records(terminations[terminations.status.isin(['possible_early_termination_review', 'delayed_termination'])])
        },
        'delay_vs_looking': {
            'threshold_fraction': 0.5,
            'participants_with_complete_trial_looking_times': int(delay_comparison.comparison_complete.sum()),
            'participants_with_incomplete_trial_looking_times': int((~delay_comparison.comparison_complete).sum()),
            'participants_above_half_complete': int(above_half.comparison_complete.sum()),
            'participants_above_half_partial': int((~above_half.comparison_complete).sum()),
            'note': 'Elapsed-delay context only, not a fatigue or visual-exposure measure. Sum observed positive trial delays and individually valid trial total_s values before pair averaging. Missing/invalid looking times are not zero-filled. Partial ratios apply only to available trials. These markers do not control exposure review or exclusion.',
            'flagged_participants': _records(above_half)
        },
        'extra_exposure_probe': exposure_probe,
        'group_event_comparison': comparison_summary,
        'proportion_pair_reductions': proportion_reductions,
        'verification_passed': bool(checks.get('result_invariants_passed', False)),
        'excluded_or_missing_trials': _records(exclusions),
        'participant_status': _records(sample_status)
    }
    write_csv(terminations, output/'termination_trials.csv')
    write_csv(delay_comparison, output/'delay_looking_comparison.csv')
    write_csv(exclusions, output/'excluded_or_missing_trials.csv')
    write_csv(sample_status, output/'sample_status.csv')
    write_csv(pd.DataFrame(proportion_reductions, columns=['denominator', 'participant_id', 'total_time_pairs', 'proportion_pairs']), output/'proportion_pair_reductions.csv')
    write_json(output/'audit_summary.json', summary)

    t = summary['trials']
    p = summary['participants']
    git = record['git']
    lines = ['# Data extraction audit', '', f'Run ID: `{record["run_id"]}`; start time (UTC): {record["started_utc"]}.',
             f'Code commit: `{git["commit"] or "No commit yet"}`; uncommitted changes at run start: {git["dirty"]}.',
             '', 'The combined table retains every participant. Exclusion means an outcome did not contribute to its summary; missing values are not filled with zero.',
             f'Detailed tables and run records: `details/{record["run_id"]}/`.', '', '## 1. Run parameters', '']
    cap = 'no fixed upper cap' if rules['measurement_end_ms'] is None else f'{rules["measurement_end_ms"]} ms'
    parameters = [
        ['Executed modules', ', '.join(record['executed_analyses'])],
        ['Selected ages / participants', f'{config["selection"]["ages_months"]} / {config["selection"]["participants"] or "all"}'],
        ['Validation window / minimum valid proportion', f'{rules["validation_start_ms"]}–{rules["validation_end_ms"]} ms (inclusive) / {rules["validation_threshold"]:.0%}'],
        ['Measurement window', f'from {rules["measurement_start_ms"]} ms; {cap}'],
        ['State-segment threshold', f'{rules["minimum_segment_ms"]} ms'],
        ['Whole-screen continuous nonlooking stop threshold', f'{rules["terminate_nonlooking_ms"]} ms'],
        ['First-look initial grace', f'{rules["first_look_grace_ms"]} ms'],
        ['Maximum repaired missing gap', f'{rules["missing_gap_max_frames"]} frames'],
        ['Whole-screen ROI', json.dumps(rules['screen_roi'])],
        ['Pairing', f'{rules["test_pairs"]}; retain the chronological complete-pair prefix'],
        ['Condition labels', json.dumps(rules['condition_labels'])]]
    if 'spatial_roi' in record['executed_analyses']:
        parameters += [['Left track ROI', json.dumps(rules['track_rois']['left'])],
                       ['Right track ROI', json.dumps(rules['track_rois']['right'])]]
    if proportions:
        parameters.append(['Proportion denominators', ', '.join(rules['proportion_denominators'])+'; compute trial proportions before averaging the same event'])
    if comparison_summary is not None:
        parameters += [['Object-side proportion', 'ball ROI / (ball ROI + empty ROI)'],
                       ['Exploratory comparison settings', json.dumps(comparison_summary['settings'])]]
    lines += _table(['Parameter', 'Actual value'], parameters)
    if 'pair_looking_time' in record['executed_analyses']:
        lines += ['', 'Pair 1 and Pair 2 are exported separately using the existing first/total trial durations and pair-retention flags. Unretained pairs remain missing; Pair 2 cannot bypass an incomplete Pair 1.']
    lines += ['', f'Input: `{config["paths"]["data_root"]}`', f'Order reference: `{config["paths"]["order_file"]}`',
              f'Output: `{config["paths"]["output_root"]}`', '', '## 2. Samples, missingness and exclusions', '',
              f'**{p["recorded"]} participants** recorded. First-looking outcomes available for {p["first_retained"]}; '
              f'{p["excluded_first"]} have no complete valid first-looking pair. '
              f'Total-looking outcomes available for {p["total_retained"]}; {p["excluded_total"]} have no complete valid total-looking pair.', '',
              f'Expected Test trial slots: {t["expected_slots"]}; observed files: {t["present"]}; '
              f'**missing trials: {t["missing"]}**, affecting {p["with_missing_test_trials"]} participants.',
              f'Validation failed for {t["validation_failed"]} trials. Observed trials excluded from first / total summaries: '
              f'**{t["first_present_but_excluded"]} / {t["total_present_but_excluded"]}**, including invalid trials and valid but unpaired trials. '
              f'The total-looking count includes {t["total_valid_but_unpaired"]} valid but unpaired trials. Missing trials are counted separately.', '']
    group_rows = []
    for group, block in people.groupby('group', sort=True):
        group_rows.append([group, len(block), int(block.first_pairs_retained.gt(0).sum()), int(block.total_pairs_retained.gt(0).sum())])
    lines += _table(['Group', 'Recorded participants', 'First available', 'Total available'], group_rows)
    lines += ['', 'Pair counts by outcome:', '']
    pair_rows = [[metric, value['retained'], value['not_retained']] for metric, value in summary['pairs'].items()]
    lines += _table(['Outcome', 'Retained pairs', 'Pairs not retained (including missing)'], pair_rows)
    if proportions:
        lines += ['', 'Proportion availability:', '']
        lines += _table(['Denominator', 'Participants available', 'Participants unavailable', 'Retained pairs', 'Additional pairs unavailable relative to total time'],
                        [[name, v['participants_retained'], v['participants_excluded'], v['pairs_retained'], v['additional_pairs_unavailable_vs_total_time']]
                         for name, v in summary['proportions'].items()])
        if proportion_reductions:
            lines += ['', 'Participants with fewer proportion pairs than total-time pairs (time outcomes remain available):', '']
            lines += _table(['Denominator', 'Participant', 'Total-time pairs', 'Proportion pairs'],
                            [[v['denominator'], v['participant_id'], v['total_time_pairs'], v['proportion_pairs']]
                             for v in proportion_reductions])
    lines += ['', 'Participants with missing or excluded trials:', '']
    rows = []
    for ident, block in exclusions.groupby('participant_id', sort=False):
        exists = block.source.notna()
        rows.append([ident, _trial_names(block[~exists]), _trial_names(block[exists & ~block.first_pair_retained]),
                     _trial_names(block[exists & ~block.total_pair_retained])])
    lines += _table(['Participant', 'Missing trials', 'Observed but excluded from first', 'Observed but excluded from total'], rows) if rows else ['None.']
    lines += ['', 'See `excluded_or_missing_trials.csv` for trial-level reasons and `sample_status.csv` for participant-level counts in this run\'s details directory.',
              '', '## 3. Early / delayed termination', '',
              f'**Possible early termination, review required: {len(early)} trials in {early.participant_id.nunique()} participants.** '
              f'The recording ended before continuous nonlooking of {rules["terminate_nonlooking_ms"]} ms was observed. '
              'This does not confirm an early button press and does not automatically exclude the trial.', '',
              f'**Recording continued after the rule triggered: {len(delayed)} trials in {delayed.participant_id.nunique()} participants.** '
              'Delay = last recorded timestamp minus rule-trigger timestamp. The trigger already includes the wait for the nonlooking threshold; do not subtract that threshold again.']
    lines += [f'Total positive delay across all assessed trials: {delayed.delay_s.sum():.3f} s.']
    if len(delayed):
        lines += [f'Median positive trial delay: {delayed.delay_s.median():.3f} s.']
    lines += ['', 'Flagged trials by participant; an em dash indicates no flag of that type.', '']
    flags = terminations[terminations.status.isin(['possible_early_termination_review', 'delayed_termination'])]
    rows = []
    for ident, block in flags.groupby('participant_id', sort=False):
        e = block[block.status.eq('possible_early_termination_review')]
        d = block[block.status.eq('delayed_termination')]
        rows.append([ident, _trial_names(e), _trial_names(d), f'{d.delay_s.sum():.3f}'])
    lines += _table(['Participant', 'Possible early-ending trials', 'Trials with positive delay', 'Total delay (s)'], rows) if rows else ['None.']
    complete_flags = int(above_half.comparison_complete.sum())
    partial_flags = int((~above_half.comparison_complete).sum())
    lines += ['', '### Elapsed-delay ratio (descriptive context only)', '',
              'Elapsed delay does not mean the infant was watching. The ratios below are descriptive context only; they are not fatigue evidence and are not used to exclude data or generate the extra-exposure review flags.',
              'Total looking time is the sum of individually valid trial total-looking durations, before pair averaging; valid but unpaired trials are included. It is not first-looking time or the sum of participant event means.',
              'The comparison uses all four trial slots when available. Missing or invalid trial durations are not replaced with zero. Partial comparisons describe available trials only and require review.', '',
              f'**Participants with complete trial looking times and delay above 50%: {complete_flags}.** '
              f'**Additional participants flagged on partial data: {partial_flags}.** '
              'Exactly 50% is not flagged. These flags do not automatically exclude data.', '']
    comparison_rows = []
    for person in above_half.itertuples():
        comparison_rows.append([person.participant_id, f'{person.total_delay_s:.3f}',
                                f'{person.total_looking_time_s:.3f}',
                                f'{person.trials_with_total_looking_time}/{person.expected_trial_count}',
                                f'{person.delay_looking_ratio:.1%}',
                                'Descriptive only' if person.comparison_complete else 'Partial data only'])
    lines += _table(['Participant', 'Total delay (s)', 'Total looking time (s)', 'Trials with looking time',
                     'Delay / looking time', 'Context marker'], comparison_rows) if comparison_rows else ['None.']
    lines += ['', 'See `delay_looking_comparison.csv` for every participant, including those below the threshold and those with incomplete or unavailable looking times.']
    lines += ['', '### Extra exposure probe (descriptive; no exclusions)', '',
              '**All existing participants, trials and pair-retention decisions are preserved. This probe adds no automatic exclusion.**',
              'The probe estimates on-screen looking after the observed stop-rule trigger until the recording ends. It uses finite on-screen coordinates and a positive finite pupil marker. Missing tracking is unknown, not observed looking-away; short missing gaps are not repaired for this probe.',
              'Sample intervals use recorded timestamps, are capped at one median sample interval and receive no final-frame padding. The measure is a recorded-gaze proxy for extra visual exposure, not a fatigue measure. Recorded stimulus labels do not independently verify what was visible during the delayed segment.', '',
              f'Across the Test-phase post-stop windows: **observed screen-looking estimate {exposure_probe["observed_extra_screen_looking_s"]:.3f} s**, '
              f'tracked outside-screen time {exposure_probe["tracked_outside_screen_s"]:.3f} s, '
              f'unknown gaze/sampling time **{exposure_probe["unknown_delay_gaze_s"]:.3f} s**.',
              f'Observed extra looking followed by a later recorded Test trial: **{exposure_probe["extra_looking_before_later_recorded_test_s"]:.3f} s**. '
              f'Observed extra looking after the last recorded Test trial: **{exposure_probe["extra_looking_after_last_recorded_test_s"]:.3f} s**; this is never used to flag earlier outcomes.', '',
              '**Primary probe: Pair 1 -> Pair 2.** Pair 1 is Test1 + Test2; Pair 2 is Test3 + Test4. '
              'Sum observed post-stop screen looking in Pair 1 and divide by the sum of its two retained, valid formal total-looking times. '
              'If this ratio is strictly greater than 50% and Pair 2 is retained, suggest reviewing Pair 2 only. '
              'Exactly 50% is not flagged. Pair 2 looking times and Test3/Test4 delays do not determine the ratio.',
              'This reference is exploratory, not a validated fatigue cutoff. A prompt recommends checking the recording or running a separately labelled sensitivity analysis; it does not remove any data.', '']
    pair_probe = exposure_probe['pair1_to_pair2']
    lines += [f'**Pair 2 soft-review prompts: {pair_probe["pair2_review_suggested"]} participants.** '
              f'Both total-looking pairs are retained for {pair_probe["both_pairs_retained"]} participants; '
              f'{pair_probe["pair2_outcome_unavailable"]} have no retained Pair 2 outcome.',
              f'Both Pair 1 post-stop windows are assessed for {pair_probe["pair1_exposure_windows_assessed"]} participants. '
              'An assessed window can still contain unknown tracking time. No stop trigger means extra exposure is unassessed, not zero. '
              'A partial observed sum can trigger soft review if it already exceeds 50%; a low observed ratio does not rule out unobserved exposure.', '']
    exposure_rows = []
    for pair in pair_probe['flagged_pairs']:
        exposure_rows.append([pair['participant_id'],
                              f'{pair["pair1_observed_extra_screen_looking_s"]:.3f}',
                              f'{pair["pair1_formal_looking_s"]:.3f}',
                              f'{pair["pair1_extra_to_formal_looking_ratio"]:.1%}',
                              f'{pair["pair1_unknown_delay_gaze_s"]:.3f}',
                              f'{pair["pair1_assessed_poststop_trial_count"]}/2', 'Review Pair 2; retain data'])
    lines += _table(['Participant', 'Pair 1 extra looking (s)', 'Pair 1 formal looking (s)',
                     'Extra / formal', 'Pair 1 unknown delay gaze (s)', 'Assessed windows', 'Action'], exposure_rows) if exposure_rows else ['None; keep all existing data.']
    if pair_probe['flagged_pairs']:
        lines += ['', 'Descriptive outcomes for the review cases (not evidence of fatigue or a causal exposure effect):', '']
        lines += _table(['Participant', 'Pair 1 formal looking (s)', 'Pair 2 formal looking (s)',
                         'Pair 1 New - Old (s)', 'Pair 2 New - Old (s)'],
                        [[p['participant_id'], f'{p["pair1_formal_looking_s"]:.3f}',
                          f'{p["pair2_formal_looking_s"]:.3f}', f'{p["pair1_new_minus_old_s"]:.3f}',
                          f'{p["pair2_new_minus_old_s"]:.3f}'] for p in pair_probe['flagged_pairs']])
    if pair_probe['high_ratio_without_pair2']:
        lines += ['', 'High observed Pair 1 ratios without a retained Pair 2 outcome:', '']
        lines += _table(['Participant', 'Pair 1 extra looking (s)', 'Pair 1 formal looking (s)', 'Extra / formal', 'Action'],
                        [[p['participant_id'], f'{p["pair1_observed_extra_screen_looking_s"]:.3f}',
                          f'{p["pair1_formal_looking_s"]:.3f}', f'{p["pair1_extra_to_formal_looking_ratio"]:.1%}',
                          'No usable Pair 2 comparison; retain existing Pair 1 data']
                         for p in pair_probe['high_ratio_without_pair2']])
    end_only = exposure_people[exposure_people.descriptive_ratio_above_half
                               & exposure_people.extra_looking_before_later_recorded_test_s.eq(0)]
    if len(end_only):
        lines += ['', 'High session-level ratios with observed extra looking only after the final recorded Test:', '']
        lines += _table(['Participant', 'Observed extra looking (s)', 'Before a later recorded Test (s)', 'After last recorded Test (s)', 'Action'],
                        [[p.participant_id, f'{p.observed_extra_screen_looking_s:.3f}',
                          f'{p.extra_looking_before_later_recorded_test_s:.3f}',
                          f'{p.extra_looking_after_last_recorded_test_s:.3f}', 'Descriptive only; keep data']
                         for p in end_only.itertuples()])
    lines += ['', f'Checksum-verified post-stop source files: {exposure_probe["source_files_verified"]}; '
              f'unassessed source/window errors: {exposure_probe["source_or_window_errors"]}.',
              'The probe covers Test-phase recordings only; it does not measure inter-trial gaps or familiarization exposure. Partial coverage is explicit and is not an exclusion rule.',
              'See `pair1_pair2_exposure.csv` for every participant, including Pair 1 exposure coverage, both pairs\' total-looking sums, separate New/Old values, New-minus-Old contrasts and Pair 2 minus Pair 1 changes. These comparisons are descriptive; no inferential test or exclusion is added.',
              'The earlier-trial cumulative fields and legacy context flags in `extra_exposure_trials.csv` remain secondary diagnostics; they do not determine the primary Pair 2 prompt. `extra_exposure_participants.csv` retains session totals; `extra_exposure_probe.json` defines the primary `pair1_to_pair2` prompt and source checks.']
    unassessed = terminations[terminations.status.str.startswith('not_assessed')]
    lines += ['', 'Missing trials, failed validation, absent measurement frames and configured measurement caps are reported as unassessed rather than as having no early/delayed ending.',
              f'Unassessed status counts: `{json.dumps(unassessed.status.value_counts().to_dict(), ensure_ascii=False)}`.',
              'See `termination_trials.csv` for every trial\'s status, rule-trigger time, recording end, delay and inclusion flags.',
              'This audit adds no early/delay exclusion rule and does not alter extracted looking times. File hashes, environment and numerical checks are in `run_record.json` and `verification.json`.', '']
    if comparison_summary is not None:
        lines += comparison_audit_lines(comparison_summary,f'details/{record["run_id"]}/group_event_comparison')
    (output/'audit.md').write_text('\n'.join(lines), encoding='utf-8')
    return summary
