"""Contract version metadata and the applicable-version rule (PRODUCT-SPEC §6.5).

Version metadata is structured runtime data: which versions exist, whose they are and when they
take effect. Prices exist only in the contract text. Applicability is decided **here, from the
complete metadata**, never from a ranked search result, so a search that misses the applicable
version cannot make another version applicable (the M4 finding).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class ContractMeta:
    contract_id: str
    supplier_id: str
    version: str
    effective_from: date
    signed_date: date

    @property
    def key(self) -> tuple[str, str]:
        return (self.contract_id, self.version)


def visible_versions(
    meta: Iterable[ContractMeta], supplier_id: str, as_of: date
) -> tuple[ContractMeta, ...]:
    """This supplier's versions signed on or before ``as_of`` (a later signature is invisible)."""
    return tuple(m for m in meta if m.supplier_id == supplier_id and m.signed_date <= as_of)


def applicable_versions(
    meta: Iterable[ContractMeta],
    *,
    contract_id: str,
    supplier_id: str,
    order_date: date,
    as_of: date,
) -> tuple[ContractMeta, ...]:
    """Every visible version of this supplier's ``contract_id`` tied for the latest
    ``effective_from`` on or before ``order_date``, sorted by version. Empty when none applies
    (including a contract id that belongs to another supplier)."""
    own = [
        m
        for m in visible_versions(meta, supplier_id, as_of)
        if m.contract_id == contract_id and m.effective_from <= order_date
    ]
    if not own:
        return ()
    latest = max(m.effective_from for m in own)
    return tuple(sorted((m for m in own if m.effective_from == latest), key=lambda m: m.version))
