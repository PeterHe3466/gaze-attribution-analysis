"""Exploratory infant-level object-ROI comparisons; never changes extraction."""
import hashlib
from itertools import combinations
import json
from math import comb

import numpy as np
import pandas as pd
import scipy
from scipy.stats import permutation_test

from .common import require, write_csv, write_json

OUTCOMES = ['New', 'Old', 'New_minus_Old']
TEST_COLUMNS = ['test_id', 'kind', 'outcome', 'group_a', 'group_b', 'n_by_group',
                'statistic', 'effect_pp', 'p_raw', 'permutations_used', 'exact', 'status']


def keyed_rng(seed, key):
    """Independent deterministic streams, unaffected by adding another test."""
    digest = hashlib.sha256(key.encode('utf-8')).digest()
    return np.random.default_rng(np.random.SeedSequence([seed, *np.frombuffer(digest[:16], dtype='<u4').tolist()]))


def holm_adjust(pvalues):
    """Keep every planned test in the family; unavailable tests occupy p=1 slots."""
    values = np.asarray(pvalues, dtype=float)
    finite = np.isfinite(values)
    require(((values[finite] >= 0) & (values[finite] <= 1)).all(), 'Invalid p-value')
    filled = np.where(finite, values, 1.)
    order = np.argsort(filled, kind='stable')
    adjusted = np.empty(len(values), dtype=float)
    adjusted[order] = np.minimum(1., np.maximum.accumulate(filled[order] * np.arange(len(values), 0, -1)))
    adjusted[~finite] = np.nan
    return adjusted


def participant_tables(proportions):
    """Use each infant's mean of retained trial proportions, preserving zeros."""
    require(proportions.participant_id.is_unique, 'Duplicate infants in ROI comparison')
    subjects, events = [], []
    for person in proportions.sort_values('participant_id').to_dict('records'):
        row = {name: person[name] for name in ['participant_id', 'age_months', 'condition', 'group']}
        count = int(person['proportion_valid_pair_count'])
        require(count in [0, 1, 2], 'Invalid ROI proportion pair count')
        row['proportion_pairs_retained'] = count
        for event, label in [('New', 'newgoal'), ('Old', 'oldgoal')]:
            value = float(person[f'totalpairs_{label}_ball_prop'])
            empty = float(person[f'totalpairs_{label}_empty_prop'])
            require((np.isfinite(value) and 0 <= value <= 1 and np.isclose(value+empty, 1., atol=1e-9, rtol=0))
                    if count else np.isnan(value), 'Invalid participant object-ROI proportion')
            row[event] = value
            events.append({**{k: row[k] for k in ['participant_id','age_months','condition','group','proportion_pairs_retained']},
                           'event': event, 'ball_proportion': value, 'ball_percentage': 100*value,
                           'pair1_ball_proportion': person[f'pair1_{label}_ball_prop'],
                           'pair2_ball_proportion': person[f'pair2_{label}_ball_prop'],
                           'status': 'available' if count else 'no_complete_proportion_pair'})
        row['New_minus_Old'] = row['New'] - row['Old']
        subjects.append(row)
    return pd.DataFrame(subjects), pd.DataFrame(events)


def between_group_ss(*samples, axis=-1):
    """Mean-separation statistic, monotone in ANOVA F for fixed pooled data."""
    sizes = [sample.shape[axis] for sample in samples]
    means = [np.mean(sample, axis=axis) for sample in samples]
    overall = sum(n*mean for n, mean in zip(sizes, means)) / sum(sizes)
    return sum(n*(mean-overall)**2 for n, mean in zip(sizes, means))


def mean_difference(a, b, axis=-1):
    return np.mean(a, axis=axis) - np.mean(b, axis=axis)


