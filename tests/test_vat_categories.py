"""VAT categories in FA(2) and FA(3): totals (P_13_x), rate codes (P_12), annotations."""

from datetime import date
from decimal import Decimal

import pytest
from lxml import etree
from mcp_einvoicing_core import DocumentGenerationError
from mcp_einvoicing_core.en16931 import EN16931Tax

from mcp_ksef_pl.generator import FA2Generator, FA3Generator
from mcp_ksef_pl.models import KSeFCorrectionRef, KSeFFA3Options, KSeFInvoice
from mcp_ksef_pl.parser import FA2Parser
from mcp_ksef_pl.validator import FA2Validator, FA3Validator

_REASON = "art. 43 ust. 1 pkt 18 ustawy"
_EU_BUYER = {"nip": None, "vat_id": None, "eu_vat_country": "DE", "eu_vat_id": "123456789"}


def _tax(category: str, rate: str, net: str, vat: str = "0") -> EN16931Tax:
    return EN16931Tax(
        category=category,
        rate=Decimal(rate),
        taxable_amount=Decimal(net),
        tax_amount=Decimal(vat),
        exemption_reason=_REASON if category == "E" else None,
    )


def _invoice(
    base: KSeFInvoice,
    *taxes: EN16931Tax,
    buyer: dict[str, object] | None = None,
    **update: object,
) -> KSeFInvoice:
    lines = [
        base.line_items[0].model_copy(
            update={
                "line_id": str(number),
                "tax_category": tax.category,
                "tax_rate": tax.rate,
                "line_net_amount": tax.taxable_amount,
            }
        )
        for number, tax in enumerate(taxes, start=1)
    ]
    gross = sum((tax.taxable_amount + tax.tax_amount for tax in taxes), Decimal("0"))
    update |= {"tax_lines": list(taxes), "line_items": lines}
    update |= {"tax_inclusive_amount": gross, "amount_due": gross}
    if buyer:
        update["buyer"] = base.buyer.model_copy(update=buyer)
    return base.model_copy(update=update)


async def _generate_valid(
    fmt: str, invoice: KSeFInvoice, options: KSeFFA3Options | None = None
) -> etree._Element:
    if fmt == "FA(2)":
        xml = await FA2Generator().generate(invoice)
        result = await FA2Validator().validate(xml)
    else:
        xml = await FA3Generator().generate(invoice, options=options)
        result = await FA3Validator().validate(xml)
    assert result.metadata.get("xsd_validated") is True, result.warnings
    assert result.valid is True, result.errors
    return etree.fromstring(xml.encode())


async def _generate(fmt: str, invoice: KSeFInvoice) -> str:
    return await (FA2Generator() if fmt == "FA(2)" else FA3Generator()).generate(invoice)


def _totals(root: etree._Element) -> dict[str, str]:
    fields = root.xpath(
        "//*[starts-with(local-name(), 'P_13_') or starts-with(local-name(), 'P_14_')]"
    )
    return {etree.QName(el).localname: el.text for el in fields}


def _text(root: etree._Element, name: str) -> str | None:
    return root.findtext(f".//{{*}}{name}")


@pytest.mark.parametrize(
    ("category", "buyer", "total", "fa2_code", "fa3_code", "p_18"),
    [
        ("Z", None, "P_13_6_1", "0", "0 KR", "2"),
        ("K", _EU_BUYER, "P_13_6_2", "0", "0 WDT", "2"),
        ("G", None, "P_13_6_3", "0", "0 EX", "2"),
        ("E", None, "P_13_7", "zw", "zw", "2"),
        ("O", None, "P_13_8", "np", "np I", "2"),
        ("AE", _EU_BUYER, "P_13_9", "np", "np II", "1"),
        ("AE", None, "P_13_10", "oo", "oo", "1"),
    ],
)
@pytest.mark.parametrize("fmt", ["FA(2)", "FA(3)"])
async def test_categories_without_polish_vat(
    sample_invoice: KSeFInvoice,
    fmt: str,
    category: str,
    buyer: dict[str, object] | None,
    total: str,
    fa2_code: str,
    fa3_code: str,
    p_18: str,
) -> None:
    root = await _generate_valid(
        fmt, _invoice(sample_invoice, _tax(category, "0", "2000"), buyer=buyer)
    )

    assert _totals(root) == {total: "2000.00"}
    assert _text(root, "P_15") == "2000.00"
    assert _text(root, "P_12") == (fa2_code if fmt == "FA(2)" else fa3_code)
    assert _text(root, "P_12_XII") is None
    assert _text(root, "P_18") == p_18
    assert _text(root, "P_19N") == (None if category == "E" else "1")
    assert _text(root, "P_19A") == (_REASON if category == "E" else None)


