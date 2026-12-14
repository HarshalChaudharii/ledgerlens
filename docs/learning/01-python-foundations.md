# 01 · Python foundations (for a TypeScript developer)

Only the Python that LedgerLens relies on for **correctness**: types, immutable values, validating untrusted model output, and exact money arithmetic. All four are **Implemented** (M2 steps 1–3).

---

## 1. Type hints and mypy

**What.** Python annotations such as `def round_money(value: Decimal) -> Decimal:` are checked by **mypy**, a separate static checker, much like `tsc --noEmit`. We run it in `strict` mode with the Pydantic plugin.

**Why.** Python is dynamically typed. Without a checker, a `None` reaching arithmetic fails only at runtime, as it would in plain JavaScript.

**How it works, and the key difference from TypeScript.** TS types are *erased* at compile time. Python annotations are erased from *behaviour* (the interpreter ignores them), but they **remain readable at runtime** in `__annotations__`. That's what lets Pydantic build validators from the annotations (§3). TS can't do this, which is why Zod makes you write the schema and *infer* the type.

| TypeScript | Python | Used in LedgerLens |
|---|---|---|
| `"valid" \| "rounding_warning" \| "invalid"` | `Literal["valid", "rounding_warning", "invalid"]` | `Outcome` in `validation.py` |
| `T \| undefined` / `T?` | `T \| None` | `line_tax: Money \| None = None` |
| `readonly T[]` | `tuple[T, ...]` | `Invoice.lines` |
| `type Money = number & {brand}` | `Annotated[Decimal, BeforeValidator(...)]` | `Money` in `schema.py` |
| `tsc --strict` | `mypy` with `strict = true` | `backend/pyproject.toml` |

**Example.** `Annotated[Decimal, BeforeValidator(_parse_money)]` means "the static type is `Decimal`". It also attaches runtime metadata that Pydantic executes. mypy ignores the metadata, and Pydantic uses it.

