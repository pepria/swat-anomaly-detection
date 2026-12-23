# Fixes after the code review

An external review of the repository listed problems in the detection and evaluation code. Each point was checked in the code;
those that were real are fixed (commit "Fix issues found in the code review"), and the experiments were rerun.

## What was fixed

| Problem | Verdict | Fix |
|---|---|---|
| `run_synthetic.py`: injection sigma computed on all training rows (start-up, gaps) | real | sigma from valid rows (`valid_mask`); same in `run_synthetic_explain.py` |
| `s / thr` for the combined score breaks for thresholds <= 0 (negative log-likelihood) | latent: all calibrated thresholds are positive | `evaluate.score_ratio` = `(s - thr) / |thr| + 1`, identical for thr > 0 |
| "Training threshold" row: scores of sampled, non-contiguous rows, smoothed afterwards | real | `pipeline.train_scores`: contiguous blocks, smoothed like a test recording, valid rows selected afterwards |
| Early stopping on random validation rows (overlapping windows, autocorrelation) | real | validation = contiguous time blocks (`SWAT_VAL_SPLIT=random` reproduces the old behaviour) |
| `best_state` stays `None` when the validation loss is NaN | real | keep the current weights, print a warning |
| GMM contribution used only the diagonal of the covariance | real | contribution from the precision matrix (`d_i (P d)_i`, clipped at 0) |
| Contribution normalisation on `[::5]` (main) vs `[::20]` (synthetic) rows | real | one function (`train_scores`) for both |
| `actuator_flip` turned the valve state 0 into 2 | real | 0 is kept |
| `IndexError` for single-line knowledge-base chunks | real | `_body()` helper |
| Pickle file not closed; default A12 path contained an upload id | real | `with open`; default `<raw>/SWaT.A12_OTDataset_Mar_26.zip` |
| A12 label files not in the repository | real | `scripts/rebuild_a12_labels.py` rebuilds them from the attack catalog (identical to the files used so far) |
| No tests | partly | `tests/test_review_fixes.py` (8 tests); the open pull request of the other team member adds 26 more |
| "Claude backend never run" | wrong | it was run; outputs are in `outputs/explanations/llm/` |

Not changed: the first window is filled with values of the following window (no effect, evaluation starts at 10:30); the GMM BIC always
picks the largest k of the grid (16): a larger grid would change the GMM results and the GMM is not the main model.

## Effect on the results (A12, main configuration A11+A10 noAIT, mean of 3 seeds)

| Model | AUC before -> after | Event recall before -> after | False-alarm events before -> after |
|---|---|---|---|
| WinAE | 0.894 -> 0.900 | 0.91 -> 0.91 | 1.0 -> 2.3 |
| AE | 0.880 -> 0.877 | 0.61 -> 0.67 | 5.7 -> 6.7 |
| LSTM-AE | 0.873 -> 0.867 | 0.76 -> 0.82 | 4.3 -> 4.7 |
| GMM | 0.871 -> 0.871 | 0.73 -> 0.73 | 7.0 -> 7.0 |
| IForest | 0.751 -> 0.751 | 0.52 -> 0.52 | 7.3 -> 7.3 |

The ranking and the conclusions of the main experiment do not change; only the neural models move slightly (early stopping).

### Training-time threshold (no re-calibration)

FPR on clean normal data with the threshold learnt on the training data, before -> after (false-alarm events with this
threshold in brackets, after the fix; with the calibration hour they are 2-7):

| Configuration | GMM | AE | WinAE | LSTM-AE | IForest |
|---|---|---|---|---|---|
| A11+A10, noAIT (main) | 0.98 -> 0.08 (19) | 0.83 -> 0.05 (20) | 0.00 -> 0.04 (16) | 0.00 -> 0.06 (18) | 0.11 -> 0.17 (16) |
| A11+A10, all features | 1.00 -> 1.00 | 1.00 -> 0.53 (17) | 0.00 -> 0.51 (18) | 0.00 -> 0.51 (17) | 0.12 -> 0.26 (13) |
| A11 only, noAIT | 1.00 -> 0.95 | 1.00 -> 0.99 | 1.00 -> 1.00 | 1.00 -> 1.00 | 0.08 -> 0.07 (20) |
| A11 only, all features | 1.00 -> 1.00 | 1.00 -> 1.00 | 1.00 -> 1.00 | 1.00 -> 1.00 | 0.08 -> 0.22 (18) |

The old numbers were produced by a biased computation (sampled, non-contiguous rows for the point models; only the first 60,000
training rows for the window models). After the fix the picture is different from both the old table and from a simple
"not dramatic" reading:

