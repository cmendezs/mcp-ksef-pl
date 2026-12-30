"""Document-level allowances (BG-20) and charges (BG-21) in FA(2) and FA(3).

They are part of the VAT base, while the schemas only offer <Rozliczenie>,
which adjusts the amount due after P_15. The generators refuse them.
"""

from datetime import date
from decimal import Decimal

import pytest
from mcp_einvoicing_core import DocumentGenerationError
from mcp_einvoicing_core.en16931 import EN16931AllowanceCharge

from mcp_ksef_pl.generator import FA2Generator, FA3Generator
from mcp_ksef_pl.models import KSeFCorrectionRef, KSeFFA3Options, KSeFInvoice

_KOR = KSeFFA3Options(
    rodzaj_faktury="KOR",
    correction=KSeFCorrectionRef(
        data_wyst=date(2024, 1, 10), nr_fa_korygowanej="FV/2024/000", numer_ksefn=True
    ),
)

_VARIANTS = ["FA(2)", "FA(3)", "FA(3) KOR"]


def _item(amount: str, *, is_charge: bool) -> EN16931AllowanceCharge:
    return EN16931AllowanceCharge(
        is_charge=is_charge, amount=Decimal(amount), tax_category="S", tax_rate=Decimal("23")
    )


async def _generate(variant: str, invoice: KSeFInvoice) -> str:
    if variant == "FA(2)":
        return await FA2Generator().generate(invoice)
    options = _KOR if variant == "FA(3) KOR" else None
    return await FA3Generator().generate(invoice, options=options)


@pytest.mark.parametrize("variant", _VARIANTS)
@pytest.mark.parametrize(
    ("update", "message"),
    [
        (
            {"allowances_charges": [_item("100", is_charge=False)]},
            "document-level allowance.*line_allowances",
        ),
        ({"allowances_total": Decimal("100")}, "document-level allowance.*line_allowances"),
        (
            {"allowances_charges": [_item("15", is_charge=True)]},
            "document-level charge.*separate line",
        ),
        ({"charges_total": Decimal("15")}, "document-level charge.*separate line"),
    ],
)
async def test_document_level_amounts_are_refused(
    sample_invoice: KSeFInvoice, variant: str, update: dict[str, object], message: str
) -> None:
    with pytest.raises(DocumentGenerationError, match=message):
        await _generate(variant, sample_invoice.model_copy(update=update))


@pytest.mark.parametrize("variant", _VARIANTS)
async def test_zero_amounts_are_accepted(sample_invoice: KSeFInvoice, variant: str) -> None:
    items = [_item("0", is_charge=False), _item("0", is_charge=True)]
    invoice = sample_invoice.model_copy(update={"allowances_charges": items})
    assert "<P_15>2460.00</P_15>" in await _generate(variant, invoice)