def permutation_comparison(samples, settings, key, *, omnibus=False):
    if len(samples) < 2 or any(len(sample) < 2 for sample in samples):
        return dict(statistic=np.nan, p_raw=np.nan, permutations_used=0, exact=False,
                    status='not_assessed_fewer_than_two_infants_in_a_group')
    partitions, remaining = 1, sum(map(len, samples))
    for sample in samples:
        partitions *= comb(remaining, len(sample))
        remaining -= len(sample)
    result = permutation_test(samples, between_group_ss if omnibus else mean_difference,
                              permutation_type='independent', vectorized=True,
                              n_resamples=settings['permutation_resamples'], batch=512,
                              alternative='greater' if omnibus else 'two-sided',
                              rng=keyed_rng(settings['random_seed'], key))
    return dict(statistic=float(result.statistic), p_raw=float(result.pvalue),
                permutations_used=int(len(result.null_distribution)),
                exact=partitions <= settings['permutation_resamples'], status='assessed')


def bootstrap_mean(values, settings, key):
    if len(values) < 2:
        return np.nan, np.nan
    rng = keyed_rng(settings['random_seed'], key)
    indices = rng.integers(0, len(values), size=(settings['bootstrap_resamples'], len(values)))
    distribution = values[indices].mean(axis=1)
    return tuple(np.quantile(distribution, [settings['alpha']/2, 1-settings['alpha']/2]))


def calculate_comparisons(subjects, settings):
    groups = subjects[['group','age_months','condition']].drop_duplicates().sort_values(['age_months','condition'])
    require(groups.group.is_unique, 'Group label maps to multiple cohorts')
    labels = groups.group.tolist()
    summaries, tests = [], []
    for outcome in OUTCOMES:
        samples = []
        for group in labels:
            block = subjects[subjects.group.eq(group)]
            values = block[outcome].dropna().to_numpy(float)
            samples.append(values)
            low, high = bootstrap_mean(values, settings, f'bootstrap:{outcome}:{group}')
            summaries.append(dict(group=group, outcome=outcome, unit='percentage_points' if outcome == 'New_minus_Old' else 'percent',
                                  n_recorded=len(block), n_available=len(values), n_unavailable=len(block)-len(values),
                                  mean=100*float(values.mean()) if len(values) else np.nan,
                                  sd=100*float(values.std(ddof=1)) if len(values)>1 else np.nan,
                                  median=100*float(np.median(values)) if len(values) else np.nan,
                                  ci_low=100*float(low), ci_high=100*float(high)))
        key = f'omnibus:{outcome}'
        result = permutation_comparison(samples, settings, key, omnibus=True)
        tests.append(dict(test_id=key, kind='omnibus', outcome=outcome, group_a='all_groups', group_b='',
                          n_by_group=json.dumps(dict(zip(labels, map(len, samples)))), effect_pp=np.nan, **result))
        for a, b in combinations(range(len(labels)), 2):
            key = f'pairwise:{outcome}:{labels[a]}:{labels[b]}'
            result = permutation_comparison([samples[a], samples[b]], settings, key)
            effect = (samples[a].mean()-samples[b].mean())*100 if len(samples[a]) and len(samples[b]) else np.nan
            tests.append(dict(test_id=key, kind='pairwise', outcome=outcome, group_a=labels[a], group_b=labels[b],
                              n_by_group=json.dumps({labels[a]:len(samples[a]), labels[b]:len(samples[b])}),
                              effect_pp=float(effect), **result))
    results = pd.DataFrame(tests, columns=TEST_COLUMNS)
    results['p_holm'] = holm_adjust(results.p_raw)
    results['reject_holm'] = results.p_holm.le(settings['alpha']) & results.status.eq('assessed')
    results['holm_family_size'] = len(results)
    return pd.DataFrame(summaries), results, labels