- In the **main configuration** the training threshold costs 4-8% FPR and 16-20 false-alarm events instead of 0.2-0.5% and 2-7 with the
  calibration hour; the old 83-98% for GMM and AE was an artefact.
- With **A11 only or with AIT features** the training threshold still fails completely (50-100% FPR: the models alarm on almost all clean
  data), because of the domain shift between recordings. The old statement that only the window models stay at <= 0.1% without
  re-calibration was wrong: they are not more robust (0.00 -> 0.51 with all features).
- Re-calibration on a short recent normal window therefore stays necessary; how much it matters depends on how diverse the training data is.

RESULTS.md (section 1, findings 4 and 5), RESULTS_zh.md and the README now say this.

### Synthetic injections (`run_synthetic.py`, 40 injections)

| | recall before -> after | hit@1 before -> after | hit@3 before -> after | false-alarm events before -> after |
|---|---|---|---|---|
| WinAE | 0.63 -> 0.55 | 0.80 -> 0.60 | 0.90 -> 0.83 | 1 -> 0 |
| AE | 0.73 -> 0.65 | 0.58 -> 0.50 | 0.80 -> 0.78 | 4 -> 17 |
| LSTM-AE | 0.55 -> 0.40 | 0.60 -> 0.73 | 0.80 -> 0.83 | 6 -> 4 |

With the sigma of the valid rows the injections are smaller in raw units, so recall drops, as the review expected; the earlier
numbers were optimistic. The AE false alarms in the clean part (4 -> 17) come from one seed of the retrained network and should not
be over-interpreted.

### Explanations on the synthetic injections and on SWaT 2015

`docs/synthetic_explanation_eval.md` and `docs/swat2015_explanation_eval.md` contain the numbers after the fixes. The main changes:
tag localisation on the synthetic injections stays at 0.97-1.00, the WinAE "high" confidence is still reliable on them (11 of 11) but the AE "high"
is not (0.72), and on SWaT 2015 the WinAE "high" confidence (1 attack among 7 events) does not carry over.

## Methodological points that code cannot fix

- The configuration (A11+A10, noAIT) and the hyper-parameters (rule margin, acknowledgement time, smoothing windows) were chosen
  by looking at A12, which has only 11 attacks. The A12 numbers are therefore optimistic; SWaT 2015 and the synthetic injections are the
  less biased checks.
- The signature classifier and the category mapping were written knowing the A12 attacks. The leave-one-out retrieval score (0.4) is
  the more honest number for the explanation layer than the category accuracy (0.7).
- `outputs/` (metrics, tables, figures, synthetic results, anomaly JSON and explanations) and the numbers in RESULTS.md, RESULTS_zh.md and
  the README were regenerated after these fixes (all A12 configurations and the SWaT 2015 setup with 3 seeds, the synthetic injections
  and the explanations of the main configuration).

## Fifth review: consistency after PR #8

| Point | Verdict | What was done |
|---|---|---|
| README and RESULTS still say "with no false alarm" for the level-jump rule (README 138, RESULTS 56-57 and 214) although the 2015 check adds 56 false-alarm events | **correct** | the statements now say "on A12" and point to the 2015 check; RESULTS (en/zh), README, `docs/rule_extensions_evaluation.md` and `docs/stuck_rule_evaluation.md` agree |
| the frozen-sensor numbers exist in two versions (120 s, 0 -> 0.17 against 60 s, 32 %) | correct (two different experiments, the second one is the tuned setting) | README and RESULTS give both and name the recommended setting (`stuck_s=60`, longest flat run); the examples use 60 |
| `scripts/eval_jump_2015.py` writes the per-tag file to `outputs/jump_2015_rows_by_tag.csv`, the repository has `outputs/jump_2015/rows_by_tag.csv` | **correct** | the script writes to `outputs/jump_2015/`; a rerun gives a file identical to the committed one |
| `md_safe` does not touch `@`, GitHub turns `admin@evil.example` into a mailto link | correct, low priority | `@` is escaped; test added |
| the reason of the AIT201 false alarms was not investigated | correct | investigated (`docs/rule_extensions_2015_validation.md`): the analyser is almost flat in the training week (largest step in 5 min 2.4, limit 4.8) and its level and movement differ in the attack week (median 194 against 266, steps up to 39); 26 of 65 jump segments (40 %) follow a dosing-pump change (19 % at random), so the dosing explains part of it |
| design trade-offs already documented (selection on the test day, latch, calibration, sensitivity to the training data, onset rule) | agreed | nothing to change; they are listed in `docs/threat_model.md` and in the limitations |
| branches, a release tag, a statement on the use of AI | partly done | own merged branches deleted; the tag and the statement are for the team to decide (below in the hand-over notes, not committed) |

