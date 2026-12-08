# Start here

This project uses one entry point, one configuration file and separate extraction modules. Open the `Analysis` source directory, beside `data_pre` and `Analysis output` under `Gaze attribution`.

## Run the pipeline

Open PowerShell in this directory and create the locked Python 3.12 environment:

```powershell
uv sync --frozen --cache-dir .uv-cache
uv run --frozen --cache-dir .uv-cache python main.py
```

After creating that environment, you can also run its Python directly:

```powershell
.\.venv\Scripts\python.exe main.py
```

Run only `main.py` for normal processing. Edit `INPUT_DIR`, `ORDER_FILE` and `OUTPUT_DIR` at the top of that file. The current input is `data_pre`; results are written to the separate `Analysis output` directory:

```text
Analysis output/
  analysis_ready.csv    Latest successful combined participant table
  audit.md              Latest successful concise audit
  details/
    <run ID>/           Complete run copy, component tables, logs and records
```

The two top-level files are updated after a successful run. Each complete run copy remains in `details`. A run is complete when its `run_record.json` reports `status: success`.

## Where to make changes

| Change | Location |
|---|---|
| Select ages or participants | `selection` in `config.json` |
| Set input, order-reference or output paths | The three path definitions at the top of `main.py` |
| Set validation/measurement windows, thresholds or ROIs | `rules` in `config.json` |
| Select existing analyses | `analyses` in `config.json` |
| Read parameter meanings and units | Adjacent `_description...` fields in `config.json`; the parameter document is supplementary |
| Add an extraction outcome | Add a module, register/call it and merge its outputs in `main.py` |
| Learn the Git workflow | `docs/VERSION_CONTROL.md` |
| Understand the migration from older scripts | `docs/REFACTOR_REVIEW.md` |

`participants: []` selects all participants in the chosen age directories. To select individuals, use complete IDs such as `["8mo_P001", "12mo_P001"]`; age is part of the unique identifier.

`measurement_end_ms: null` applies no fixed upper cap; the continuous nonlooking stop rule still applies. The configuration contains both values and explanations. `_description...` fields do not affect calculations. Each run saves the requested configuration and the resolved paths from `main.py`.

## What the audit contains

`audit.md` reports actual parameters; samples, missingness and exclusions; early/delayed termination; and, when selected, an additional exploratory ROI group/event comparison. Participant, trial and pair counts are reported separately.

A recording that ends before the whole-screen nonlooking rule is observed is flagged as **possible early termination, review required**. A recording that continues after the rule triggers has a positive delay. Neither flag adds an automatic exclusion rule.

Delay is summed across trials. A separate descriptive probe compares observed extra screen looking during Pair 1 delays with Pair 1 formal total-looking time. A ratio strictly above 50% prompts review of retained Pair 2 only; it does not exclude data or diagnose fatigue. Missing tracking remains unknown. `pair1_pair2_exposure.csv` contains the ratios, coverage and separate pair outcomes. See the README for definitions and detailed records.

## Current extraction scope

The pipeline extracts whole-screen first/total looking time, separate pair outcomes, track ROI dwell and object-side ROI proportions. Fami files verify stimulus order. The selected exploratory comparison module also exports group/event summaries, tests and figures. Pupil-change analysis and laboratory Pupillo preprocessing remain outside this entry point.

`config.json` selects `looking_time`, `pair_looking_time`, `spatial_roi`, `proportions` and `group_event_comparison` by default. Only `main.py` needs to be run. Prerequisites are automatic. The complete CSV includes the original looking-time fields and new ROI/proportion fields.

The active proportion is object-side ROI time / (object-side ROI + empty-side ROI time). Ratios are calculated per trial before averaging same-event values per infant. New and Old are reveal events. ROI bounds are in `rules.track_rois`. The `comparison` block specifies group pairs, resampling, alpha and `p_value_adjustment` (default `none`, unadjusted two-sided p-values). The default pairs are 12CON-8CON and 12CON-12INT; New/Old and supporting event differences are reported separately. See [docs/ROI_ANALYSIS.md](docs/ROI_ANALYSIS.md).

The whole-screen timing, validation and pair rules remain unchanged. An incomplete first pair still prevents using the second; first and total looking use their own retention decisions. A zero ROI denominator can reduce proportion-eligible pairs without discarding the original time outcome. Read `group_event_comparison/comparison_report.md` inside the latest run's details directory for results and figures; the audit links to that directory. Comparisons are exploratory and do not automatically exclude data.

## Version control

Git is installed on this computer and works in PowerShell. Git records local file history; GitHub hosts remote repositories; Git Bash is an optional terminal interface.

Source code and local data are managed separately. The local Git workflow connects editing, execution, checks and commits before publishing source changes. See the Git guide for commands.
