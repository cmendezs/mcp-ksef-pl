"""Regression tests for faults that gave wrong invoices or a false "valid"."""

from datetime import date
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from lxml import etree
from mcp_einvoicing_core import DocumentGenerationError
from mcp_einvoicing_core.en16931 import EN16931Address, EN16931Tax

from mcp_ksef_pl import server
from mcp_ksef_pl.config import KSeFEnvironment, KSeFSettings
from mcp_ksef_pl.lifecycle import KSeFLifecycleManager, KSeFSearchCriteria
from mcp_ksef_pl.models import (
    KSeFCorrectionRef,
    KSeFFA3Options,
    KSeFInvoice,
    KSeFParty,
    KSeFPodmiot3,
    KSeFPodmiotUpowazniony,
)

_ADDRESS = EN16931Address(
    line_one="ul. Testowa 1", city="Warszawa", postcode="00-916", country_code="PL"
)
_CORRECTION = KSeFCorrectionRef(
    data_wyst=date(2024, 1, 10), nr_fa_korygowanej="FV/0", numer_ksefn=True
)


def _changed(invoice: KSeFInvoice, **update: Any) -> KSeFInvoice:
    return invoice.model_copy(update=update)


def _buyer(**fields: Any) -> KSeFParty:
    fields.setdefault("address", _ADDRESS)
    return KSeFParty(name="Nabywca", **fields)


def _untaxed(invoice: KSeFInvoice, category: str, buyer: KSeFParty) -> KSeFInvoice:
    net = invoice.line_items[0].line_net_amount
    line = invoice.line_items[0].model_copy(
        update={"tax_category": category, "tax_rate": Decimal("0")}
    )
    tax = EN16931Tax(
        category=category, rate=Decimal("0"), taxable_amount=net, tax_amount=Decimal("0")
    )
    return _changed(
        invoice,
        buyer=buyer,
        line_items=[line],
        tax_lines=[tax],
        tax_total=Decimal("0"),
        tax_inclusive_amount=net,
        amount_due=net,
    )


def _values(xml: str, path: str) -> list[str]:
    root = etree.fromstring(xml.encode())
    expr = "/".join(f"*[local-name()='{part}']" for part in path.split("/"))
    return [el.text for el in root.xpath(f"//{expr}")]


async def _xml(invoice: KSeFInvoice, **options: Any) -> str:
    return await server.generate_fa3_invoice(invoice, KSeFFA3Options(**options))


async def _assert_valid(xml: str) -> None:
    result = await server.validate_fa3_invoice(xml)
    assert result.valid, result.errors
    assert result.metadata["xsd_validated"] is True


# -- validator ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("</Faktura>", ""),
        ("<P_2>", "<P_3>"),
        ("<Nazwa>", "<Nazwa>A & B"),
        ("<Faktura ", '<!DOCTYPE Faktura [<!ENTITY a "b">]>\n<Faktura '),
        ("</Faktura>", "</Faktura><x/>"),
    ],
)
@pytest.mark.parametrize("version", ["2", "3"])
async def test_unreadable_xml_is_invalid(
    sample_invoice: KSeFInvoice, version: str, old: str, new: str
) -> None:
    generate = getattr(server, f"generate_fa{version}_invoice")
    validate = getattr(server, f"validate_fa{version}_invoice")
    xml = (await generate(sample_invoice)).replace(old, new, 1)
    result = await validate(xml)
    assert result.valid is False
    assert any("cannot be parsed" in error for error in result.errors)


async def test_missing_schema_is_invalid(sample_invoice: KSeFInvoice) -> None:
    xml = await _xml(sample_invoice)
    with patch("mcp_ksef_pl.validator._resolve_schema_path", return_value=None):
        result = await server.validate_fa3_invoice(xml)
    assert result.valid is False
    assert result.metadata["xsd_validated"] is False


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('encoding="UTF-8"', 'encoding="ISO-8859-2"', "UTF-8"),
        ("<Nazwa>", "<Nazwa>\x86", "discouraged"),
        ("<Nazwa>", "<Nazwa>&#x86;", "discouraged"),
        ("<Faktura ", "<?foo bar?>\n<Faktura ", "processing instructions"),
    ],
)
async def test_xml_that_ksef_refuses_is_invalid(
    sample_invoice: KSeFInvoice, old: str, new: str, message: str
) -> None:
    xml = (await _xml(sample_invoice)).replace(old, new, 1)
    result = await server.validate_fa3_invoice(xml)
    assert result.valid is False
    assert any(message in error for error in result.errors), result.errors