**Alternatives.** Pyright (faster, used by VS Code's Pylance) or no checker at all. mypy has the Pydantic plugin, which checks model constructors.

**Limitations.**
- Hints are never enforced at runtime by Python itself. A wrong type from JSON passes silently unless something like Pydantic checks it.
- Untyped third-party libraries become `Any`. For example, `pypdfium2` ships no type information, so we told mypy to ignore its missing types.

**Code.** [`schema.py`](../../backend/src/ledgerlens/extraction/schema.py) (`Money`, `TaxRate`, `Quantity`), [`validation.py`](../../backend/src/ledgerlens/extraction/validation.py) (`Outcome`), `[tool.mypy]` in [`pyproject.toml`](../../backend/pyproject.toml).

**Interview questions.**
- *Are Python type hints enforced?* "Not by the interpreter. They're checked statically by mypy, like tsc. Unlike TypeScript they survive at runtime, which is why libraries like Pydantic can turn them into validators. So I get static checking and runtime validation from one declaration."
- *Why `strict` mode?* "It forbids implicit `Any` and untyped functions. In a financial codebase, an unnoticed `Any` is where a float or a `None` sneaks into money arithmetic."

**Self-check.**
1. Why can Pydantic read your types but Zod can't read TypeScript's?
2. What does `Annotated` add that a plain `Decimal` hint doesn't?

---

## 2. Dataclasses

**What.** `@dataclass(frozen=True)` generates `__init__`, `__repr__` and `__eq__` from the annotated fields. `frozen=True` blocks assignment to fields and generates `__hash__`. The hash only *works* if every field is hashable: hashing a frozen instance that holds a `list` or `dict` raises `TypeError`.

**Why.** Internal results (issues, counts, line pairs) need **value semantics** and immutability, without hand-written boilerplate.

**How it works.** It's a class decorator that reads the annotations and writes methods at class-creation time. `__eq__` compares field by field, so two `Counts(tp=1)` are equal. JavaScript has no value equality: `{tp: 1} === {tp: 1}` is `false`. Assigning to a field of a frozen instance raises `FrozenInstanceError`, which is stronger than TS `readonly` because TS only checks at compile time.

**LedgerLens example.** `Counts` in the metrics defines `__add__`, so per-document counts can be summed: `sum(scores, Counts())`. Tests then assert `score.header == Counts(tp=7, fp=1, fn=1)` directly.

**Dataclass or Pydantic?**

| | `@dataclass` | Pydantic `BaseModel` |
|---|---|---|
| Validates input | No | Yes |
| Cost | Very low | Higher (parsing) |
| Use for | Trusted values we construct | **Untrusted** input at a boundary |
| In LedgerLens | `Issue`, `ValidationResult`, `Counts`, `LinePair`, `Expected` | `Invoice`, `InvoiceLine` |

**Limitations.** `frozen` is **shallow**: a `list` field can still be mutated in place. A Codex review found exactly this. `Invoice.lines` was a list, so `parsed.lines.clear()` produced an invoice with zero lines, bypassing the "at least one line" rule. Fix: `tuple[InvoiceLine, ...]`. (`Invoice` is a Pydantic model, but the frozen-is-shallow rule is the same.) Hashability follows the fields: `Counts` (ints only) can be a dict key or a set member, but our `DocumentScore` holds `dict` fields, so `hash(score)` raises `TypeError` even though the dataclass is frozen.

**Code.** [`validation.py`](../../backend/src/ledgerlens/extraction/validation.py) (`Issue`, `ValidationResult`), [`extraction_metrics.py`](../../backend/src/ledgerlens/evaluation/extraction_metrics.py) (`Counts`, `Tally`, `LinePair`).

**Interview questions.**
- *Why not plain dicts for results?* "Dicts have no schema and no type checking, and a typo in a key is a silent bug. Frozen dataclasses give typed, immutable, comparable values for almost no cost."
- *Is a frozen object fully immutable?* "Only shallowly. Mutable containers inside it can still change, and it's only hashable if all its fields are. So I use tuples for collections in frozen models."

**Self-check.**
1. Why do our tests compare `Counts` objects with `==`, and why would that fail for JS objects?
2. How did a list field undermine a "minimum one line" rule?

---

## 3. Pydantic and schema validation

**What.** Pydantic parses untrusted data, such as LLM or rule-extractor output, into typed models. It raises a structured `ValidationError` when the data doesn't conform. It's Python's Zod.

**Why it matters for applied AI.** LLM output is **untrusted input** (AGENTS.md). Models invent fields, return numbers as floats, change formats and omit values. A strict schema turns all of that into an explicit, countable **schema failure**, instead of a silently wrong number flowing into matching. In our metrics a schema failure scores every gold field as missed.

**How it works.**

```mermaid
flowchart LR
    raw["raw dict from an extractor"] --> before["BeforeValidator<br/>(our format checks)"]
    before --> core["type check / coercion<br/>(lax or strict)"]
    core --> constraints["Field constraints<br/>min_length, gt, le"]
    constraints --> ok["frozen Invoice"]
    before -- fails --> err["ValidationError<br/>loc + msg per error"]
    core -- fails --> err
    constraints -- fails --> err
```

| Zod | Pydantic | In LedgerLens |
|---|---|---|
| `z.object({...}).strict()` | `ConfigDict(extra="forbid")` | rejects unknown keys such as `"approved": true` |
| `z.preprocess(fn, schema)` | `BeforeValidator(fn)` | `_parse_money`, `_parse_rate`, `_parse_date` |
| `schema.parse(data)` | `Model.model_validate(data)` | `validate_raw` |
| `z.coerce.number()` | the default **lax** mode | deliberately avoided |
| `.safeParse` | `try` / `except ValidationError` | `validate_raw` returns `(None, invalid)` |

**The lesson we learned the hard way: lax coercion.** By default Pydantic coerces:
- `"1.0"` becomes `qty = 1`;
- `0` becomes `invoice_date = 1970-01-01`;
- a JSON integer becomes a money `Decimal`.

For an extractor, coercion **hides errors**: the document "validates" with a value the model never actually produced correctly. The Codex review reproduced all three. Fixes:
- `Field(strict=True)` for quantities;
- regex-checked strings for money, rates and dates;
- no float, int, exponent, sign, NaN or Infinity accepted for money.

```python
_MONEY_RE = re.compile(r"\d{1,13}(\.\d{1,2})?")   # plain, non-negative, ≤ 2 decimals, bounded
Money = Annotated[Decimal, BeforeValidator(_parse_money)]
```

**Alternatives.** Dataclasses with hand-written checks (verbose, easy to miss cases). JSON Schema validation (language-neutral, but loses the typed objects). Provider "structured output" modes, planned for the LLM step: they help models *produce* valid JSON, but **don't replace validation**, because the values can still be wrong.

**Limitations.** A schema checks *shape and format*, not *truth*. `"total": "999.00"` passes the schema even if the document says 99.00. That's why arithmetic validation (§4) and evaluation against ground truth exist as separate layers.

**Code.** [`schema.py`](../../backend/src/ledgerlens/extraction/schema.py) (`_parse_money`, `_parse_rate`, `_parse_date`, `Invoice`), [`validation.py` `validate_raw`](../../backend/src/ledgerlens/extraction/validation.py#L136). Tests: `test_schema_failures_are_invalid` (30 cases) in [`test_validation.py`](../../backend/tests/extraction/test_validation.py).

**Interview questions.**
- *How do you handle malformed LLM output?* "Parse it against a strict schema at the boundary. A failure is a first-class outcome: the document goes to manual review, and my metrics count it as missing every field. I never repair it silently, because repair hides model errors."
- *Why reject type coercion?* "Coercion converts a model mistake into a plausible value. If the model emits a Unix timestamp where I asked for an ISO date, I want an error, not 1970-01-01."
- *Isn't structured output enough?* "It improves the format rate, but it doesn't verify the content. Schema validation is still needed for bounds and formats, and evaluation for correctness."

**Self-check.**
1. Give two values Pydantic's lax mode accepts that our schema rejects, and why each matters.
2. Which layer catches a well-formed but wrong total?

---

## 4. Decimal arithmetic and rounding

**What.** `decimal.Decimal` is exact base-10 arithmetic. Money uses it, never `float` (an AGENTS.md rule).

**Why.** `float` is binary IEEE-754, the same as a JS `number`. Most decimal fractions have no exact binary form:

```python
>>> 0.1 + 0.2
0.30000000000000004
>>> round(1.845, 2)            # the spec's own half-paisa example
1.84                            # wrong: 1.845 is stored as 1.84499999999999997335…
>>> Decimal("1.845").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
Decimal('1.85')                 # what PRODUCT-SPEC §5 requires
```

**How it works.**
- **Construct from strings.** `Decimal(0.1)` copies the float's error: `0.1000000000000000055511…`. That's one reason the schema refuses floats.
- **`quantize(Decimal("0.01"), rounding=...)`** rounds to paise. The rounding mode matters:

  | Value | `ROUND_HALF_UP` (our spec) | `ROUND_HALF_EVEN` (Python's default, "banker's") |
  |---|---|---|
  | 1.845 | 1.85 | 1.84 |
  | 1.835 | 1.84 | 1.84 |

- **The context.** Every operation uses an implicit *context* (precision, which defaults to 28 significant digits, and rounding mode). It's **process- or thread-level state that any caller can change**. A GPT review proved that a caller setting `prec = 9` changed our generated dataset. Fix: `with localcontext(_CONTEXT):` around generation and validation, with a fixed 40-digit, `ROUND_HALF_UP` context. It's like a hidden global setting in a Node library; the fix is to set it explicitly at your entry point.
- **Bounds.** Money is limited to 13 integer digits, quantity to 1,000,000 and lines to 200. So every product and sum fits within 40 digits and is **exact**. Without bounds, `"5E+25"` silently lost a paisa in a sum (a Codex finding).

**LedgerLens example** (PRODUCT-SPEC §5): CTY-03, 37 × ₹18.35 = ₹678.95. Tax = 678.95 × 0.18 = 122.2110, which rounds to **122.21**. Half-paisa case: 41 × ₹0.25 = ₹10.25, tax 1.845, which rounds **up** to ₹1.85.

**Alternatives.**

| Approach | Pros | Cons |
|---|---|---|
| `Decimal` (ours) | Exact, readable, explicit rounding | Slower; context pitfalls |
| Integer paise (`int`) | Fast, simple, no context | Rates and division still need explicit rounding rules; easy to mix units |
| `float` | Fast | Wrong for money; never |
| JS: `decimal.js` / `big.js` / `BigInt` paise | Same ideas in Node | JS has no built-in decimal type |

PostgreSQL's equivalent is `NUMERIC` (planned for M3).

**Limitations.** `Decimal("1250.0") == Decimal("1250.00")` is `True` (and the hashes match), but `str()` differs. Compare values, not strings. Operations that exceed the context's precision **round silently** unless you bound inputs or trap `Inexact`.

**Code.** [`validation.py`](../../backend/src/ledgerlens/extraction/validation.py) (`round_money`, `_CONTEXT`, `validate_invoice`), [`generator.py`](../../backend/src/ledgerlens/synthetic/generator.py) (`_round`, `generate`).

**Interview questions.**
- *Why not float for money?* "Binary floats can't represent most decimal amounts. Python's `round(1.845, 2)` returns 1.84 because the stored value is slightly below 1.845. Decimal from strings, with an explicit rounding mode, gives the result the business rule specifies."
- *What's a Decimal context, and why did it bite you?* "It's implicit precision and rounding state. Our generator's random draws depended on a Decimal check, so a caller's lower precision changed the whole dataset. Running generation inside a fixed local context made it deterministic again."
- *HALF_UP or HALF_EVEN?* "Whatever the business rule says. Our spec says HALF_UP, but Python's default is HALF_EVEN, so I always pass the mode explicitly."

**Self-check.**
1. What does `Decimal(0.1)` produce, and why does our schema refuse float input?
2. Why do input bounds make the arithmetic provably exact?
3. Under HALF_EVEN, what is 1.845 rounded to 2 places?
