"""Decimal places of quantity (P_8B) and unit price (P_9A) in FA(2) and FA(3).

The bundled XSDs allow 6 decimals for P_8B (TIlosci) and 8 for P_9A
(TKwotowy2). Values within those limits must be written unchanged, and values
beyond them must be refused rather than rounded.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest
from lxml import etree
from mcp_einvoicing_core import DocumentGenerationError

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


def _with_line(
    invoice: KSeFInvoice,
    quantity: str,
    unit_price: str,
    net: str = "2000.00",
    base_quantity: str = "1",
) -> KSeFInvoice:
    line = invoice.line_items[0].model_copy(
        update={
            "quantity": Decimal(quantity),
            "unit_price": Decimal(unit_price),
            "unit_price_base_quantity": Decimal(base_quantity),
            "line_net_amount": Decimal(net),
        }
    )
    total = Decimal(net).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    vat = (total * Decimal("0.23")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    tax = invoice.tax_lines[0].model_copy(update={"taxable_amount": total, "tax_amount": vat})
    return invoice.model_copy(
        update={
            "line_items": [line],
            "tax_lines": [tax],
            "tax_inclusive_amount": total + vat,
            "amount_due": total + vat,
        }
    )


async def _generate(variant: str, invoice: KSeFInvoice) -> str:
    if variant == "FA(2)":
        return await FA2Generator().generate(invoice)
    options = _KOR if variant == "FA(3) KOR" else None
    return await FA3Generator().generate(invoice, options=options)


def _field(xml: str, name: str) -> str | None:
    return etree.fromstring(xml.encode()).findtext(f".//{{*}}FaWiersz/{{*}}{name}")


@pytest.mark.parametrize("variant", _VARIANTS)
@pytest.mark.parametrize(
    ("quantity", "unit_price", "p_8b", "p_9a"),
    [
        ("1.255", "0.0125", "1.255", "0.0125"),
        ("0.123456", "0.12345678", "0.123456", "0.12345678"),
        ("-1.255", "0.00000001", "-1.255", "0.00000001"),
        # Values with up to 2 decimals keep the format of earlier releases.
        ("10", "200", "10.00", "200.00"),
        ("1.5", "99.9", "1.50", "99.90"),
        # Trailing zeros beyond the limit do not carry precision.
        ("1.2550000", "0.0125000000", "1.255", "0.0125"),
    ],
)
async def test_decimals_are_written_unchanged_and_xsd_valid(
    sample_invoice: KSeFInvoice,
    variant: str,
    quantity: str,
    unit_price: str,
    p_8b: str,
    p_9a: str,
) -> None:
    xml = await _generate(variant, _with_line(sample_invoice, quantity, unit_price))

    assert _field(xml, "P_8B") == p_8b
    assert _field(xml, "P_9A") == p_9a

    validator = FA2Validator() if variant == "FA(2)" else FA3Validator()
    result = await validator.validate(xml)
    assert result.metadata.get("xsd_validated") is True, result.warnings
    assert result.valid is True, result.errors


@pytest.mark.parametrize("variant", _VARIANTS)
@pytest.mark.parametrize(
    ("quantity", "unit_price", "message"),
    [
        ("1.2345678", "1", r"line 1: quantity 1\.2345678 .*6 decimal places .*P_8B"),
        ("1", "0.123456789", r"line 1: unit_price 0\.123456789 .*8 decimal places .*P_9A"),
    ],
)
async def test_too_many_decimals_are_refused(
    sample_invoice: KSeFInvoice, variant: str, quantity: str, unit_price: str, message: str
) -> None:
    with pytest.raises(DocumentGenerationError, match=message):
        await _generate(variant, _with_line(sample_invoice, quantity, unit_price))


@pytest.mark.parametrize("variant", _VARIANTS)
async def test_line_net_amount_keeps_two_decimals(
    sample_invoice: KSeFInvoice, variant: str
) -> None:
    xml = await _generate(variant, _with_line(sample_invoice, "1", "10.005", net="10.005"))
    assert _field(xml, "P_11") == "10.01"


@pytest.mark.parametrize("variant", _VARIANTS)
@pytest.mark.parametrize(
    ("unit_price", "base_quantity", "p_9a"),
    [("125", "100", "1.25"), ("1.25", "100", "0.0125"), ("10", "0.5", "20.00"), ("9", "3", "3.00")],
)
async def test_price_is_converted_to_one_unit(
    sample_invoice: KSeFInvoice, variant: str, unit_price: str, base_quantity: str, p_9a: str
) -> None:
    invoice = _with_line(sample_invoice, "10", unit_price, base_quantity=base_quantity)
    xml = await _generate(variant, invoice)

    assert _field(xml, "P_9A") == p_9a
    assert _field(xml, "P_8B") == "10.00"
    assert _field(xml, "P_11") == "2000.00"

    validator = FA2Validator() if variant == "FA(2)" else FA3Validator()
    result = await validator.validate(xml)
    assert result.metadata.get("xsd_validated") is True, result.warnings
    assert result.valid is True, result.errors


@pytest.mark.parametrize("variant", _VARIANTS)
@pytest.mark.parametrize(
    ("base_quantity", "message"),
    [
        ("3", r"line 1: unit_price 10 / unit_price_base_quantity 3 .*8 decimal places .*P_9A"),
        ("0", r"line 1: unit_price_base_quantity 0 must be greater than zero"),
        ("-1", r"line 1: unit_price_base_quantity -1 must be greater than zero"),
    ],
)
async def test_unusable_base_quantity_is_refused(
    sample_invoice: KSeFInvoice, variant: str, base_quantity: str, message: str
) -> None:
    invoice = _with_line(sample_invoice, "1", "10", base_quantity=base_quantity)
    with pytest.raises(DocumentGenerationError, match=message):
        await _generate(variant, invoice)


async def test_fa2_parser_reads_the_decimals_back(sample_invoice: KSeFInvoice) -> None:
    xml = await _generate("FA(2)", _with_line(sample_invoice, "1.234567", "0.12345678"))
    parser = FA2Parser()

    line = (await parser.parse(xml))["lines"][0]
    assert (line["quantity"], line["unit_price_net"]) == ("1.234567", "0.12345678")

    doc_line = (await parser.to_invoice_document(xml)).lines[0]
    assert doc_line.quantity == Decimal("1.234567")
    assert doc_line.unit_price == Decimal("0.12345678")
