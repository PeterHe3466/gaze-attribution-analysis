# Object-side ROI proportions and exploratory comparisons

Version 0.2 restores the retained spatial/proportion modules. Version 0.2.1 makes the specified group contrasts and unadjusted reporting explicit. Run only `main.py`. Its automatic prerequisites are `group_event_comparison -> proportions -> spatial_roi -> looking_time`; separate pair looking times remain independently selectable.

## Measurement and the object side

Use the established measurement window starting at 13000 ms, validation and stopping rules, and accepted whole-screen looking segments. Do not include post-stop extra exposure in the formal ROI outcome. Track dwell is the overlap of recorded sample intervals with those accepted segments; the last sample has no added duration. There is no separate 400-ms minimum track visit or track-departure stop.

The inclusive Y bounds are .65 to .97. The left track has .077 <= X < .5; the right track has .5 <= X <= .923. X=.5 belongs only to the right track. Unknown coordinates cannot be assigned to either track. Left/right track time, other-screen time and unassigned accepted time must sum to the accepted whole-screen total. These are track ROIs rather than complete half-screen regions.

The stimulus Left/Right token identifies the old location; the opposite side is new. For a New reveal, the object is at the new location. For an Old reveal, the object is at the old location. Event and old side jointly determine which physical ROI is the numerator.

## Proportions and aggregation

`ball_prop = ball_ROI_seconds / (ball_ROI_seconds + empty_ROI_seconds)`

`ball_percentage = 100 * ball_prop`

Calculate each trial's ratio first. Average retained New trials within an infant to obtain that infant's New proportion, and do the same for Old. The group mean is the mean of infant proportions, with equal infant weights. Neither a pooled ratio of sums nor a frame count across infants implements this outcome.

Start with the total-looking retained-pair set. For proportions, both New and Old trials must have a positive ROI denominator and a complete chronological pair prefix. Pair 1 is Test1-2 and Pair 2 is Test3-4. If Pair 1 has an unavailable ratio, Pair 2 cannot bypass it. A zero numerator with a positive denominator is a real zero. A zero denominator is missing. Raw zeros are not imputed or given a pseudocount; their log10 values remain missing. Statistical comparisons use the untransformed proportions. Time-based fields retain their original pair set even if ratio availability is lower.

The default `proportion_denominators` selection is only `roi_total`. The legacy `screen_total` option is still recognized if deliberately selected, but the object-side group/event comparison always uses `roi_total`.

## Exploratory comparisons

The independent unit is the infant. The design is represented by the actual cohort labels, such as 8mo_CON, 12mo_CON and 12mo_INT, rather than a fully crossed age-by-condition model. Each infant contributes one averaged New proportion and one averaged Old proportion. The New-minus-Old difference is formed within the infant before comparing that contrast across groups.

The configured contrasts are `CON_age` (12mo_CON minus 8mo_CON) and `12mo_condition` (12mo_CON minus 12mo_INT). New and Old are reported separately: four specified event comparisons. Two New_minus_Old difference comparisons are in a separate supporting section. A three-group omnibus test and the mixed-age/mixed-condition 8mo_CON versus 12mo_INT comparison are not automatically tested. The contrast list is editable in `comparison.contrasts`.

The two-sided independent-label permutation test preserves group sizes; exact enumeration is used when feasible and Monte Carlo otherwise. Randomized p-values use the plus-one correction. Effects are group_a minus group_b, in percentage points. Canonical cohort ordering and the existing RNG keys preserve raw p-values when the report direction is reversed. No additional within-group significance tests or Pair 1/Pair 2 tests are silently added.

`comparison.p_value_adjustment` is `none` by default, following the user's clarification: `p_reported` equals `p_raw`. The alpha reference applies to each comparison and does not control the probability of any false positive across all reported comparisons. Sharing the CON condition clarifies the age contrast; it does not itself determine the multiplicity policy. Optional `holm` adjusts the four New/Old comparisons together and, separately, the two supporting event contrasts. It no longer pools all twelve tests from the initial exploration. Unavailable tests remain missing, occupying p=1 slots only if adjustment is explicitly selected.

Participant bootstrap percentile intervals describe each group mean and independent-group mean difference. Their coverage is nominal 1-alpha and is not multiplicity adjusted. Bootstrap intervals do not invert the permutation tests. Resampling counts, alpha and a nonnegative seed are in `comparison`. SHA-256 keyed RNG streams and sorted participant IDs keep test streams stable when other analyses are added. Missing outcomes never become zero.

The reporting scope and unadjusted preference were clarified after the first ROI report. The change is documented; it is not evidence that these contrasts were preregistered. The original study protocol determines whether a hypothesis was specified before examining the data. A significant comparison in New and a nonsignificant one in Old do not establish an event interaction: inspect the direct New-minus-Old comparisons.

This implementation provides exploratory distributional comparisons; consult the original protocol for prior specification. Independent-label permutations assume independent infants and exchangeable group labels under the distributional null. The CON contrast holds condition fixed and the 12-month contrast holds age fixed. Missing age-by-condition cells prevent a full factorial interaction analysis; these comparisons are not causal estimates. A nonsignificant result does not establish equivalence. Extra-exposure review flags do not automatically exclude infants or Pair 2 outcomes.

## Files and review entry points

The primary `analysis_ready.csv` retains the 40 original whole-screen/separate-pair columns and appends selected `spatial_*` and `prop_roi_total_*` columns (115 columns with the default selection). `column_dictionary.json` records their source modules.

Inside `details/<run ID>/group_event_comparison/`:

- `participant_events.csv`: two rows per recorded infant, including unavailable values, true zeros, New/Old percentage and pair-specific raw proportions.
- `participant_contrasts.csv`: one row per infant and the paired New-minus-Old value.
- `group_event_summary.csv`: group means, sample availability and nominal bootstrap intervals; New/Old rows are percent, New_minus_Old rows are percentage points.
- `specified_event_comparisons.csv`: the four configured New/Old comparisons, effect sizes, nominal effect intervals, raw/reported p-values and adjustment policy.
- `supporting_event_contrasts.csv`: the two paired New-minus-Old group comparisons.
- `pairwise_comparisons.csv`: all six specified tests, including their scopes, RNG keys, group sizes and exact/resampling status.
- `methods.json`, `summary.json`, `comparison_report.md`: exact settings, assumptions, checks and readable results.
- `object_roi_group_event.png`, `.svg`, `.pdf`: individual infant observations and group intervals, suitable for inspection or export.

All nested outputs are included in normal `run_record.json` hashes. A statistics-only reporting revision can instead reuse an immutable run's saved infant proportions, write new files under the sibling `Codex_2/04_Reports_and_revisions/comparison_updates/<revision ID>/`, and update only the comparison section of the root audit. Its record identifies the source CSV hash, comparison settings, generator commit and original extraction run. It does not retime trials, select a new dataset or rewrite the original run snapshot or combined CSV. The initial twelve-test Holm report and the older version-234cde5 program report remain historical evidence.

Method references: [SciPy permutation_test](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.permutation_test.html), [planned comparisons and multiplicity](https://www.graphpad.com/support/faqid/1092/).