@pytest.mark.parametrize("version", ["2", "3"])
async def test_namespace_prefix_is_accepted(sample_invoice: KSeFInvoice, version: str) -> None:
    generate = getattr(server, f"generate_fa{version}_invoice")
    validate = getattr(server, f"validate_fa{version}_invoice")
    root = etree.fromstring((await generate(sample_invoice)).encode())
    namespace = etree.QName(root).namespace
    prefixed = etree.Element(root.tag, nsmap={"tns": namespace})
    prefixed.extend(list(root))
    xml = etree.tostring(prefixed, encoding="unicode")
    assert "<tns:P_1>" in xml
    result = await validate(xml)
    assert result.valid, result.errors


async def test_total_differing_from_vat_fields_is_invalid(sample_invoice: KSeFInvoice) -> None:
    xml = (await _xml(sample_invoice)).replace("<P_15>2460.00", "<P_15>999.00")
    result = await server.validate_fa3_invoice(xml)
    assert result.valid is False


# -- totals -------------------------------------------------------------------


@pytest.mark.parametrize(
    "update",
    [
        {"tax_lines": []},
        {"tax_inclusive_amount": Decimal("500"), "amount_due": Decimal("500")},
        {
            "tax_lines": [
                EN16931Tax(
                    category="S",
                    rate=Decimal("23"),
                    taxable_amount=Decimal("10"),
                    tax_amount=Decimal("2.30"),
                )
            ]
        },
        {
            "tax_lines": [
                EN16931Tax(
                    category="S",
                    rate=Decimal("23"),
                    taxable_amount=Decimal("2000"),
                    tax_amount=Decimal("99"),
                )
            ]
        },
        {"prepaid_amount": Decimal("50")},
        {"rounding_amount": Decimal("0.5")},
        {"amount_due": Decimal("100")},
    ],
)
@pytest.mark.parametrize("version", ["2", "3"])
async def test_inconsistent_amounts_are_refused(
    sample_invoice: KSeFInvoice, version: str, update: dict[str, Any]
) -> None:
    generate = getattr(server, f"generate_fa{version}_invoice")
    with pytest.raises(DocumentGenerationError):
        await generate(_changed(sample_invoice, **update))


async def test_line_rate_must_match_tax_lines(sample_invoice: KSeFInvoice) -> None:
    line = sample_invoice.line_items[0].model_copy(update={"tax_rate": Decimal("8")})
    with pytest.raises(DocumentGenerationError):
        await _xml(_changed(sample_invoice, line_items=[line]))


# -- parties ------------------------------------------------------------------


async def test_polish_vat_id_is_written_as_nip(sample_invoice: KSeFInvoice) -> None:
    xml = await _xml(_changed(sample_invoice, buyer=_buyer(vat_id="PL5260250274")))
    assert _values(xml, "Podmiot2/DaneIdentyfikacyjne/NIP") == ["5260250274"]
    assert _values(xml, "BrakID") == []
    await _assert_valid(xml)


async def test_eu_vat_id_is_written(sample_invoice: KSeFInvoice) -> None:
    address = _ADDRESS.model_copy(update={"country_code": "DE"})
    buyer = _buyer(vat_id="DE123456789", address=address)
    xml = await _xml(_untaxed(sample_invoice, "K", buyer))
    assert _values(xml, "KodUE") == ["DE"]
    assert _values(xml, "NrVatUE") == ["123456789"]
    await _assert_valid(xml)


