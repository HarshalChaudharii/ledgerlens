# m2-extraction-rules-prototype (2026-12-14)

**Stage: prototype inspection (EVALUATION §11). Not a benchmark claim.**

The rule-based text-layer baseline on `synthetic-invoices/v0-prototype`: 8 digital PDFs of the development templates T1 and T2. Reproduce from commit `ccefb8c` (`git_dirty: false`):

```
cd backend && uv run python -m ledgerlens.evaluation --config ../evaluations/configs/m2-extraction-rules-prototype.toml
```

**Result:**
- Header 61/61 and lines 26/26: document exact match 1.0, cost $0.
- Both leakage checks passed.

A perfect score here shows that the **data is too easy** to separate systems: clean digital PDFs of the templates the rules were written for. It does not show that extraction is solved. Informative comparisons need scans and unseen templates (planned). Latency is from one run on the development machine and is not a performance claim.