## Source check of the knowledge base

Each file of `knowledge_base/` was checked against its stated source and, where possible, against the raw data.

| File | Source | Check | Result |
|---|---|---|---|
| `02_tag_dictionary.md`, `05_mined_invariants.md`, `04_swat2015_attack_catalog.md` | generated by scripts from A11 normal data / the iTrust 2015 attack list | regenerated | **identical to the committed files** |
| `04_a12_attack_catalog.md` | iTrust A12 information sheet (the attack table is an image in the .docx) and an earlier exploratory analysis | names, targets and order compared with the sheet; the effects checked against the A12 recording | names, targets, order agree; windows = sheet times + 24 min 50 s, end + 40 s (attack 7 starts earlier, when P102 is switched on); effects of attacks 1, 4, 9, 10, 11 confirmed; two corrections (below) |
| `01_process_overview.md` | public descriptions (Goh 2016, Mathur and Tippenhauer 2016) and the 2026 data | compared with the equipment list and Goh 2016 | **P207/P208 and P603 contradicted the official equipment list** (corrected earlier in `02`, not in `01`); duty/standby roles of P301/P401 are the opposite of Goh 2016 (2015 plant): noted. The Mathur and Tippenhauer paper is not available here and was not checked |
| `03_attack_and_fault_patterns.md` | claimed: Goh 2016, Adepu and Mathur, condition monitoring | searched Goh 2016 for each pattern | the paper only gives the SSSP/SSMP/MSSP/MSMP taxonomy and two example attacks; replay, drift, stuck, noise, spike and "invariant" do not appear in it; the source note is rewritten |

Corrections of facts:

- **"After attack 1, P401, P403 and UV401 stay off for the rest of the day"** (README, RESULTS en/zh, a code comment, the catalog and `03`) is wrong for two of the three: P403 stays off (99 % of the time), **P401 and UV401 keep running (100 %)**. All places now say that only the NaHSO3 dosing pump P403 stays off. The conclusion of the evaluation caveat (the "normal" seconds between later attacks are not normal) holds.
- **Attack 6, "falls by about 77 mm in 2 minutes"**: measured 50.6 mm in the first 2 minutes and 73.4 mm over the 161 s window; the text says so now.
- RESULTS said "7 classes" for the signature categories; the code has 9.

Effect on the results: the known-attack score of the window AE is 0.8 instead of 0.9 (one event; attack 4 and attack 6 have the same title); everything else is unchanged.

## Fourth review: pull request #7 (render-time escaping, rule extensions)

| Point | Verdict | What was done |
|---|---|---|
| `md_safe` can be bypassed by a reference-style link (`[the procedure][p]` and a line `[p]: http://evil...`) and by forged report sections (newlines in the summary) | **correct, reproduced** with python-markdown: two clickable links to the attacker's address, "Recommended checks" and "Confidence:" twice | `md_safe` now makes the text one line, escapes every markdown special character and the HTML, breaks URLs and `www.` addresses, escapes a leading list marker; tests for both examples (0 links, one real "Confidence:" paragraph); the claim in `docs/threat_model.md` now matches the code |
| the "11/11" result is tuned on the test day | correct (the document says so) | independent check on SWaT 2015 with unchanged settings (`docs/rule_extensions_2015_validation.md`): the level-jump rule raises the analyser attacks from 1 to 4 of 6, but adds 56 false-alarm events (A12: none), so the gain transfers, "no false alarm" does not |
| `sweep_window.py` selects on A12 and its output is not committed | correct | noted as part of the selection-on-the-test-day limitation (README, RESULTS); not changed |
| blind spots of the level-jump rule (slow ramp, held step) | correct | `docs/threat_model.md` section 3, item 6 |
| the threat model is out of date (items 4 and 5) | correct | updated (frozen sensors 32 %, analysers and the level-jump rule) |
| the benchmark numbers 0.73 and 6.7 do not match RESULTS (0.64, 3.3) | **not correct, for the second time**: `RESULTS.md` (main table) and `outputs/metrics_all.csv` give 0.73 (GMM event recall, 0.727) and 6.7 (AE false-alarm events, 6.667); 0.64 and 3.3 are the values before the regeneration of PR #5 | unchanged; checked again against `metrics_all.csv` |

## Third review: security and the second pull request