async def test_other_vat_id_is_written(sample_invoice: KSeFInvoice) -> None:
    address = _ADDRESS.model_copy(update={"country_code": "US"})
    buyer = _buyer(vat_id="US998877", address=address)
    xml = await _xml(_untaxed(sample_invoice, "O", buyer))
    assert _values(xml, "KodKraju").count("US") == 2
    assert _values(xml, "NrID") == ["US998877"]
    await _assert_valid(xml)


async def test_unreadable_vat_id_is_refused(sample_invoice: KSeFInvoice) -> None:
    with pytest.raises(DocumentGenerationError, match="prefix"):
        await _xml(_changed(sample_invoice, buyer=_buyer(vat_id="123456")))


async def test_whole_address_is_written(sample_invoice: KSeFInvoice) -> None:
    address = _ADDRESS.model_copy(update={"line_two": "lok. 5", "region": "mazowieckie"})
    xml = await _xml(_changed(sample_invoice, buyer=_buyer(nip="5260250274", address=address)))
    assert _values(xml, "Podmiot2/Adres/AdresL1") == ["ul. Testowa 1, lok. 5"]
    assert _values(xml, "Podmiot2/Adres/AdresL2") == ["00-916 Warszawa, mazowieckie"]
    await _assert_valid(xml)


# -- invoice types ------------------------------------------------------------


@pytest.mark.parametrize("code", ["381", "384", "386", "261", "999"])
@pytest.mark.parametrize("version", ["2", "3"])
async def test_other_types_are_not_written_as_sales(
    sample_invoice: KSeFInvoice, version: str, code: str
) -> None:
    generate = getattr(server, f"generate_fa{version}_invoice")
    with pytest.raises(DocumentGenerationError):
        await generate(_changed(sample_invoice, invoice_type_code=code))


async def test_credit_note_as_correction(sample_invoice: KSeFInvoice) -> None:
    options = {"rodzaj_faktury": "KOR", "correction": _CORRECTION}
    with pytest.raises(DocumentGenerationError, match="negative"):
        await _xml(_changed(sample_invoice, invoice_type_code="381"), **options)

    line = sample_invoice.line_items[0].model_copy(
        update={"quantity": Decimal("-10"), "line_net_amount": Decimal("-2000")}
    )
    tax = sample_invoice.tax_lines[0].model_copy(
        update={"taxable_amount": Decimal("-2000"), "tax_amount": Decimal("-460")}
    )
    credit = _changed(
        sample_invoice,
        invoice_type_code="381",
        line_items=[line],
        tax_lines=[tax],
        tax_inclusive_amount=Decimal("-2460"),
        amount_due=Decimal("-2460"),
    )
    xml = await _xml(credit, **options)
    assert _values(xml, "RodzajFaktury") == ["KOR"]
    assert _values(xml, "P_15") == ["-2460.00"]
    await _assert_valid(xml)


@pytest.mark.parametrize("rodzaj", ["ZAL", "ROZ", "KOR_ZAL", "KOR_ROZ"])
async def test_advance_types_are_refused(sample_invoice: KSeFInvoice, rodzaj: str) -> None:
    with pytest.raises(DocumentGenerationError, match="not supported"):
        await _xml(sample_invoice, rodzaj_faktury=rodzaj, correction=_CORRECTION)


async def test_line_limit_is_that_of_the_schema(sample_invoice: KSeFInvoice) -> None:
    lines = sample_invoice.line_items * 10_001
    with pytest.raises(DocumentGenerationError, match="10000"):
        await _xml(_changed(sample_invoice, line_items=lines))


# -- dates, currency, annotations ---------------------------------------------


async def test_delivery_date_and_period(sample_invoice: KSeFInvoice) -> None:
    xml = await _xml(_changed(sample_invoice, delivery_date=date(2024, 2, 20)))
    assert _values(xml, "P_6") == ["2024-02-20"]
    await _assert_valid(xml)

    period = {"billing_period_start": date(2024, 2, 1), "billing_period_end": date(2024, 2, 29)}
    invoice = _changed(sample_invoice, **period)
    for xml in (await _xml(invoice), await server.generate_fa2_invoice(invoice)):
        assert _values(xml, "OkresFa/P_6_Od") == ["2024-02-01"]
        assert _values(xml, "OkresFa/P_6_Do") == ["2024-02-29"]
    await _assert_valid(await _xml(invoice))
    fa2 = await server.validate_fa2_invoice(await server.generate_fa2_invoice(invoice))
    assert fa2.valid, fa2.errors

    with pytest.raises(DocumentGenerationError, match="not both"):
        await _xml(_changed(invoice, delivery_date=date(2024, 2, 20)))


