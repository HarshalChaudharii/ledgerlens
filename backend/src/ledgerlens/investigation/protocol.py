"""Versioned investigation protocols: which prompt, rules, validator and scoring a run uses.

Each component keeps its own version id (ADR-0010), and every manifest records all four. A
run config names one protocol. A config without a ``protocol`` key is a historical config and
runs ``m5-v3``, the combination of the published preliminary run, so those configs stay
reproducible unchanged. New runs name ``m5-v4`` explicitly.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Protocol:
    name: str
    prompt: str  # investigate-*: the system prompt and the claim fields in its output schema
    rules: str  # rules-*: the deterministic decision tables (configuration A, the mock)
    validator: str  # validator-*: the evidence checks before a label is accepted
    scoring: str  # scoring-*: how predictions are scored against the answer key


PROTOCOLS: dict[str, Protocol] = {
    "m5-v3": Protocol("m5-v3", "investigate-v3.1", "rules-v1", "validator-v3", "scoring-v1"),
    "m5-v4": Protocol("m5-v4", "investigate-v4", "rules-v2", "validator-v4", "scoring-v2"),
}
HISTORICAL = PROTOCOLS["m5-v3"]
CURRENT = PROTOCOLS["m5-v4"]


def protocol(name: str) -> Protocol:
    if name not in PROTOCOLS:
        raise ValueError(f"unknown investigation protocol {name!r}: one of {sorted(PROTOCOLS)}")
    return PROTOCOLS[name]


def rules_for_prompt(prompt_version: str) -> str:
    """The rules version paired with a prompt (the mock provider answers with the rules)."""
    return next(p.rules for p in PROTOCOLS.values() if p.prompt == prompt_version)