| Point | Verdict | What was done |
|---|---|---|
| `pickle.load` of the run state (`events.py`) can execute arbitrary code | correct | the state is JSON (`swatad/persist.py`, `feature_space.json`); no pickle is loaded any more, the tracked pickles were converted (the JSON content equals the pickled content) and removed; `scripts/convert_run_state.py` converts your own old pickles |
| the LLM output is parsed without validation and put into markdown | correct | `sanitize_llm_output`: fixed fields, types and lengths, HTML escaped, markdown links and images broken, category and sources never taken from the model; `docs/explanation.schema.json`; tests |
| good design that should be stressed in the report | correct | `docs/threat_model.md` section 1 and RESULTS section 5 |
| data leaves the plant through the Claude back-end | correct | `auto` no longer uses Claude just because an API key is set: it needs `SWAT_ALLOW_EXTERNAL_LLM=1`; a notice is printed; documented |
| the sentinel values `-1e300 - arange(n)` are not distinct in float64 (1 of 5 values), the comment is wrong | correct; the result was right only because of `& ~g` | replaced by a cleaner implementation |
| resetting the count at a gap lets a frozen sensor escape with short repeated dropouts | **correct, reproduced** (15 min frozen, 3 s dropout every 100 s: 0 flagged rows) | the count now pauses over gap rows (0 -> 484 flagged rows); test added; a "too many gaps" alarm is still open (`docs/threat_model.md`) |
| the durations of the attacks identify #6, #7, #11 | correct, small | documented as a limitation |
| the held-out blocks come only from A10 | correct | documented; the conclusion is unchanged |
| training-data sensitivity (GMM recall 0.64 -> 0.42) | the effect is real, but **0.64 is the old value**: the regenerated RESULTS (since PR #5) has 0.73 for the GMM and 6.7 (not 3.3) false-alarm events for the AE, so the correct figures are 0.73 -> 0.42 and 6.7 -> 10.7 | moved to the limitations of README and RESULTS |
| the PR title is duplicated | correct | edited |
| three blind spots of the rule layer (latch, poisoned calibration window, silent gaps) and a threat model | correct (checked in `rules.py`) | `docs/threat_model.md`; no code change, no published number changes |

## Second review: three further points

| Point | Verdict | What was done |
|---|---|---|
| The frozen-sensor rule fires during communication gaps (reproduced: 181 flagged rows in a simulated 300 s outage) | **correct** | rows with `_gap == 1` break a run and are never reported; test added. The explainer also crashed on a stuck hit; fixed. See `docs/stuck_rule_evaluation.md` |
| The A12 knowledge base contains the attack times, so the explainer (and the Claude back-end) can match an event to an attack by time; the label file was rebuilt from the same lines | **correct** | the times now live only in `labels/A12_attack_list.csv`; the A12 catalog gives durations only (as the 2015 catalog already did; clock times inside the 2015 attack texts were removed too); `scripts/build_kb.py` and `scripts/rebuild_a12_labels.py` read the attack list, the labels are identical to the files used so far. The template results do not change (the template does not use the times) |
| The training-time threshold is still computed on the data the models were fitted on (in-sample), so the 4-8% FPR is too high | **right in principle, small in practice** | `scripts/eval_heldout_threshold.py` keeps 4 blocks of 4 h of A10 out of the training and takes the threshold there (below) |

### In-sample against held-out threshold (A12, A11+A10, noAIT, 3 seeds, LSTM-AE 1 seed)

| Model | Threshold | FPR clean | False-alarm events | Event recall |
|---|---|---|---|---|
| GMM | calibration hour | 0.003 | 2.3 | 0.42 |
| | in-sample | 0.137 | 20.3 | 0.33 |
| | held-out | 0.132 | 20.3 | 0.30 |
| AE | calibration hour | 0.009 | 10.7 | 0.79 |
| | in-sample | 0.016 | 18.0 | 0.73 |
| | held-out | 0.014 | 15.3 | 0.73 |
| WinAE | calibration hour | 0.002 | 2.7 | 0.91 |
| | in-sample | 0.032 | 13.7 | 0.82 |
| | held-out | 0.038 | 14.3 | 0.79 |
| LSTM-AE | calibration hour | 0.009 | 8.0 | 0.91 |
| | in-sample | 0.084 | 17.0 | 0.73 |
| | held-out | 0.083 | 17.0 | 0.73 |
| IForest | calibration hour | 0.024 | 7.3 | 0.49 |
| | in-sample | 0.103 | 15.7 | 0.52 |
| | held-out | 0.428 | 14.3 | 0.64 |

For GMM, AE, WinAE and LSTM-AE the held-out threshold is practically the same as the in-sample one, so the in-sample bias is not the reason for the gap
to the calibration hour; the gap comes from the change between the training recordings and A12 (domain shift), and the statement in
RESULTS.md stays as it is. IForest is erratic (its score level differs between the blocks). Removing 16 hours of A10 changes the models themselves
(for instance the GMM event recall with the calibration hour is 0.42 here against 0.73 in the main run), so only compare the rows of this table with each other.
