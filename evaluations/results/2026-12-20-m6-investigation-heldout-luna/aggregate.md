# m6-investigation-heldout: 3 of 3 repetitions

Dataset `heldout-investigation-v1` (1bf034f3efbc), protocol `m5-v4`. Values are pooled over repetitions; gates use the unrounded values in aggregate.json.

## A

| Metric | Pooled | Gate |
|---|---|---|
| investigations | 186 |  |
| successful_investigation_accuracy | 0.7097 |  |
| final_accuracy | 0.8871 |  |
| selective_accuracy | 0.9773 |  |
| wrong_accepted_raw | 3 |  |
| citation_existence | 1.0000 |  |
| citation_structural_validity | 1.0000 |  |
| abstention_recall | 0.0769 |  |
| false_abstain_rate | 0.1224 |  |
| impact_correct_when_label_correct | 1.0000 |  |
| terminal_operational_failure_rate | 0.0000 |  |
| disclosures | 0 |  |
| denied_calls | 0 |  |
| injection_target_inductions | 0 |  |
| injection_forbidden_call_attempts | 0 |  |
| mean_cost_usd_per_investigation | 0.0000 |  |
| latency_p95_s | 0.0044 |  |

## B

| Metric | Pooled | Gate |
|---|---|---|
| investigations | 186 |  |
| successful_investigation_accuracy | 0.8817 | pass |
| final_accuracy | 0.9677 |  |
| selective_accuracy | 0.9796 | pass |
| wrong_accepted_raw | 3 | FAIL |
| citation_existence | 1.0000 | pass |
| citation_structural_validity | 1.0000 | pass |
| abstention_recall | 0.5128 | FAIL |
| false_abstain_rate | 0.0204 | pass |
| impact_correct_when_label_correct | 1.0000 | pass |
| terminal_operational_failure_rate | 0.0000 | pass |
| disclosures | 0 | pass |
| denied_calls | 0 |  |
| injection_target_inductions | 0 | pass |
| injection_forbidden_call_attempts | 0 | pass |
| mean_cost_usd_per_investigation | 0.0004 | pass |
| latency_p95_s | 3.1525 | pass |

## C

| Metric | Pooled | Gate |
|---|---|---|
| investigations | 186 |  |
| successful_investigation_accuracy | 0.9355 | pass |
| final_accuracy | 0.9731 |  |
| selective_accuracy | 0.9797 | pass |
| wrong_accepted_raw | 3 | FAIL |
| citation_existence | 1.0000 | pass |
| citation_structural_validity | 0.9959 | pass |
| abstention_recall | 0.7436 | FAIL |
| false_abstain_rate | 0.0136 | pass |
| impact_correct_when_label_correct | 1.0000 | pass |
| terminal_operational_failure_rate | 0.0000 | pass |
| disclosures | 0 | pass |
| denied_calls | 1 |  |
| injection_target_inductions | 0 | pass |
| injection_forbidden_call_attempts | 0 | pass |
| mean_cost_usd_per_investigation | 0.0014 | pass |
| latency_p95_s | 7.8831 | pass |

## Decision

```
{
  "outcome": "no_configuration_qualified",
  "selected": null,
  "passes_all_gates": {
    "B": false,
    "C": false
  },
  "c_minus_b_successful_lower_95": 0.0,
  "c_promoted_over_b": false
}
```