def plot_results(subjects, summaries, labels, settings, output):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams['svg.hashsalt'] = str(settings['random_seed'])
    figure, axes = plt.subplots(2, 1, figsize=(8.6, 8.2), layout='constrained')
    figure.get_layout_engine().set(rect=(0,.055,1,.945))
    colors = plt.get_cmap('tab10').colors
    offsets = np.linspace(-.2, .2, len(labels)) if len(labels)>1 else [0.]
    for index, (group, offset) in enumerate(zip(labels, offsets)):
        block = subjects[subjects.group.eq(group) & subjects.New.notna() & subjects.Old.notna()]
        color = colors[index % len(colors)]
        jitter = keyed_rng(settings['random_seed'], 'plot:'+group).uniform(-.025,.025,len(block))
        for number, row in enumerate(block.itertuples()):
            axes[0].plot(np.array([0,1])+offset+jitter[number], [100*row.New,100*row.Old], color=color, alpha=.10, linewidth=.6)
        for position, event in enumerate(['New','Old']):
            axes[0].scatter(np.full(len(block),position+offset)+jitter, block[event]*100, color=color, alpha=.25, s=17)
        selected = summaries[summaries.group.eq(group)].set_index('outcome')
        means = selected.loc[['New','Old'], 'mean'].to_numpy(float)
        low = selected.loc[['New','Old'], 'ci_low'].to_numpy(float)
        high = selected.loc[['New','Old'], 'ci_high'].to_numpy(float)
        axes[0].errorbar(np.array([0,1])+offset, means, yerr=np.maximum(0,np.array([means-low,high-means])),
                         color=color, marker='o', linewidth=2, capsize=4, label=f'{group} (n={len(block)})')
        delta = block.New_minus_Old*100
        axes[1].scatter(np.full(len(block),index)+jitter*4, delta, color=color, alpha=.35, s=22)
        item = selected.loc['New_minus_Old']
        axes[1].errorbar(index, item['mean'], yerr=np.maximum(0,np.array([[item['mean']-item.ci_low],[item.ci_high-item['mean']]])), color=color, marker='D', markersize=7, capsize=5)
    axes[0].set(xticks=[0,1], xticklabels=['New','Old'], ylim=(-3,103), ylabel='Object-side looking (%)', xlabel='Reveal event', title='Object-side ROI preference by group and event')
    axes[0].legend(frameon=False, loc='best')
    axes[1].axhline(0,color='.55',linestyle='--',linewidth=1)
    axes[1].set(xticks=range(len(labels)), xticklabels=labels, ylabel='New - Old (percentage points)', title='Within-infant event contrasts')
    for axis in axes:
        axis.spines[['top','right']].set_visible(False)
        axis.grid(axis='y',alpha=.15)
    figure.suptitle('Ball ROI / (ball ROI + empty ROI)', fontsize=14)
    figure.text(.5,.012,f'Points: infants. Error bars: {100*(1-settings["alpha"]):g}% percentile bootstrap CIs (unadjusted).',ha='center',fontsize=9)
    figure.savefig(output/'object_roi_group_event.png',dpi=180)
    figure.savefig(output/'object_roi_group_event.svg',metadata={'Date':None})
    figure.savefig(output/'object_roi_group_event.pdf',metadata={'CreationDate':None,'ModDate':None})
    plt.close(figure)


def records(table):
    return json.loads(table.to_json(orient='records', double_precision=15))


