# Gaze attribution: reproducible feature extraction

This project converts **post-processed, per-trial gaze CSVs** into analysis-ready participant tables. Its single entry point is `main.py`.

The current entry point extracts Test-phase first/total whole-screen looking time, separate Pair 1/Pair 2 outcomes, left/right track ROI dwell, and object-side ROI proportions. The exploratory comparison module summarizes infants by group and New/Old event, compares groups with permutation tests, and plots individual observations and bootstrap intervals. Pupillo export, developer-provided pupil filtering and pupil-change analysis remain outside this entry point. Familiarization files verify stimulus order, not familiarization outcomes.

For a short introduction, see [START_HERE.md](START_HERE.md).

## Run

The project uses Python 3.12. A resolved dependency graph is in `uv.lock`.

From this directory, in PowerShell or another terminal:

```powershell
uv sync --frozen --cache-dir .uv-cache
uv run --frozen --cache-dir .uv-cache python main.py
```

No virtual-environment activation or Git Bash is required. After `uv sync` creates the environment, its Python can also be used directly:

```powershell
.\.venv\Scripts\python.exe main.py
```

Edit `INPUT_DIR`, `ORDER_FILE` and `OUTPUT_DIR` at the top of `main.py`. The current local paths point to `Research (shared)/Analyses&Results/Gaze attribution`: `data_pre` supplies the inputs and `Analysis output` receives the results. The source repository is the sibling `Analysis` directory. Set these three paths for your own computer; paths are not stored in the JSON configuration.

The root-level `config.json` contains the analysis settings and English explanations adjacent to each parameter. Fields beginning with `_description` are documentation and are ignored during calculation. To use an alternative settings file:

```powershell
uv run --frozen --cache-dir .uv-cache python main.py --config my_analysis.json
```

To validate a configuration without processing data:

```powershell
uv run --frozen --cache-dir .uv-cache python main.py --check-config
```

## Inputs

```text
data_pre/
  Gaze-Order.xlsx
  8mo_data_pre/
    P001_preprocessed/
      001_Fami1.csv ... 001_Fami4.csv
      001_Gaze_Test1.csv ... 001_Gaze_Test4.csv
  12mo_data_pre/
    P001_preprocessed/ ...
```

Each participant is identified by age **and** participant number (for example, `8mo_P001`). Missing Test trials are represented explicitly; they are never filled with zero. The order reference can be `.xlsx` or `.csv` with the same column names.

Required Test CSV columns: `frame_no`, `frame_time` (milliseconds), `filtered_gaze_pos_x`, `filtered_gaze_pos_y` (normalized screen coordinates), `Screen-Space_pupil`, `stimulus_file`, `trial_label`, and `subject_code`. Timestamps and frame numbers must be finite, unique and increasing. The pipeline checks stimulus order, participant identity, trial labels and duplicate trial files before accepting results.

## Structure

| File/module | Responsibility |
|---|---|
| `main.py` | Input/output paths, module execution, combined table and run recording |
| `config.json` | Participant selection, windows, thresholds and ROI definitions, with explanations |
| `gaze_pipeline/inputs.py` | Discover sessions and verify stimulus order and input structure |
| `gaze_pipeline/quality.py` | Whole-screen frame validity and short missing-gap flag repair |
| `gaze_pipeline/timing.py` | Historical first/total looking-time state machines |
| `gaze_pipeline/looking_time.py` | Trial extraction and chronological complete-pair aggregation |
| `gaze_pipeline/pair_looking_time.py` | Export Pair 1 and Pair 2 separately from existing trial durations and retention flags |
| `gaze_pipeline/spatial_roi.py` | Left/right track dwell within accepted whole-screen looking segments |
| `gaze_pipeline/proportions.py` | Per-trial object/empty ROI proportions and metric-specific pair aggregation |
| `gaze_pipeline/group_event_comparison.py` | Infant-level group/event summaries, exploratory permutation tests and figures |
| `gaze_pipeline/provenance.py` | Code/data hashes, Git state and environment records |
| `gaze_pipeline/verification.py` | Result invariants and optional historical comparison |
| `gaze_pipeline/audit.py` | Concise parameters/sample/exclusion/termination audit |
| `gaze_pipeline/extra_exposure.py` | Descriptive post-stop screen-gaze estimates and Pair 1 to Pair 2 soft-review prompts |
| `docs/PARAMETERS.md` | Optional supplement on fixed methodological conventions |

The active dependencies are `group_event_comparison -> proportions -> spatial_roi -> looking_time`, and `pair_looking_time -> looking_time`. The default configuration selects all five modules. Selecting a later module runs its prerequisites automatically; selecting only `looking_time` retains a smaller extraction without ROI or statistical outputs. The original timing and whole-screen validity rules remain unchanged.

To add an analysis, add a module, register/call it and merge its uniquely named outputs in `main.py`, and select it in a configuration. Avoid editing existing extraction modules unless intentionally changing their behavior.

## Separate pair outcomes

