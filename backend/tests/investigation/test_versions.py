from datetime import date

from ledgerlens.investigation.versions import ContractMeta, applicable_versions

META = [
    ContractMeta("C-77", "konkan", "base", date(2025, 4, 1), date(2025, 3, 18)),
    ContractMeta("C-77", "konkan", "A1", date(2025, 10, 1), date(2025, 9, 15)),
    ContractMeta("C-77", "konkan", "A2", date(2026, 2, 1), date(2026, 1, 20)),
    ContractMeta("C-77", "konkan", "A3", date(2026, 2, 1), date(2026, 1, 22)),
    ContractMeta("C-77", "konkan", "A4", date(2026, 3, 11), date(2026, 2, 25)),
    ContractMeta("C-90", "sahyadri", "base", date(2025, 1, 1), date(2024, 12, 1)),
]


def versions(
    on: date, *, supplier: str = "konkan", as_of: date = date(2026, 4, 15), contract: str = "C-77"
) -> list[str]:
    found = applicable_versions(
        META, contract_id=contract, supplier_id=supplier, order_date=on, as_of=as_of
    )
    return [m.version for m in found]


def test_every_version_tied_for_the_latest_date_is_kept() -> None:
    assert versions(date(2026, 3, 10)) == ["A2", "A3"]


def test_effective_date_boundary() -> None:
    assert versions(date(2026, 3, 11)) == ["A4"]  # on its effective date
    assert versions(date(2026, 1, 31)) == ["A1"]  # the day before A2/A3
    assert versions(date(2025, 4, 1)) == ["base"]


def test_no_version_applies_before_the_first() -> None:
    assert versions(date(2025, 3, 31)) == []


def test_supplier_scope_hides_another_suppliers_contract() -> None:
    assert versions(date(2026, 3, 10), supplier="sahyadri") == []
    assert versions(date(2026, 3, 10), supplier="konkan", contract="C-90") == []


def test_a_version_signed_after_as_of_is_invisible() -> None:
    # A3 is signed 2026-01-22: on 2026-01-21 only A2 of the tie is visible
    assert versions(date(2026, 3, 10), as_of=date(2026, 1, 21)) == ["A2"]