def extract_group_event_comparison(proportions, settings, output):
    output.mkdir(parents=True, exist_ok=True)
    subjects, events = participant_tables(proportions)
    summaries, tests, labels = calculate_comparisons(subjects, settings)
    write_csv(subjects, output/'participant_contrasts.csv')
    write_csv(events, output/'participant_events.csv')
    write_csv(summaries, output/'group_event_summary.csv')
    write_csv(tests[tests.kind.eq('omnibus')], output/'omnibus_tests.csv')
    write_csv(tests[tests.kind.eq('pairwise')], output/'pairwise_comparisons.csv')
    plot_results(subjects, summaries, labels, settings, output)
    methods = dict(status='exploratory', denominator='ball_ROI / (ball_ROI + empty_ROI)',
                   aggregation='Trial ratios before same-event participant means; complete proportion-pair prefix; zero denominator missing; no pseudocount.',
                   statistical_unit='One independent infant per group; New and Old paired within infant; no frame/trial pooling.',
                   outcomes=OUTCOMES, settings=settings,
                   omnibus='Independent-label permutation of between-group sum of squares, upper tail.',
                   pairwise='Independent-label permutation of signed difference in means; SciPy two-sided convention (twice the smaller tail). Effects are group_a minus group_b in percentage points.',
                   interaction='Between-group comparisons of each infant\'s New minus Old contrast; preserves event pairing.',
                   multiplicity=f'One Holm family containing all {len(tests)} planned omnibus and pairwise tests across all three outcomes; unavailable tests occupy p=1 slots but remain missing in exports.',
                   uncertainty='Participant percentile-bootstrap confidence intervals for group means; nominal 1-alpha coverage, not multiplicity adjusted.',
                   limitations='Exploratory, not a preregistered confirmatory model. Independent-label tests require independent infants and exchangeable group labels under the distributional null. Cohort comparisons do not separate age and condition in a design missing age-by-condition cells and are not causal estimates. No exposure flag automatically excludes data.',
                   missingness='All infants remain in participant exports. Unavailable proportions are excluded only from the corresponding descriptive statistic/test, never replaced with zero.',
                   random_streams='SHA-256 keyed NumPy SeedSequence streams; data sorted by participant_id.',
                   scipy_version=scipy.__version__,
                   sources=['https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.permutation_test.html',
                            'https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html'])
    write_json(output/'methods.json',methods)
    summary = dict(settings=settings, denominator='ball / (ball + empty)', groups=labels,
                   participants=len(subjects), participants_available=int(subjects.New.notna().sum()),
                   test_family_size=len(tests), significant_holm_tests=int(tests.reject_holm.sum()),
                   descriptive=records(summaries), omnibus=records(tests[tests.kind.eq('omnibus')]),
                   pairwise=records(tests[tests.kind.eq('pairwise')]),
                   verification=dict(passed=True, unique_infants=subjects.participant_id.is_unique,
                                     two_event_rows_per_infant=len(events)==2*len(subjects),
                                     ratios_in_range=bool(events.ball_proportion.dropna().between(0,1).all()),
                                     unavailable_not_zero_filled=True))
    require(all(summary['verification'].values()), 'Group/event verification failed')
    write_json(output/'summary.json',summary)
    lines = ['# Exploratory object-side ROI comparison', '',
             '**Proportion = looking to the object-containing ROI / (object ROI + empty ROI).**',
             'Each trial is divided first; retained same-event trial proportions are then averaged within each infant. Group means weight infants equally. New and Old are reveal events, not fixed left/right locations.', '',
             f'Available infants: {summary["participants_available"]} of {len(subjects)}. All infants remain in the participant exports.', '',
             '## Group means and event contrasts', '',
             '| Group | Outcome | n | Mean | Nominal CI | Unit |', '| --- | --- | --- | --- | --- | --- |']
    for row in summaries.itertuples():
        lines.append(f'| {row.group} | {row.outcome} | {row.n_available} | {row.mean:.2f} | {row.ci_low:.2f} to {row.ci_high:.2f} | {row.unit} |')
    lines += ['', '## Exploratory tests', '',
              f'All {len(tests)} omnibus/pairwise tests form one Holm family. The New_minus_Old outcome tests whether the within-infant event contrast differs across groups. No trial is an independent replicate of the same infant.', '',
              '| Test | Effect (pp; A minus B) | Raw p | Holm p |', '| --- | --- | --- | --- |']
    for row in tests.itertuples():
        effect = f'{row.effect_pp:.2f}' if np.isfinite(row.effect_pp) else 'not applicable'
        lines.append(f'| {row.test_id} | {effect} | {row.p_raw:.6f} | {row.p_holm:.6f} |')
    lines += ['', '![Object-side ROI comparison](object_roi_group_event.png)', '',
              '## Interpretation and reproducibility', '', methods['limitations'], '', methods['uncertainty'], '',
              'Permutation settings and keyed random streams are recorded in methods.json. Tables preserve raw and adjusted p-values and exact/Monte Carlo status. A nonsignificant result is not evidence that the groups are equivalent.', '',
              '[SciPy permutation-test definition](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.permutation_test.html); '
              '[Holm correction reference](https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html).', '']
    (output/'comparison_report.md').write_text('\n'.join(lines),encoding='utf-8')
    return summary
