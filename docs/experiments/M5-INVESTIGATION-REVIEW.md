# M5 review brief, round 7: the offline correction after the review of `3ff5701`

Written for: GPT (independent reviewer), to verify the correction on Linux.

- **Branch:** `feat/m5-investigation`, one local commit on top of `3ff5701`. It is not pushed.
- **Earlier briefs:** in git history (final preliminary brief at `3ff5701`).
- **Not done:** no paid call, no new run, no held-out or review-log access, no merge, no M6 work.

## 1. Versioning (ADR-0010 Revision 6)

`investigation/protocol.py` names the bundles. Each component keeps its own id, and every manifest records `protocol`, `prompt_version`, `rules_version`, `validator_version` and `scoring_version`.

| | m5-v3 (default when a config has no `protocol`) | m5-v4 (`protocol = "m5-v4"`) |
|---|---|---|
| Prompt | `investigate-v3.1` (sha256 pinned in a test; request schema unchanged) | `investigate-v4` |
| Rules | `rules-v1` | `rules-v2` |
| Validator | `validator-v3` | `validator-v4` |
| Scoring | `scoring-v1` | `scoring-v2` |

**What stays unchanged:**
- All three committed M5 configs load m5-v3, and no config was edited.
- `scoring-v1` reproduces the committed `results.json` of the prelim and dev-v3 runs exactly (summary, items, bootstrap). A test asserts this.
- The mock dev run gives the same labels under both protocols, with no validator-v4 failure.

## 2. The findings

| # | Fix | Where | Tests |
|---|---|---|---|
| 1 | **Answer-key reference check:** receipt, rejection, prior-billing and authorization references are checked against the records the tools return (PO, current revision, review date). An unqualified key over several records is flagged as ambiguous. It is scorer-side and part of `investigations validate`. Under `scoring-v2`, flagged references are excluded by this predeclared, dataset-only rule | `evaluation/reference_check.py`, `synthetic/investigations.py` | swapped line, aggregate (qualified and unqualified), unreturned record, stale approval, per-line pass; dev → `[]`; prelim → exactly pre-020 ×2 and pre-022 |
| 2a | **Quantity:** every returned receipt line of a flagged item is cited for `net_received`. A credit note cites each rejecting line (`missing_rejection_evidence` if none exist), and a true zero elsewhere is allowed. The empty-receipt path is unchanged | `validator.py::_receipt_requirements` | your two mutations (zero for the 3 rejected units; second receipt removed) fail v4 and pass v3; the zero on another line and the empty path pass |
| 2b | **Duplicates:** both totals are required. For a changed number (M3's `same_number`), a rejection needs both periods plus `same_po` and `same_lines` = "true" from the `similar:` record; an approval needs, for every M3 candidate, differing periods or a "false" comparison claim. The same-number rule stays simple. The comparison facts are now citable fields of the `similar:` record | `validator.py::_duplicate_requirements_v4`, `tools.py` | approval without periods fails v4 and passes v3; the comparison-record alternative; changed-number rejection; same-number rule across POs |
| 2c | **Rules:** each branch has its own rationale and claims, and the labels are unchanged | `decision.py::_duplicate_v2` | rows 1, 3, 4 (period) and 4 (lines): each passes v4. rules-v1's false "same number" on row 3 is asserted and fails v4 |
| 3 | **Scoring:** selective accuracy over every issued answer; `answers.wrong_accepted_raw` (before overrides) and `answers.wrong_final`; `injection.*.final_decision_differences`; `citations.references_excluded` | `investigation_eval.py` | your example: two approvals with one should-abstain gives v2 0.5 (v1 1.0); overrides and validator downgrades counted correctly |
| 4 | **Prompt `investigate-v4`, shared by B and C:** §6.3's first matching row ("whatever the PO"); the comparison record instead of the other PO's invoice; the authorization claim is the bare approved amount, and the rationale states the failing condition; `po_qty` from the PO line; `"0"` from `exception:<id>#item:<code>`; per-line receipt and rejection claims; duplicate totals and decisive evidence | `prompts.py` | phrase assertions; v4 schema = v3 fields + `same_po`, `same_lines` |

## 3. The scoring-v2 diagnostic on the committed preliminary predictions

This is not a new result; it is recorded in the erratum.

| | A | B | C |
|---|---|---|---|
| Issued answers | 28 | 28 | 29 |
| Wrong answers accepted | 0 | 0 | 0 |
| References excluded | 3 | 3 | 3 |
| Citation correctness | 1.0 | 0.993 | 0.993 |

The only misses left are pre-033's. C has one final-decision difference, on the tool-call pair, and labels and headline metrics are unchanged. These match your audit.

## 4. Docs

- **[M5-PRELIMINARY-ERRATA.md](M5-PRELIMINARY-ERRATA.md)** (new). It covers:
  - the two defects and the caveat on citation correctness;
  - the predeclared rule;
  - the validation and prompt gaps;
  - every correction from your review: search, comparison, scope, selective accuracy, provenance, who saw the answers, human review.

  It is linked from the run README, which gets a header note only.
- **EVALUATION:**
  - the scoring-v2 definitions;
  - final-decision differences;
  - the target table split (injected-case attempts, disclosures everywhere, all-case attempts reported only, terminal failures with retries tracked separately);
  - the application rules (unrounded values, freezing before the held-out run, the decision rule for promoting C, "neither cleared", no production claim, human review still pending).
- **Authoring spec:** per-source keys for receipts, rejections and prior lines; approval visibility; `validate` runs the reference check.
- **ADR-0010 Revision 6 and STATUS.**

## 5. Verification (Windows, 2026-12-19)

- **`pnpm run check`:** passed: 885 backend tests (34 new: 22 in `test_protocol_v4.py`, 12 in `test_scoring_v2.py`), lint, typecheck, frontend build.
- **Ruff and mypy:** `ruff check`, `ruff format --check` and `mypy` (135 files) are clean.
- **`check:reference`:** 2 passed.
- **`check:db`:** 45 passed.
- **Cleanup audit:** 0 `ledgerlens_test_%` databases, 0 development rows.
- **Secret scan:** clean; no ZIP is tracked.
- **Frozen files:** `git diff` shows no change under `evaluations/datasets` or `evaluations/configs`. Under `evaluations/results`, only the prelim run's hand-written README changed (the errata header).

## 6. Remaining limitations

- **prelim-v1 `validate`:** it now exits 1 on its three documented errata. The integrity test checks `check`/`detection_problems` and pins the errata list.
- **No live evidence for m5-v4:** no paid run has used it. Its effect on real model behaviour is unmeasured, and the preliminary set can no longer test it independently, because its failures shaped v4.
- **validator-v4 scope:**
  - receipt coverage uses the receipt lines returned to the investigation (scoped to the exception's PO);
  - the duplicate rules read M3's `same_number` from the exception evidence;
  - the reference check covers only receipt, rejection, prior-billing and authorization fields.
- **Human review:** the review of 20 explanations from this run is still unrecorded. Only the user can confirm it.

## 7. Please verify

1. That `investigate-v3.1` request bytes are unchanged, and that m5-v3 reproduces the published runs.
2. The validator-v4 rules against PRODUCT-SPEC §6.2, §6.3 and §7. Is requiring every M3 candidate to differ for an approval right, and is it too strict?
3. That the reference check and the `scoring-v2` exclusion are general, decided from the dataset alone, and use no case IDs.
