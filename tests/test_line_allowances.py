"""Line allowances (BG-27) and charges (BG-28) in FA(2) and FA(3).

P_10 carries every discount that is not already part of the net unit price.
The schemas have no line field for charges, so those are refused.
"""

from datetime import date
from decimal import Decimal

import pytest
from lxml import etree
from mcp_einvoicing_core import DocumentGenerationError
from mcp_einvoicing_core.en16931 import EN16931AllowanceCharge

from mcp_ksef_pl.generator import FA2Generator, FA3Generator
from mcp_ksef_pl.models import KSeFCorrectionRef, KSeFFA3Options, KSeFInvoice
from mcp_ksef_pl.parser import FA2Parser
from mcp_ksef_pl.validator import FA2Validator, FA3Validator

_KOR = KSeFFA3Options(
    rodzaj_faktury="KOR",
    correction=KSeFCorrectionRef(
        data_wyst=date(2024, 1, 10), nr_fa_korygowanej="FV/2024/000", numer_ksefn=True
    ),
)

_VARIANTS = ["FA(2)", "FA(3)", "FA(3) KOR"]


def _item(amount: str, *, is_charge: bool = False) -> EN16931AllowanceCharge:
    return EN16931AllowanceCharge(
        is_charge=is_charge, amount=Decimal(amount), tax_category="S", tax_rate=Decimal("23")
    )


def _invoice(invoice: KSeFInvoice, *items: EN16931AllowanceCharge) -> KSeFInvoice:
    """10 x 210.00 less 100.00 of discounts: the net amount stays 2000.00."""
    line = invoice.line_items[0].model_copy(
        update={"unit_price": Decimal("210"), "line_allowances": list(items)}
    )
    return invoice.model_copy(update={"line_items": [line]})


async def _generate(variant: str, invoice: KSeFInvoice) -> str:
    if variant == "FA(2)":
        return await FA2Generator().generate(invoice)
    options = _KOR if variant == "FA(3) KOR" else None
    return await FA3Generator().generate(invoice, options=options)


def _field(xml: str, name: str) -> str | None:
    return etree.fromstring(xml.encode()).findtext(f".//{{*}}FaWiersz/{{*}}{name}")


@pytest.mark.parametrize("variant", _VARIANTS)
@pytest.mark.parametrize(
    ("amounts", "p_10"),
    [
        (["100"], "100.00"),
        (["60.5", "39.5"], "100.00"),
        (["99.12345678"], "99.12345678"),
        ([], None),
        (["0"], None),
    ],
)
async def test_allowances_are_written_to_p10(
    sample_invoice: KSeFInvoice, variant: str, amounts: list[str], p_10: str | None
) -> None:
    xml = await _generate(variant, _invoice(sample_invoice, *map(_item, amounts)))

    assert _field(xml, "P_10") == p_10
    assert _field(xml, "P_9A") == "210.00"
    assert _field(xml, "P_11") == "2000.00"

    validator = FA2Validator() if variant == "FA(2)" else FA3Validator()
    result = await validator.validate(xml)
    assert result.metadata.get("xsd_validated") is True, result.warnings
    assert result.valid is True, result.errors


@pytest.mark.parametrize("variant", _VARIANTS)
async def test_too_many_decimals_are_refused(sample_invoice: KSeFInvoice, variant: str) -> None:
    invoice = _invoice(sample_invoice, _item("0.123456789"))
    with pytest.raises(
        DocumentGenerationError,
        match=r"line 1: line_allowances total 0\.123456789 .*8 decimal places .*P_10",
    ):
        await _generate(variant, invoice)


@pytest.mark.parametrize("variant", _VARIANTS)
async def test_line_charge_is_refused(sample_invoice: KSeFInvoice, variant: str) -> None:
    invoice = _invoice(sample_invoice, _item("100"), _item("5", is_charge=True))
    with pytest.raises(DocumentGenerationError, match=r"line 1: .*no field for a line charge"):
        await _generate(variant, invoice)


async def test_fa2_parser_reads_the_discount_back(sample_invoice: KSeFInvoice) -> None:
    parser = FA2Parser()
    discounted = await _generate("FA(2)", _invoice(sample_invoice, _item("100")))
    assert (await parser.parse(discounted))["lines"][0]["discount_net"] == "100.00"

    plain = await _generate("FA(2)", _invoice(sample_invoice))
    assert (await parser.parse(plain))["lines"][0]["discount_net"] == ""