Pair 1 contains Test1-2; Pair 2 contains Test3-4. The new module reuses `looking_time_trials.csv`; it does not recalculate or change trial timing, validation or exclusion rules. New and Old identify the reveal **event**, not a left/right ROI.

- `pair1_new_first_s`, `pair1_old_first_s`, `pair1_new_total_s`, `pair1_old_total_s`: Pair 1 outcomes in seconds.
- The corresponding `pair2_*` columns: Pair 2 outcomes in seconds.
- `pair1_log10_first_new`, `pair2_log10_total_old`, etc.: log10 of the corresponding positive duration.
- `pair1_first_retained`, `pair1_total_retained`, and the Pair 2 equivalents: metric-specific eligibility, 1 or 0.

Both New and Old trials must qualify for a metric. An unretained pair has missing outcomes, not zeros. An incomplete Pair 1 cannot be bypassed to retain Pair 2. First and total looking retain their own pair sets. The existing across-pair means stay in the combined CSV and are checked against the means of the separate pair values.

## Outputs and audit records

Normal analysis results use `Analysis output`. Supplemental reports and reporting-only revision records use the sibling `Codex_2` archive:

```text
Analysis output/
  analysis_ready.csv
  audit.md
  details/
    <UTC timestamp>_<unique ID>/
      analysis_ready.csv
      audit.md
      ...component tables, manifests, logs and run records...

Codex_2/
  04_Reports_and_revisions/
    documentation/
    audit_updates/
      <revision ID>/
    comparison_updates/
      <revision ID>/
```

The two top-level files are updated after a successful run. Complete per-run snapshots remain in `details/`; failed runs do not publish a new top-level result.

- `analysis_ready.csv`: one row per selected participant, containing the original whole-screen and separate-pair values plus selected `spatial_*` and `prop_roi_total_*` features. The default configuration produces 115 columns; older complete runs remain in `details/`.
- `audit.md`: actual parameters, participant/trial/pair inclusion and missingness, and IDs/trials with possible early or delayed recording ends. Possible early means the recording ended before the nonlooking stop rule was observed; it is a review flag, not a confirmed button press or new exclusion.

Delay reporting uses **total observed positive delay**, summed across trials, both overall and per participant. Elapsed-delay ratios above 50% of summed individually valid trial total-looking time are descriptive context only, including valid but unpaired trials. Missing/invalid trial times are not replaced with zero; incomplete comparisons are labelled partial. Elapsed delay is not equivalent to extra looking or fatigue and is not the primary review criterion.

The **extra-exposure probe** separately estimates on-screen looking after the stop-rule trigger, using the original post-processed gaze files and saved input checksums. Finite screen coordinates and a positive finite pupil marker are required. Sample intervals are clipped to the delay window and capped at one median sampling interval; there is no missing-gap repair, new 400-ms visit minimum, restarted stopping rule or final-frame padding. Missing/invalid tracking and unsupported sampling gaps remain unknown, not observed looking-away.

The **primary review criterion is Pair 1 -> Pair 2**. Sum observed post-stop screen looking in Test1 and Test2, then divide by the sum of their two retained, valid formal total-looking durations. A ratio strictly above 50% suggests reviewing retained Pair 2 (Test3 and Test4) only. Pair 2 outcomes and Test3/Test4 exposure never determine this ratio. High ratios without usable Pair 2 outcomes are recorded separately. Exactly 50% is not flagged. The reference is exploratory, not a validated fatigue cutoff. No participant, trial, pair or analysis-ready value is removed or changed.

This descriptive reference is `REVIEW_REFERENCE` in `gaze_pipeline/extra_exposure.py`; the probe JSON records its actual value. It is separate from the extraction and inclusion rules in `config.json`.

No-stop-trigger or unavailable source windows are unassessed, not zero; all-unassessed Pair 1 exposure is missing. Partial observed sums and unknown gaze time are explicit. A partial observed sum can prompt review if it already exceeds the reference, while a low observed ratio does not establish low actual exposure. Both assessed windows can still have unknown gaze time. Pair-specific New/Old durations, New-minus-Old contrasts and Pair 2 minus Pair 1 changes are descriptive comparisons, not causal evidence or inferential tests. Earlier-trial cumulative fields and their legacy context flags remain secondary diagnostics only. Extra looking after the final Test cannot trigger review of earlier outcomes. Familiarization exposure, inter-trial gaps and actual displayed content during delay are not established by this probe.

Within each `details/<run ID>/` snapshot:

