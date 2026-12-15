# Evaluations

Methodology and rules: [`docs/EVALUATION.md`](../docs/EVALUATION.md). **Empty by design.** No datasets or results exist yet, and none may be fabricated.

## Layout (created as needed)

```
evaluations/
  datasets/<name>/<version>/   # synthetic or licensed public data + DATASHEET.md (source, licence, generator seed)
    ground_truth/              # isolated: read only by the scoring step, never by the system under test
  datasets/restricted/         # git-ignored; never committed
  datasets/external/<name>/    # git-ignored; public datasets downloaded by script (e.g. FATURA v2), never committed
  configs/<experiment>.toml    # model+version, prompt version, retrieval params, seeds, dataset version
  results/<date>-<experiment>/ # curated, committed: metrics.json + manifest.json (commit, config, dataset hash, versions)
  runs/                        # git-ignored raw run output
```

## Rules

- A result is committed only with its manifest (git commit, config, dataset version or hash, seeds, model versions).
- Live-model runs are never part of normal CI. They run manually or in a separate workflow with explicit approval.
- Never commit credentials, real supplier or financial records, or restricted data.