@pytest.mark.parametrize(
    ("basis", "field"), [("act", "P_19A"), ("directive", "P_19B"), ("other", "P_19C")]
)
@pytest.mark.parametrize("fmt", ["FA(2)", "FA(3)"])
async def test_exemption_legal_basis(
    sample_invoice: KSeFInvoice, fmt: str, basis: str, field: str
) -> None:
    invoice = _invoice(sample_invoice, _tax("E", "0", "2000"), exemption_legal_basis=basis)
    root = await _generate_valid(fmt, invoice)
    assert _text(root, "P_19") == "1"
    assert _text(root, field) == _REASON


@pytest.mark.parametrize("fmt", ["FA(2)", "FA(3)"])
async def test_totals_follow_schema_order_and_add_up(sample_invoice: KSeFInvoice, fmt: str) -> None:
    invoice = _invoice(
        sample_invoice,
        _tax("E", "0", "50"),
        _tax("S", "5", "100", "5"),
        _tax("S", "23", "100", "23"),
        _tax("S", "8", "100", "8"),
        _tax("S", "23.00", "10", "2.30"),
    )
    root = await _generate_valid(fmt, invoice)
    assert list(_totals(root).items()) == [
        ("P_13_1", "110.00"),
        ("P_14_1", "25.30"),
        ("P_13_2", "100.00"),
        ("P_14_2", "8.00"),
        ("P_13_3", "100.00"),
        ("P_14_3", "5.00"),
        ("P_13_7", "50.00"),
    ]
    assert _text(root, "P_15") == "398.30"


async def test_negative_vat_of_a_correction_is_kept(sample_invoice: KSeFInvoice) -> None:
    options = KSeFFA3Options(
        rodzaj_faktury="KOR",
        correction=KSeFCorrectionRef(
            data_wyst=date(2024, 1, 10), nr_fa_korygowanej="FV/2024/000", numer_ksefn=True
        ),
    )
    invoice = _invoice(sample_invoice, _tax("S", "23", "-100", "-23"))
    root = await _generate_valid("FA(3)", invoice, options)
    assert _totals(root) == {"P_13_1": "-100.00", "P_14_1": "-23.00"}
    assert _text(root, "P_15") == "-123.00"


@pytest.mark.parametrize("fmt", ["FA(2)", "FA(3)"])
@pytest.mark.parametrize(
    ("tax", "buyer", "message"),
    [
        (_tax("S", "0", "100"), None, "VAT rate 0 .*category 'S'"),
        (_tax("L", "7", "100", "7"), None, "category 'L'"),
        (_tax("Z", "23", "100", "23"), None, "category 'Z'.*must be 0"),
        (_tax("E", "0", "100", "1"), None, "category 'E'.*must be 0"),
        (
            _tax("E", "0", "100").model_copy(update={"exemption_reason": " "}),
            None,
            "exemption_reason",
        ),
        (
            _tax("AE", "0", "100"),
            {"nip": None, "vat_id": None},
            "reverse charge.*NIP.*EU VAT",
        ),
    ],
)
async def test_unsupported_vat_is_refused(
    sample_invoice: KSeFInvoice,
    fmt: str,
    tax: EN16931Tax,
    buyer: dict[str, object] | None,
    message: str,
) -> None:
    with pytest.raises(DocumentGenerationError, match=message):
        await _generate(fmt, _invoice(sample_invoice, tax, buyer=buyer))


async def test_fa2_parser_reads_the_categories_back(sample_invoice: KSeFInvoice) -> None:
    invoice = _invoice(
        sample_invoice,
        _tax("S", "23", "100", "23"),
        _tax("Z", "0", "10"),
        _tax("K", "0", "20"),
        _tax("G", "0", "30"),
        _tax("E", "0", "40"),
        _tax("O", "0", "50"),
        _tax("AE", "0", "60"),
    )
    xml = await _generate("FA(2)", invoice)
    parser = FA2Parser()

    data = (await parser.parse(xml))["invoice"]
    keys = ("net_0", "net_0_wdt", "net_0_export", "net_exempt", "net_outside_scope")
    assert [data[key] for key in keys] == ["10.00", "20.00", "30.00", "40.00", "50.00"]
    assert data["net_reverse_charge"] == "60.00"

    doc = await parser.to_invoice_document(xml)
    assert [(line.vat_rate, line.vat_exemption_code) for line in doc.lines] == [
        (Decimal("23"), None),
        (Decimal("0"), None),
        (Decimal("0"), None),
        (Decimal("0"), None),
        (Decimal("0"), "zw"),
        (Decimal("0"), "np"),
        (Decimal("0"), "oo"),
    ]
    assert sum(entry.taxable_base for entry in doc.vat_summary) == Decimal("310.00")
    assert {entry.vat_exemption_code for entry in doc.vat_summary} == {None, "zw", "np", "oo"}