async def test_foreign_currency_needs_vat_in_pln(sample_invoice: KSeFInvoice) -> None:
    invoice = _changed(sample_invoice, currency_code="EUR", split_payment=False)
    with pytest.raises(DocumentGenerationError, match="PLN"):
        await _xml(invoice)
    invoice = _changed(
        invoice,
        vat_accounting_currency_code="PLN",
        tax_total_in_accounting_currency=Decimal("1978.00"),
    )
    xml = await _xml(invoice)
    assert _values(xml, "P_14_1W") == ["1978.00"]
    await _assert_valid(xml)


async def test_annotations_follow_the_input(sample_invoice: KSeFInvoice) -> None:
    invoice = _changed(
        sample_invoice,
        cash_accounting=True,
        split_payment=True,
        triangular_simplified=True,
        invoice_type_code="389",
    )
    xml = await _xml(invoice)
    for field in ("P_16", "P_17", "P_18A", "P_23"):
        assert _values(xml, field) == ["1"], field
    await _assert_valid(xml)


async def test_split_payment_must_be_stated_above_threshold(sample_invoice: KSeFInvoice) -> None:
    line = sample_invoice.line_items[0].model_copy(update={"line_net_amount": Decimal("20000")})
    tax = sample_invoice.tax_lines[0].model_copy(
        update={"taxable_amount": Decimal("20000"), "tax_amount": Decimal("4600")}
    )
    invoice = _changed(
        sample_invoice,
        line_items=[line],
        tax_lines=[tax],
        tax_inclusive_amount=Decimal("24600"),
        amount_due=Decimal("24600"),
    )
    with pytest.raises(DocumentGenerationError, match="split_payment"):
        await _xml(invoice)
    assert _values(await _xml(_changed(invoice, split_payment=False)), "P_18A") == ["2"]


# -- third parties ------------------------------------------------------------


def test_role_has_no_default_and_one_identifier() -> None:
    with pytest.raises(ValueError, match="role_code or role_description"):
        KSeFPodmiot3(nip="5260250274", name="X")
    with pytest.raises(ValueError, match="exactly one of nip"):
        KSeFPodmiot3(name="X", role_code="1")


@pytest.mark.parametrize(
    "fields",
    [
        {"nip": "5260250274", "role_code": "1"},
        {"no_tax_id": True, "role_code": "2"},
        {"eu_vat_country": "DE", "eu_vat_id": "123456789", "role_code": "4"},
        {"other_country": "US", "other_id": "998877", "role_description": "Doradca"},
        {"id_wew": "5260250274-12345", "role_code": "8"},
    ],
)
async def test_third_party_is_schema_valid(
    sample_invoice: KSeFInvoice, fields: dict[str, Any]
) -> None:
    entry = KSeFPodmiot3(name="Trzeci", **fields)
    await _assert_valid(await _xml(sample_invoice, podmiot3_entries=[entry]))


async def test_jst_needs_the_recipient_entry(sample_invoice: KSeFInvoice) -> None:
    with pytest.raises(DocumentGenerationError, match="role_code=8"):
        await _xml(sample_invoice, buyer_jst=True)
    entry = KSeFPodmiot3(name="Szkola", nip="5260250274", role_code="8")
    xml = await _xml(sample_invoice, buyer_jst=True, podmiot3_entries=[entry])
    assert _values(xml, "JST") == ["1"]


async def test_authorised_party_is_schema_valid(sample_invoice: KSeFInvoice) -> None:
    party = KSeFPodmiotUpowazniony(
        nip="5260250274", name="Komornik", address=_ADDRESS, role_code="2"
    )
    xml = await _xml(sample_invoice, podmiot_upowazniony=party)
    assert _values(xml, "RolaPU") == ["2"]
    await _assert_valid(xml)