- `looking_time_trials.csv`, `looking_time_participants.csv`: existing trial decisions and participant averages.
- `pair_looking_time_participants.csv`: separate pair outcomes in participant-wide format.
- `pair_looking_time_pairs.csv`: one row per participant and pair, including missing outcomes and retention reasons; both pair slots are always represented.
- `termination_trials.csv`, `excluded_or_missing_trials.csv`, `sample_status.csv`, `audit_summary.json`: detailed audit records.
- `delay_looking_comparison.csv`: one row per participant, with summed delay, summed available total-looking time, trial coverage, delay/looking ratio and complete/partial review status. The Markdown audit highlights participants above the 50% threshold.
- `pair1_pair2_exposure.csv`: primary Pair 1 exposure ratio, exposure coverage, Pair 2 soft-review status, separate pair outcomes and descriptive changes. All participants are retained in the table; unavailable outcomes remain missing.
- `extra_exposure_trials.csv`: post-stop observed screen-looking estimates, outside-screen and unknown time, source checksums, and secondary cumulative earlier-trial diagnostics.
- `extra_exposure_participants.csv`: session exposure totals and secondary context diagnostics; primary Pair 2 prompts are in `pair1_pair2_exposure.csv`.
- `extra_exposure_probe.json`: definitions, source checks, legacy trial diagnostics and the primary `pair1_to_pair2` summary. Source/window errors are reported as unavailable; they do not exclude the analysis data.
- `column_dictionary.json`: column name, type and source module; see `docs/PARAMETERS.md` for naming and scientific meaning.
- `config_requested.json` and `config_resolved.json`: the exact requested settings and resolved input/output paths.
- `input_manifest.json`, `code_manifest.json`: input and source SHA-256 checksums.
- `run_record.json`: success/failure, invocation, Python/package/platform versions, Git commit and dirty status, and output hashes.
- `verification.json`: completed checks; historical comparisons appear only when explicitly requested.
- `total_looking_segments.log`, `first_looking_segments.log`: detailed timing records.
- `spatial_roi_trials.csv`, `spatial_roi_participants.csv`, `accepted_screen_looking_segments.csv`, `frame_roi_assignments.csv.gz`: ROI dwell and allocation diagnostics.
- `proportions_roi_total_*.csv`: per-trial proportions, participant features and contributing-trial records.
- `group_event_comparison/`: individual New/Old percentages, group means, specified event comparisons, supporting paired event contrasts, raw/reported p-values, methods and PNG/SVG/PDF figures.

## Object-side ROI proportion

The active proportion is **object-side ROI looking / (object-side ROI + empty-side ROI looking)**. It is not divided by total screen looking. Calculate each trial's ratio first, average retained same-event trials within each infant, and then weight infants equally in group summaries. Missing or zero denominators are unavailable; genuine zero numerators remain zero.

The object side follows both the original stimulus side and the New/Old reveal event. Proportion eligibility retains the chronological complete-pair prefix, so an unavailable Pair 1 cannot be replaced with Pair 2. Comparisons use original proportions and do not act on extra-exposure flags. The default specified contrasts are age within CON and condition within 12 months, separately for New/Old, with supporting paired event-difference comparisons. `comparison.p_value_adjustment: "none"` reports unadjusted two-sided p-values; no report-wide error control is claimed. Contrasts and the optional adjustment are explicit in `config.json`. See [the specification](docs/ROI_ANALYSIS.md) for assumptions and reporting history. An original twelve-test Holm analysis remains in its immutable run snapshot.

Only runs with `run_record.json` reporting `status: success` are complete. A failed run's partial tables are diagnostic artifacts. A parameter-description document explains a rule; the run record and saved configuration establish which rule was actually used.

A reporting-only audit revision can reuse a preserved run's trial tables without rerunning extraction. Such a revision is identified explicitly in the updated audit, with revised summary/comparison files and a provenance record under `Codex_2/04_Reports_and_revisions/audit_updates/`. Statistics-only comparison revisions use `Codex_2/04_Reports_and_revisions/comparison_updates/`. Store all supplemental Codex work records and program reports in `Codex_2`, outside `Analysis output`. Original run snapshots and the analysis-ready CSV remain unchanged.

## Verify

```powershell
uv run --frozen --cache-dir .uv-cache python -m unittest discover -s tests -v
```

For the original configuration, optionally compare with the existing dated results:

```powershell
uv run --frozen --cache-dir .uv-cache python main.py --reference-root ../Codex
```

This optional comparison checks whole-screen outputs and any selected ROI/proportion outputs against their historical reference tables. It is for refactor verification, not a permanent dependency. Historical checks cover overlapping participants and report additional rows without a reference. Legacy condition/group labels are normalized to CON/INT for this comparison. All current participants undergo input/result checks. If changing scientific parameters, do not expect historical comparisons to pass.

## Sharing and preservation

The Git repository contains source, configuration, tests, documentation and the dependency lock. Input data and current generated runs are outside this source directory. Data sharing is a separate decision; post-processing alone does not establish permission to publish participant data.

For each result to preserve, retain its complete successful run directory and the corresponding source commit and `uv.lock`. Document restricted laboratory processing upstream of these post-processed inputs separately; this repository's reproduction boundary starts at the post-processed CSV files.

See [the Git guide](docs/VERSION_CONTROL.md) for local commits, branches, GitHub publishing and code archives. This repository does not claim to preregister any already completed processing choices.