# -- reader -------------------------------------------------------------------


async def test_fa3_is_read(sample_invoice: KSeFInvoice) -> None:
    data = await server.parse_fa3_invoice(await _xml(sample_invoice))
    assert data["invoice"]["number"] == "FV/2024/001"
    assert data["invoice"]["gross_total"] == "2460.00"
    assert data["invoice"]["note"] == "Termin płatności: 14 dni"
    assert data["header"]["created_at"]
    assert data["seller"]["address"]["line_two"] == "00-916 Warszawa"
    assert len(data["lines"]) == 1


async def test_fa2_reader_refuses_fa3(sample_invoice: KSeFInvoice) -> None:
    xml = await _xml(sample_invoice)
    with pytest.raises(Exception, match="parse_fa3_invoice"):
        await server.parse_fa2_invoice(xml)


# -- search, Peppol, addresses of the service ---------------------------------


def _pages(total: int, truncated: bool = False) -> AsyncMock:
    async def page(payload: Any, *, page_offset: int = 0, page_size: int = 250) -> dict[str, Any]:
        records = list(range(total))[page_offset * page_size : (page_offset + 1) * page_size]
        return {
            "invoices": [{"ksefNumber": str(n)} for n in records],
            "hasMore": (page_offset + 1) * page_size < total,
            "isTruncated": truncated,
        }

    return AsyncMock(side_effect=page)


@pytest.mark.parametrize(
    ("total", "truncated", "count", "has_more", "next_offset"),
    [
        (600, False, 600, False, None),
        (2600, False, 2000, True, 8),
        (600, True, 250, True, None),
    ],
)
async def test_search_reads_all_pages(
    total: int, truncated: bool, count: int, has_more: bool, next_offset: int | None
) -> None:
    manager = KSeFLifecycleManager(KSeFSettings(session_token="t"))
    with patch.object(manager._client, "query_invoices", _pages(total, truncated)):
        result = await manager.search_documents(KSeFSearchCriteria())
    assert len(result["invoices"]) == count
    assert result["has_more"] is has_more
    assert result["is_truncated"] is truncated
    assert result["next_page_offset"] == next_offset


async def test_peppol_keeps_the_eu_vat_number(sample_invoice: KSeFInvoice) -> None:
    address = _ADDRESS.model_copy(update={"country_code": "DE"})
    buyer = KSeFParty(name="Firma", eu_vat_country="DE", eu_vat_id="123456789", address=address)
    profile = sample_invoice.profile
    xml = await server.generate_peppol_invoice(_changed(sample_invoice, buyer=buyer))
    assert "DE123456789" in xml
    assert sample_invoice.profile == profile


async def test_peppol_needs_addresses(sample_invoice: KSeFInvoice) -> None:
    buyer = KSeFParty(name="Firma", nip="5260250274")
    with pytest.raises(DocumentGenerationError, match="postal address"):
        await server.generate_peppol_invoice(_changed(sample_invoice, buyer=buyer))


def test_test_environment_address_is_the_documented_one() -> None:
    settings = KSeFSettings(environment=KSeFEnvironment.TEST)
    assert settings.base_url == "https://api-test.ksef.mf.gov.pl/v2"


@pytest.mark.parametrize("version", ["2", "3"])
async def test_fa_invoice_with_pln_vat_and_buyer_without_identifier(
    sample_invoice: KSeFInvoice, version: str
) -> None:
    invoice = _changed(
        sample_invoice,
        buyer=_buyer(),
        currency_code="EUR",
        split_payment=False,
        vat_accounting_currency_code="PLN",
        tax_total_in_accounting_currency=Decimal("1978.00"),
        delivery_date=date(2024, 2, 20),
    )
    xml = await getattr(server, f"generate_fa{version}_invoice")(invoice)
    assert _values(xml, "BrakID") == ["1"]
    result = await getattr(server, f"validate_fa{version}_invoice")(xml)
    assert result.valid, result.errors
