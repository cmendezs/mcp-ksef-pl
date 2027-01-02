"""XML generators for Polish KSeF electronic invoice formats.

FA(2) — legacy format (KSeF v1)
  Schema namespace: http://crd.gov.pl/wzor/2023/06/29/12648/
  Schema version:   FA (2) / wariant 2
  XSD reference:    src/mcp_ksef_pl/schemas/schemat_FA(2)_v1-0E.xsd

FA(3) — current format required by KSeF API v2
  Schema namespace: http://crd.gov.pl/wzor/2025/06/25/13775/
  Schema version:   FA (3) / wariant 3
  XSD reference:    src/mcp_ksef_pl/schemas/schemat_FA(3)_v1-0E.xsd

FA(3) structural differences from FA(2) that are implemented here:
  - New XML namespace
  - KodFormularza kodSystemowy="FA (3)", WariantFormularza=3
  - DataWytworzeniaFa (corrected spelling; FA(2) generator has typo DataWytworzenieFa)
  - Podmiot2 (buyer) gains two mandatory flags: <JST>2</JST> and <GV>2</GV>
  - Optional note goes in <Stopka><Informacje><StopkaFaktury>, not inside <Fa>

The following were previously (incorrectly) documented as FA(3)-only additions.
Verified via lxml against both bundled XSDs: FA(2)'s TAdres, Adnotacje, and Fa
content models are identical to FA(3)'s on these points, so both generators
share the same helpers (_adres_block, _adnotacje, _*_wiersz_lines):
  - TAdres uses only KodKraju + AdresL1 + optional AdresL2 + optional GLN; no
    KodPocztowy/Miejscowosc/Wojewodztwo in either format
  - Adnotacje includes mandatory sub-elements: Zwolnienie, NoweSrodkiTransportu, PMarzy
  - RodzajFaktury [1..1] is mandatory directly after Adnotacje in <Fa>
  - FaWiersz items are direct children of <Fa> in both formats; neither uses a
    <FaWiersze> wrapper
"""

import datetime as _dt
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

from mcp_einvoicing_core import (
    BaseDocumentGenerator,
    DocumentGenerationError,
    format_amount,
)
from mcp_einvoicing_core.en16931 import EN16931LineItem
from mcp_einvoicing_core.xml_utils import format_quantity, sanitize_xml_text
from mcp_einvoicing_core.xml_utils import xml_escape as _raw_xml_escape

from .identifiers import TaxId, party_tax_id
from .models import (
    KSeFAttachment,
    KSeFCorrectionRef,
    KSeFFA3Options,
    KSeFInvoice,
    KSeFParty,
    KSeFPodmiot3,
    KSeFPodmiotUpowazniony,
)

_NS = "http://crd.gov.pl/wzor/2023/06/29/12648/"
_NS3 = "http://crd.gov.pl/wzor/2025/06/25/13775/"
_SYSTEM_INFO = "mcp-ksef-pl/0.12.2"

_MAX_LINES = 10_000  # FaWiersz maxOccurs in the FA(2) and FA(3) schemas
_SPLIT_PAYMENT_THRESHOLD = Decimal("15000")  # PLN, see the P_18A schema documentation

# UNCL1001 codes of BT-3 that are written as an ordinary invoice
_INVOICE_CODES = frozenset({"380", "389", "82", "393", "751", "INVOICE"})
_CREDIT_NOTE_CODES = frozenset({"81", "83", "381", "396", "532"})
_CORRECTION_CODES = _CREDIT_NOTE_CODES | {"383", "384"}


class _VatBand(NamedTuple):
    """Where a VAT category goes: P_13_x total, P_14_x tax total, P_12 rate codes."""

    net_field: str
    vat_field: str | None
    fa2_code: str
    fa3_code: str


# In the order of the FA schemas, which is the same in FA(2) and FA(3). P_13_4 (taxi
# flat rate), P_13_5 (OSS, division XII chapter 6a) and P_13_11 (margin scheme) have no
# EN 16931 category and are not supported.
_VAT_STANDARD: dict[Decimal, _VatBand] = {
    Decimal("23"): _VatBand("P_13_1", "P_14_1", "23", "23"),
    Decimal("8"): _VatBand("P_13_2", "P_14_2", "8", "8"),
    Decimal("5"): _VatBand("P_13_3", "P_14_3", "5", "5"),
}
_VAT_ZERO_DOMESTIC = _VatBand("P_13_6_1", None, "0", "0 KR")
_VAT_ZERO_INTRA_EU = _VatBand("P_13_6_2", None, "0", "0 WDT")
_VAT_ZERO_EXPORT = _VatBand("P_13_6_3", None, "0", "0 EX")
_VAT_EXEMPT = _VatBand("P_13_7", None, "zw", "zw")
_VAT_OUTSIDE_SCOPE = _VatBand("P_13_8", None, "np", "np I")
_VAT_EU_SERVICES = _VatBand("P_13_9", None, "np", "np II")
_VAT_REVERSE_CHARGE = _VatBand("P_13_10", None, "oo", "oo")

_VAT_BANDS: tuple[_VatBand, ...] = (
    *_VAT_STANDARD.values(),
    _VAT_ZERO_DOMESTIC,
    _VAT_ZERO_INTRA_EU,
    _VAT_ZERO_EXPORT,
    _VAT_EXEMPT,
    _VAT_OUTSIDE_SCOPE,
    _VAT_EU_SERVICES,
    _VAT_REVERSE_CHARGE,
)

# UNCL5305 categories without Polish VAT; AE depends on the buyer, see _vat_band
_VAT_UNTAXED: dict[str, _VatBand] = {
    "Z": _VAT_ZERO_DOMESTIC,
    "K": _VAT_ZERO_INTRA_EU,
    "G": _VAT_ZERO_EXPORT,
    "E": _VAT_EXEMPT,
    "O": _VAT_OUTSIDE_SCOPE,
}

_EXEMPTION_FIELD = {"act": "P_19A", "directive": "P_19B", "other": "P_19C"}

# fractionDigits of the line field types, identical in the FA(2) and FA(3) XSDs
_QUANTITY_DECIMALS = 6  # TIlosci (P_8B)
_UNIT_PRICE_DECIMALS = 8  # TKwotowy2 (P_9A)
_DISCOUNT_DECIMALS = 8  # TKwotowy2 (P_10)


def _d(value: Decimal) -> str:
    """Round to 2 dp and format as string."""
    return format_amount(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _line_decimal(value: Decimal, max_decimals: int, *, line_id: str, name: str, tag: str) -> str:
    """Format a line quantity or unit price without losing precision.

    Raises:
        DocumentGenerationError: If the value has more significant decimals than
            the XSD type of ``tag`` allows. Rounding here would silently change
            a legally binding invoice value.
    """
    formatted = format_quantity(value, max_decimals=max_decimals, min_decimals=2)
    if Decimal(formatted) != value:
        raise DocumentGenerationError(
            f"line {line_id}: {name} has more than the {max_decimals} decimal places "
            f"the KSeF schema allows for {tag}; round it before generating the invoice."
        )
    return formatted


def _unit_price(line: EN16931LineItem) -> str:
    """Format P_9A, the net price of one unit.

    The FA schemas have no counterpart to the EN 16931 price base quantity
    (BT-149), so a price given per N units is divided by N.
    """
    base = line.unit_price_base_quantity
    if base <= 0:
        raise DocumentGenerationError(
            f"line {line.line_id}: unit_price_base_quantity {base} must be greater than zero."
        )
    name = f"unit_price {line.unit_price}"
    if base != 1:
        name += f" / unit_price_base_quantity {base}"
    return _line_decimal(
        line.unit_price / base,
        _UNIT_PRICE_DECIMALS,
        line_id=line.line_id,
        name=name,
        tag="P_9A",
    )


def _line_discount(line: EN16931LineItem) -> str | None:
    """Format P_10, the total of the line allowances (BG-27), or None if there is none.

    P_10 holds the discounts that are not already part of the net unit price.
    The FA schemas have no line field for a charge (BG-28), so one is refused
    rather than dropped or offset against the discounts.
    """
    if any(item.is_charge and item.amount for item in line.line_allowances):
        raise DocumentGenerationError(
            f"line {line.line_id}: the KSeF schema has no field for a line charge; "
            "include it in unit_price or invoice it as a separate line."
        )
    total = sum((item.amount for item in line.line_allowances), Decimal("0"))
    if not total:
        return None
    return _line_decimal(
        total,
        _DISCOUNT_DECIMALS,
        line_id=line.line_id,
        name=f"line_allowances total {total}",
        tag="P_10",
    )


def _refuse_document_allowances(invoice: KSeFInvoice) -> None:
    """Refuse document-level allowances (BG-20) and charges (BG-21).

    They are part of the VAT base, so P_13_x and P_15 already include them. The
    only document-level counterpart in the FA schemas, <Rozliczenie>, adjusts
    the amount due after P_15 and would count them twice.
    """
    items = [item for item in invoice.allowances_charges if item.amount]
    if invoice.allowances_total or any(not item.is_charge for item in items):
        raise DocumentGenerationError(
            "the KSeF schema has no field for a document-level allowance; spread it over the "
            "lines as line_allowances and reduce each line_net_amount."
        )
    if invoice.charges_total or any(item.is_charge for item in items):
        raise DocumentGenerationError(
            "the KSeF schema has no field for a document-level charge; "
            "invoice it as a separate line."
        )


def _escape(text: str) -> str:
    """xml_escape() with the KSeF discouraged-character policy applied first (PL-DISC-1).

    KSeF API v2.4.0+ (PRD-live since 2026-07-16) rejects an otherwise
    schema-valid document containing a W3C XML 1.0 Appendix C "discouraged"
    code point; xml_escape() alone does not filter these. Reject rather than
    strip, so a discouraged character in a seller/buyer/line-item field
    surfaces as a generation failure instead of silently mutating a
    legally-binding invoice value.
    """
    return _raw_xml_escape(sanitize_xml_text(text))


def _vat_band(category: str, rate: Decimal, buyer: KSeFParty) -> _VatBand:
    """Map a UNCL5305 VAT category and rate to the matching FA fields and codes.

    Reverse charge (AE) covers two cases that the schemas keep apart: a domestic
    one ("oo"), and services supplied to a taxable person in another EU country
    (art. 100(1)(4) of the VAT act, "np II"). The buyer identifier decides.
    """
    category = category.upper()
    if category == "S":
        if rate not in _VAT_STANDARD:
            raise DocumentGenerationError(
                f"Unknown standard-category VAT rate {rate} (category 'S'); expected 23, 8 or 5. "
                "Use category Z, K or G for a 0% rate."
            )
        return _VAT_STANDARD[rate]
    if category != "AE" and category not in _VAT_UNTAXED:
        raise DocumentGenerationError(
            f"VAT category {category!r} is not supported; expected S, Z, K, G, E, O or AE."
        )
    if rate:
        raise DocumentGenerationError(
            f"VAT category {category!r} has rate {rate}, but it must be 0."
        )
    if category != "AE":
        return _VAT_UNTAXED[category]
    tax_id = party_tax_id(buyer)
    if tax_id and tax_id.kind == "NIP":
        return _VAT_REVERSE_CHARGE
    if tax_id and tax_id.kind == "EU":
        return _VAT_EU_SERVICES
    raise DocumentGenerationError(
        "reverse charge (VAT category AE) needs a buyer NIP (domestic) or EU VAT number "
        "(services to another EU country); use category O for a buyer outside the EU."
    )


def _address_lines(party: KSeFParty) -> tuple[str, str] | None:
    """Return (AdresL1, AdresL2) from the whole postal address, or None if it is empty.

    TAdres has no elements for the city or the postcode, so they go into AdresL2.
    """
    a = party.address
    if a is None:
        return None
    street = ", ".join(p.strip() for p in (a.line_one, a.line_two or "") if p.strip())
    place = " ".join(p.strip() for p in (a.postcode, a.city) if p.strip())
    place = ", ".join(p for p in (place, (a.region or "").strip()) if p)
    if not street:
        street, place = place, ""
    if not street:
        return None
    if max(len(street), len(place)) > 512:
        raise DocumentGenerationError(f"{party.name}: an address line exceeds 512 characters.")
    return street, place


def _adres_block(party: KSeFParty) -> str:
    """Build a TAdres block (KodKraju + AdresL1 + optional AdresL2 and GLN)."""
    address_lines = _address_lines(party)
    if address_lines is None or party.address is None:
        return ""
    street, place = address_lines
    lines = [
        "<Adres>",
        f"  <KodKraju>{_escape(party.address.country_code.upper())}</KodKraju>",
        f"  <AdresL1>{_escape(street)}</AdresL1>",
    ]
    if place:
        lines.append(f"  <AdresL2>{_escape(place)}</AdresL2>")
    if party.gln:
        lines.append(f"  <GLN>{_escape(str(party.gln))}</GLN>")
    lines.append("</Adres>")
    return "\n".join(lines)


def _identifier_lines(tax_id: TaxId | None) -> list[str]:
    """Return the identifier choice of DaneIdentyfikacyjne; BrakID only without identifier."""
    if tax_id is None:
        return ["<BrakID>1</BrakID>"]
    if tax_id.kind == "NIP":
        return [f"<NIP>{_escape(tax_id.number)}</NIP>"]
    if tax_id.kind == "EU":
        return [
            f"<KodUE>{_escape(tax_id.country)}</KodUE>",
            f"<NrVatUE>{_escape(tax_id.number)}</NrVatUE>",
        ]
    return [
        f"<KodKraju>{_escape(tax_id.country)}</KodKraju>",
        f"<NrID>{_escape(tax_id.number)}</NrID>",
    ]


def _entity_block(tag: str, id_lines: list[str], name: str, tail: list[str]) -> str:
    lines = [f"<{tag}>", "  <DaneIdentyfikacyjne>"]
    lines += [f"    {il}" for il in id_lines]
    lines.append(f"    <Nazwa>{_escape(name)}</Nazwa>")
    lines.append("  </DaneIdentyfikacyjne>")
    for block in tail:
        lines += [f"  {line}" for line in block.splitlines()]
    lines.append(f"</{tag}>")
    return "\n".join(lines)


def _seller_block(seller: KSeFParty) -> str:
    """Build <Podmiot1>, which allows only a NIP and a name and needs an address."""
    tax_id = party_tax_id(seller)
    if tax_id is None or tax_id.kind != "NIP":
        raise DocumentGenerationError("the seller needs a Polish NIP.")
    eu = f"{seller.eu_vat_country or ''}{seller.eu_vat_id or ''}".upper()
    if eu and eu not in (tax_id.number, f"PL{tax_id.number}", f"PLPL{tax_id.number}"):
        raise DocumentGenerationError(
            "the KSeF schema has no field for another VAT number of the seller; "
            "remove eu_vat_country and eu_vat_id."
        )
    adres = _adres_block(seller)
    if not adres:
        raise DocumentGenerationError("the seller needs a postal address.")
    return _entity_block("Podmiot1", _identifier_lines(tax_id), seller.name, [adres])


def _buyer_block(buyer: KSeFParty, extra: list[str]) -> str:
    """Build <Podmiot2>; `extra` are the FA(3) JST and GV flags."""
    adres = _adres_block(buyer)
    tail = ([adres] if adres else []) + extra
    return _entity_block("Podmiot2", _identifier_lines(party_tax_id(buyer)), buyer.name, tail)


def _totals_by_band(invoice: KSeFInvoice) -> dict[_VatBand, tuple[Decimal, Decimal]]:
    totals: dict[_VatBand, tuple[Decimal, Decimal]] = {}
    for tax in invoice.tax_lines:
        band = _vat_band(tax.category, tax.rate, invoice.buyer)
        if band.vat_field is None and tax.tax_amount:
            raise DocumentGenerationError(
                f"VAT category {tax.category.upper()!r} has a tax amount of {tax.tax_amount}, "
                "but it must be 0."
            )
        net, vat = totals.get(band, (Decimal("0"), Decimal("0")))
        totals[band] = (net + tax.taxable_amount, vat + tax.tax_amount)
    return totals


def _check_totals(invoice: KSeFInvoice) -> None:
    """Refuse amounts that the XML cannot state, or that contradict each other.

    One grosz of rounding difference is accepted per line (at least two).
    """
    cent = Decimal("0.01")
    if invoice.prepaid_amount or invoice.rounding_amount:
        raise DocumentGenerationError(
            "prepaid_amount and rounding_amount are not supported: P_15 would not show them."
        )
    if abs(invoice.amount_due - invoice.tax_inclusive_amount) >= cent:
        raise DocumentGenerationError(
            f"amount_due {invoice.amount_due} differs from tax_inclusive_amount "
            f"{invoice.tax_inclusive_amount}; partial payments are not supported."
        )
    if not invoice.tax_lines:
        if invoice.line_items or invoice.tax_inclusive_amount:
            raise DocumentGenerationError(
                "tax_lines are required: P_13_x, P_14_x and P_15 are computed from them."
            )
        return

    totals = _totals_by_band(invoice)
    line_net: dict[_VatBand, list[Decimal]] = {}
    for line in invoice.line_items:
        band = _vat_band(line.tax_category, line.tax_rate, invoice.buyer)
        line_net.setdefault(band, []).append(line.line_net_amount)
    if invoice.line_items:
        for band in {*totals, *line_net}:
            amounts = line_net.get(band, [])
            net = totals.get(band, (Decimal("0"), Decimal("0")))[0]
            if abs(sum(amounts, Decimal("0")) - net) > cent * max(len(amounts), 2):
                raise DocumentGenerationError(
                    f"{band.net_field}: the lines total {sum(amounts, Decimal('0'))} but the "
                    f"tax lines give {net}."
                )
    for tax in invoice.tax_lines:
        band = _vat_band(tax.category, tax.rate, invoice.buyer)
        expected = tax.taxable_amount * tax.rate / 100
        if abs(tax.tax_amount - expected) > cent * max(len(line_net.get(band, [])), 2):
            raise DocumentGenerationError(
                f"tax amount {tax.tax_amount} does not match {tax.rate}% of {tax.taxable_amount}."
            )
    gross = sum((net + vat for net, vat in totals.values()), Decimal("0"))
    if abs(gross - invoice.tax_inclusive_amount) > cent * max(len(invoice.tax_lines), 2):
        raise DocumentGenerationError(
            f"the tax lines total {gross} but tax_inclusive_amount is "
            f"{invoice.tax_inclusive_amount}."
        )


def _vat_fields(invoice: KSeFInvoice) -> str:
    """Render the P_13_x / P_14_x totals in schema order, followed by P_15.

    P_14_xW is the tax in PLN of a foreign currency invoice. The invoice holds one
    PLN tax total, so it can be placed only when a single rate is taxed.
    """
    totals = _totals_by_band(invoice)
    pln_vat: Decimal | None = None
    taxed = [band for band, (_, vat) in totals.items() if vat]
    if invoice.currency_code.upper() != "PLN" and taxed:
        pln_vat = invoice.tax_total_in_accounting_currency
        if len(taxed) != 1 or pln_vat is None or invoice.vat_accounting_currency_code != "PLN":
            raise DocumentGenerationError(
                "a taxed invoice in a foreign currency needs the VAT in PLN: set "
                "vat_accounting_currency_code='PLN' and tax_total_in_accounting_currency. "
                "Only one taxed rate per invoice is supported."
            )

    fields: list[str] = []
    for band in _VAT_BANDS:
        if band not in totals:
            continue
        net, vat = totals[band]
        fields.append(f"<{band.net_field}>{_d(net)}</{band.net_field}>")
        if band.vat_field:
            fields.append(f"<{band.vat_field}>{_d(vat)}</{band.vat_field}>")
            if pln_vat is not None and band in taxed:
                fields.append(f"<{band.vat_field}W>{_d(pln_vat)}</{band.vat_field}W>")
    gross = sum((net + vat for net, vat in totals.values()), Decimal("0"))
    fields.append(f"<P_15>{_d(gross)}</P_15>")
    return "\n".join(fields)


def _supply_dates(invoice: KSeFInvoice) -> str:
    """Return P_6 or OkresFa, which the schema allows only one of, or an empty string."""
    start, end = invoice.billing_period_start, invoice.billing_period_end
    if bool(start) != bool(end):
        raise DocumentGenerationError("give both billing_period_start and billing_period_end.")
    if start and invoice.delivery_date:
        raise DocumentGenerationError(
            "give delivery_date or the billing period, not both: the schema allows one."
        )
    if start:
        return f"<OkresFa><P_6_Od>{start}</P_6_Od><P_6_Do>{end}</P_6_Do></OkresFa>"
    if invoice.delivery_date and invoice.delivery_date != invoice.invoice_date:
        return f"<P_6>{invoice.delivery_date}</P_6>"
    return ""


def _fa2_platnosc_block(invoice: KSeFInvoice) -> str:
    """Build an optional <Platnosc> block for FA(2) when IBAN or due_date is present.

    XSD <Platnosc> sequence (verified against schemat_FA(2)_v1-0E.xsd): it is a
    direct sibling of <FaWiersz>, positioned after the invoice lines (Zaplacono-choice
    not emitted here), TerminPlatnosci, FormaPlatnosci-choice, RachunekBankowy,
    RachunekBankowyFaktora, Skonto — identical shape to FA(3)'s <Platnosc>
    (see _fa3_platnosc_block), minus the FA(3)-only LinkDoPlatnosci/IPKSeF elements,
    which do not exist in the FA(2) schema. TerminPlatnosci only contains
    Termin/TerminOpis — FormaPlatnosci is a sibling element after TerminPlatnosci,
    not nested inside it. FormaPlatnosci=6 (przelew bankowy) is the standard
    default for B2B invoices.

    PL-PAY-1: previously this invoice-level due_date was (mis)emitted as a raw
    <P_6> field with an unwrapped <RachunekBankowy> spliced in before
    <RodzajFaktury>. <P_6> does exist in the schema, but it means "date of
    supply/service completion", not "payment due date" — due_date belongs in
    <Platnosc>/<TerminPlatnosci> instead.
    """
    pm = invoice.payment_means
    has_iban = pm and pm.iban
    has_due_date = invoice.due_date is not None
    if not has_iban and not has_due_date:
        return ""

    parts = ["<Platnosc>"]
    if has_due_date:
        parts.append(
            f"  <TerminPlatnosci>\n"
            f"    <Termin>{_escape(str(invoice.due_date))}</Termin>\n"
            f"  </TerminPlatnosci>"
        )
    parts.append("  <FormaPlatnosci>6</FormaPlatnosci>")
    if has_iban:
        parts.append(
            f"  <RachunekBankowy>\n    <NrRB>{_escape(pm.iban)}</NrRB>\n  </RachunekBankowy>"
        )
    parts.append("</Platnosc>")
    return "\n".join(parts)


class FA2Generator(BaseDocumentGenerator[KSeFInvoice]):
    """Generates KSeF FA(2) XML invoices from KSeFInvoice instances."""

    def get_format_name(self) -> str:
        return "FA(2)"

    def get_country_code(self) -> str:
        return "PL"

    def get_namespace(self) -> str:
        return _NS

    async def generate(self, invoice: KSeFInvoice) -> str:
        code = invoice.invoice_type_code.upper()
        if code not in _INVOICE_CODES:
            raise DocumentGenerationError(
                f"FA(2) generation supports ordinary invoices only, not type {code!r}. "
                "For a credit note or a correction use generate_fa3_invoice with "
                "rodzaj_faktury='KOR'."
            )
        if len(invoice.line_items) > _MAX_LINES:
            raise DocumentGenerationError(f"the schema allows {_MAX_LINES} invoice lines.")
        try:
            _refuse_document_allowances(invoice)
            _check_totals(invoice)
            now_utc = _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            vat_fields = _vat_fields(invoice)
            platnosc = _fa2_platnosc_block(invoice)

            parts: list[str] = [
                '<?xml version="1.0" encoding="UTF-8"?>',
                f'<Faktura xmlns="{_NS}"',
                '         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">',
                "  <Naglowek>",
                '    <KodFormularza kodSystemowy="FA (2)" wersjaSchemy="1-0E">FA</KodFormularza>',
                "    <WariantFormularza>2</WariantFormularza>",
                f"    <DataWytworzeniaFa>{now_utc}</DataWytworzeniaFa>",
                f"    <SystemInfo>{_escape(_SYSTEM_INFO)}</SystemInfo>",
                "  </Naglowek>",
                f"  {_seller_block(invoice.seller)}",
                f"  {_buyer_block(invoice.buyer, [])}",
                "  <Fa>",
                f"    <KodWaluty>{_escape(invoice.currency_code)}</KodWaluty>",
                f"    <P_1>{_escape(str(invoice.invoice_date))}</P_1>",
                f"    <P_2>{_escape(invoice.invoice_number)}</P_2>",
            ]
            if dates := _supply_dates(invoice):
                parts.append(f"    {dates}")
            for vl in vat_fields.splitlines():
                parts.append(f"    {vl}")
            for al in _adnotacje(invoice).splitlines():
                parts.append(f"    {al}")
            parts.append("    <RodzajFaktury>VAT</RodzajFaktury>")
            if invoice.line_items:
                for wl in _wiersz_lines(invoice, fa3=False).splitlines():
                    parts.append(f"    {wl}")
            if platnosc:
                for pl in platnosc.splitlines():
                    parts.append(f"    {pl}")
            parts.append("  </Fa>")
            if invoice.note:
                parts += [
                    "  <Stopka>",
                    "    <Informacje>",
                    f"      <StopkaFaktury>{_escape(invoice.note)}</StopkaFaktury>",
                    "    </Informacje>",
                    "  </Stopka>",
                ]
            parts.append("</Faktura>")
            return "\n".join(parts) + "\n"
        except Exception as exc:
            raise DocumentGenerationError(f"FA(2) generation failed: {exc}") from exc


# ---------------------------------------------------------------------------
# FA(3) helpers
# ---------------------------------------------------------------------------


def _zwolnienie(invoice: KSeFInvoice, categories: set[str]) -> str:
    """Return the content of <Zwolnienie>: the legal basis of an exemption, or P_19N."""
    if "E" not in categories:
        return "    <P_19N>1</P_19N>\n"
    reasons = dict.fromkeys(
        tax.exemption_reason.strip()
        for tax in invoice.tax_lines
        if tax.category.upper() == "E" and tax.exemption_reason and tax.exemption_reason.strip()
    )
    if not reasons:
        raise DocumentGenerationError(
            "exempt sales (VAT category E) need the legal basis of the exemption in "
            "exemption_reason of the matching tax line."
        )
    field = _EXEMPTION_FIELD[invoice.exemption_legal_basis]
    return f"    <P_19>1</P_19>\n    <{field}>{_escape('; '.join(reasons))}</{field}>\n"


def _adnotacje(invoice: KSeFInvoice) -> str:
    """Return the mandatory <Adnotacje> block.

    P_16 (cash accounting), P_17 (self-billing, also type 389), P_18A (split
    payment) and P_23 (simplified triangular supply) follow the invoice fields.
    P_18 is 1 when the buyer accounts for the VAT (category AE), and <Zwolnienie>
    names the legal basis of exempt sales (category E). Fixed to "no":
      NoweSrodkiTransp.       → P_22N=1 (no new means of transport)
      PMarzy                  → P_PMarzyN=1 (no margin scheme)
    """
    categories = {tax.category.upper() for tax in invoice.tax_lines}
    categories |= {line.tax_category.upper() for line in invoice.line_items}
    p_18 = "1" if "AE" in categories else "2"
    taxed = any(tax.tax_amount for tax in invoice.tax_lines)
    above = invoice.currency_code.upper() != "PLN" or (
        abs(invoice.tax_inclusive_amount) > _SPLIT_PAYMENT_THRESHOLD
    )
    if invoice.split_payment is None and taxed and above:
        raise DocumentGenerationError(
            "set split_payment to true or false: above PLN 15,000 the split payment "
            "annotation (P_18A) is mandatory for the goods and services of annex 15, "
            "which this package cannot determine."
        )
    self_billing = invoice.self_billing or invoice.invoice_type_code == "389"

    def flag(value: bool | None) -> str:
        return "1" if value else "2"

    return (
        "<Adnotacje>\n"
        f"  <P_16>{flag(invoice.cash_accounting)}</P_16>\n"
        f"  <P_17>{flag(self_billing)}</P_17>\n"
        f"  <P_18>{p_18}</P_18>\n"
        f"  <P_18A>{flag(invoice.split_payment)}</P_18A>\n"
        "  <Zwolnienie>\n"
        f"{_zwolnienie(invoice, categories)}"
        "  </Zwolnienie>\n"
        "  <NoweSrodkiTransportu>\n"
        "    <P_22N>1</P_22N>\n"
        "  </NoweSrodkiTransportu>\n"
        f"  <P_23>{flag(invoice.triangular_simplified)}</P_23>\n"
        "  <PMarzy>\n"
        "    <P_PMarzyN>1</P_PMarzyN>\n"
        "  </PMarzy>\n"
        "</Adnotacje>"
    )


def _wiersz_lines(invoice: KSeFInvoice, *, fa3: bool) -> str:
    """Return repeated <FaWiersz> elements (no wrapper in FA(3))."""
    rows: list[str] = []
    for line in invoice.line_items:
        band = _vat_band(line.tax_category, line.tax_rate, invoice.buyer)
        rate_code = band.fa3_code if fa3 else band.fa2_code
        quantity = _line_decimal(
            line.quantity,
            _QUANTITY_DECIMALS,
            line_id=line.line_id,
            name=f"quantity {line.quantity}",
            tag="P_8B",
        )
        unit_price = _unit_price(line)
        discount = _line_discount(line)
        row_lines = [
            "<FaWiersz>",
            f"  <NrWierszaFa>{_escape(line.line_id)}</NrWierszaFa>",
            f"  <P_7>{_escape(line.name)}</P_7>",
            f"  <P_8A>{_escape(line.unit_code or 'szt')}</P_8A>",
            f"  <P_8B>{quantity}</P_8B>",
            f"  <P_9A>{unit_price}</P_9A>",
        ]
        if discount:
            row_lines.append(f"  <P_10>{discount}</P_10>")
        row_lines += [
            f"  <P_11>{_d(line.line_net_amount)}</P_11>",
            f"  <P_12>{rate_code}</P_12>",
        ]
        row_lines.append("</FaWiersz>")
        rows.append("\n".join(row_lines))
    return "\n".join(rows)


def _fa3_podmiot3_block(entries: list[KSeFPodmiot3]) -> str:
    """Build one <Podmiot3> block per additional party entry."""
    parts: list[str] = []
    for p3 in entries:
        if p3.nip:
            id_lines = _identifier_lines(TaxId("NIP", "PL", p3.nip))
        elif p3.id_wew:
            id_lines = [f"<IDWew>{_escape(p3.id_wew)}</IDWew>"]
        elif p3.eu_vat_id and p3.eu_vat_country:
            id_lines = _identifier_lines(TaxId("EU", p3.eu_vat_country.upper(), p3.eu_vat_id))
        elif p3.other_id:
            id_lines = [f"<NrID>{_escape(p3.other_id)}</NrID>"]
            if p3.other_country:
                id_lines.insert(0, f"<KodKraju>{_escape(p3.other_country.upper())}</KodKraju>")
        else:
            id_lines = _identifier_lines(None)
        if p3.role_code:
            role = f"<Rola>{_escape(p3.role_code)}</Rola>"
        else:
            description = _escape(p3.role_description or "")
            role = f"<RolaInna>1</RolaInna>\n<OpisRoli>{description}</OpisRoli>"
        parts.append(_entity_block("Podmiot3", id_lines, p3.name, [role]))
    return "\n".join(parts)


def _fa3_podmiot_upowazniony_block(pu: KSeFPodmiotUpowazniony) -> str:
    """Build the <PodmiotUpowazniony> block."""
    adres = _adres_block(KSeFParty(name=pu.name, address=pu.address))
    if not adres:
        raise DocumentGenerationError("the authorised party needs a postal address.")
    return _entity_block(
        "PodmiotUpowazniony",
        _identifier_lines(TaxId("NIP", "PL", pu.nip)),
        pu.name,
        [adres, f"<RolaPU>{pu.role_code}</RolaPU>"],
    )


def _fa3_blok_danych(block: KSeFAttachment) -> str:
    """Build one <BlokDanych> element (ZNaglowek, MetaDane, Tekst, Tabela)."""
    lines: list[str] = ["<BlokDanych>"]
    if block.z_naglowek:
        lines.append(f"  <ZNaglowek>{_escape(block.z_naglowek)}</ZNaglowek>")
    for key, value in block.metadata:
        lines.append(
            f"  <MetaDane>\n"
            f"    <ZKlucz>{_escape(key)}</ZKlucz>\n"
            f"    <ZWartosc>{_escape(value)}</ZWartosc>\n"
            f"  </MetaDane>"
        )
    if block.text_paragraphs:
        lines.append("  <Tekst>")
        for paragraph in block.text_paragraphs:
            lines.append(f"    <Akapit>{_escape(paragraph)}</Akapit>")
        lines.append("  </Tekst>")
    lines.append("</BlokDanych>")
    return "\n".join(lines)


def _fa3_zalacznik_block(attachments: list[KSeFAttachment]) -> str:
    """Build a single <Zalacznik> element wrapping N <BlokDanych> children."""
    lines: list[str] = ["<Zalacznik>"]
    for block in attachments:
        for bl in _fa3_blok_danych(block).splitlines():
            lines.append(f"  {bl}")
    lines.append("</Zalacznik>")
    return "\n".join(lines)


def _fa3_correction_block(ref: KSeFCorrectionRef) -> str:
    """Build the <DaneFaKorygowanej> correction reference block.

    Verified against schemat_FA(3)_v1-0E.xsd: DataWystFaKorygowanej and
    NrFaKorygowanej are always emitted, followed by a choice of either
    (NrKSeF marker + NrKSeFFaKorygowanej value) or NrKSeFN (standalone marker).
    """
    lines: list[str] = [
        "<DaneFaKorygowanej>",
        f"  <DataWystFaKorygowanej>{_escape(str(ref.data_wyst))}</DataWystFaKorygowanej>",
        f"  <NrFaKorygowanej>{_escape(ref.nr_fa_korygowanej)}</NrFaKorygowanej>",
    ]
    if ref.numer_ksef:
        lines.append("  <NrKSeF>1</NrKSeF>")
        lines.append(
            f"  <NrKSeFFaKorygowanej>{_escape(ref.nr_ksef_fa_korygowanej)}</NrKSeFFaKorygowanej>"
        )
    else:
        lines.append("  <NrKSeFN>1</NrKSeFN>")
    lines.append("</DaneFaKorygowanej>")
    return "\n".join(lines)


def _fa3_platnosc_block(
    invoice: KSeFInvoice,
    ipksef: str = "",
    link_do_platnosci: str = "",
) -> str:
    """Build an optional <Platnosc> block when IBAN, due_date, or KSeF payment IDs are present.

    XSD <Platnosc> sequence (verified against schemat_FA(3)_v1-0E.xsd):
      Zaplacono-choice (not emitted here), TerminPlatnosci, FormaPlatnosci-choice,
      RachunekBankowy, RachunekBankowyFaktora, Skonto, LinkDoPlatnosci, IPKSeF.
    TerminPlatnosci only contains Termin/TerminOpis — FormaPlatnosci is a sibling
    element after TerminPlatnosci, not nested inside it.
    FormaPlatnosci=6 (przelew bankowy) is the standard default for B2B invoices.
    ipksef and link_do_platnosci are the KSeF-specific payment identifiers (PL-2.2).
    """
    pm = invoice.payment_means
    has_iban = pm and pm.iban
    has_due_date = invoice.due_date is not None
    if not has_iban and not has_due_date and not ipksef and not link_do_platnosci:
        return ""

    parts = ["<Platnosc>"]
    if has_due_date:
        parts.append(
            f"  <TerminPlatnosci>\n"
            f"    <Termin>{_escape(str(invoice.due_date))}</Termin>\n"
            f"  </TerminPlatnosci>"
        )
    parts.append("  <FormaPlatnosci>6</FormaPlatnosci>")
    if has_iban:
        parts.append(
            f"  <RachunekBankowy>\n    <NrRB>{_escape(pm.iban)}</NrRB>\n  </RachunekBankowy>"
        )
    if link_do_platnosci:
        parts.append(f"  <LinkDoPlatnosci>{_escape(link_do_platnosci)}</LinkDoPlatnosci>")
    if ipksef:
        parts.append(f"  <IPKSeF>{_escape(ipksef)}</IPKSeF>")
    parts.append("</Platnosc>")
    return "\n".join(parts)


def _check_invoice_type(invoice: KSeFInvoice, rodzaj: str, opts: KSeFFA3Options) -> None:
    """Refuse a type (BT-3) or options that would be written as something else."""
    code = invoice.invoice_type_code.upper()
    if rodzaj not in ("VAT", "UPR", "KOR"):
        raise DocumentGenerationError(
            f"rodzaj_faktury={rodzaj} is not supported: advance and settlement invoices "
            "need order and advance data that this package does not write yet."
        )
    if rodzaj == "KOR" and not opts.correction:
        raise DocumentGenerationError(
            "rodzaj_faktury=KOR requires a correction reference "
            "(opts.correction must be set with the original invoice's numer_ksef)."
        )
    if opts.correction and rodzaj != "KOR":
        raise DocumentGenerationError("a correction reference needs rodzaj_faktury='KOR'.")
    if code in _CORRECTION_CODES:
        if rodzaj != "KOR" or opts.correction is None:
            raise DocumentGenerationError(
                f"invoice type {code} is a correction: set rodzaj_faktury='KOR' and "
                "the correction reference, and give the differences as amounts."
            )
        if code in _CREDIT_NOTE_CODES and invoice.tax_inclusive_amount > 0:
            raise DocumentGenerationError(
                "a KSeF correction states the difference: give the amounts of a credit "
                "note as negative values."
            )
        reference = invoice.preceding_invoice_reference
        if reference and reference != opts.correction.nr_fa_korygowanej:
            raise DocumentGenerationError(
                "preceding_invoice_reference differs from correction.nr_fa_korygowanej."
            )
    elif code not in _INVOICE_CODES:
        raise DocumentGenerationError(f"invoice type {code!r} is not supported.")
    for wanted, role, flag in ((opts.buyer_jst, "8", "JST"), (opts.buyer_vat_group, "10", "GV")):
        if wanted and not any(p.role_code == role for p in opts.podmiot3_entries or []):
            raise DocumentGenerationError(f"{flag}=1 needs a Podmiot3 entry with role_code={role}.")


# ---------------------------------------------------------------------------
# FA(3) generator
# ---------------------------------------------------------------------------


class FA3Generator(BaseDocumentGenerator[KSeFInvoice]):
    """Generates KSeF FA(3) XML invoices for use with KSeF API v2.

    FA(3) is required for all new invoice submissions via KSeF API v2 online
    or batch sessions.  FA(2) is not accepted for new submissions.

    Schema: http://crd.gov.pl/wzor/2025/06/25/13775/
    XSD:    src/mcp_ksef_pl/schemas/schemat_FA(3)_v1-0E.xsd (bundled in the wheel;
            loaded via importlib.resources by FA3Validator)
    """

    def get_format_name(self) -> str:
        return "FA(3)"

    def get_country_code(self) -> str:
        return "PL"

    def get_namespace(self) -> str:
        return _NS3

    async def generate(  # noqa: C901
        self,
        invoice: KSeFInvoice,
        *,
        options: KSeFFA3Options | None = None,
    ) -> str:
        """Generate a KSeF-compliant FA(3) XML invoice.

        Args:
            invoice: Structured invoice data (KSeFInvoice).  seller.nip must be a
                     Polish NIP (10 digits).  buyer.nip may be a Polish NIP, or
                     eu_vat_country/eu_vat_id for EU cross-border, or neither (BrakID).
            options: Optional FA(3) extensions — correction reference, payment
                     identifiers, attachments, additional parties (PL-2.2/2.3/2.4/4.1).

        Returns:
            UTF-8 FA(3) XML string ready to be passed to submit_invoice_to_ksef.
        """
        opts = options or KSeFFA3Options()

        if len(invoice.line_items) > _MAX_LINES:
            raise DocumentGenerationError(
                f"Invoice has {len(invoice.line_items)} lines; the schema allows {_MAX_LINES}."
            )
        rodzaj = opts.rodzaj_faktury.upper()
        _check_invoice_type(invoice, rodzaj, opts)

        try:
            _refuse_document_allowances(invoice)
            _check_totals(invoice)
            now_utc = _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            vat_fields = _vat_fields(invoice)
            platnosc = _fa3_platnosc_block(
                invoice,
                ipksef=opts.ipksef,
                link_do_platnosci=opts.link_do_platnosci,
            )

            flags = [
                f"<JST>{1 if opts.buyer_jst else 2}</JST>",
                f"<GV>{1 if opts.buyer_vat_group else 2}</GV>",
            ]
            parts: list[str] = [
                '<?xml version="1.0" encoding="UTF-8"?>',
                f'<Faktura xmlns="{_NS3}">',
                # --- Naglowek ---
                "  <Naglowek>",
                '    <KodFormularza kodSystemowy="FA (3)" wersjaSchemy="1-0E">FA</KodFormularza>',
                "    <WariantFormularza>3</WariantFormularza>",
                f"    <DataWytworzeniaFa>{now_utc}</DataWytworzeniaFa>",
                f"    <SystemInfo>{_escape(_SYSTEM_INFO)}</SystemInfo>",
                "  </Naglowek>",
                # --- Podmiot1 (seller) ---
                f"  {_seller_block(invoice.seller).replace(chr(10), chr(10) + '  ')}",
                # --- Podmiot2 (buyer) ---
                f"  {_buyer_block(invoice.buyer, flags).replace(chr(10), chr(10) + '  ')}",
            ]

            # PL-2.4: Additional parties (Podmiot3, PodmiotUpowazniony)
            if opts.podmiot3_entries:
                for bl in _fa3_podmiot3_block(opts.podmiot3_entries).splitlines():
                    parts.append(f"  {bl}")
            if opts.podmiot_upowazniony:
                for bl in _fa3_podmiot_upowazniony_block(opts.podmiot_upowazniony).splitlines():
                    parts.append(f"  {bl}")

            parts += [
                # --- Fa ---
                "  <Fa>",
                f"    <KodWaluty>{_escape(invoice.currency_code)}</KodWaluty>",
                f"    <P_1>{_escape(str(invoice.invoice_date))}</P_1>",
                f"    <P_2>{_escape(invoice.invoice_number)}</P_2>",
            ]
            if dates := _supply_dates(invoice):
                parts.append(f"    {dates}")

            # VAT totals of the categories in use, then the mandatory total gross
            for vl in vat_fields.splitlines():
                parts.append(f"    {vl}")

            # Adnotacje (mandatory)
            for al in _adnotacje(invoice).splitlines():
                parts.append(f"    {al}")

            # RodzajFaktury (mandatory)
            parts.append(f"    <RodzajFaktury>{_escape(rodzaj)}</RodzajFaktury>")

            # PL-4.1: Correction reference block
            if opts.correction:
                for cl in _fa3_correction_block(opts.correction).splitlines():
                    parts.append(f"    {cl}")

            # Invoice lines (direct FaWiersz children, no wrapper)
            if invoice.line_items:
                for wl in _wiersz_lines(invoice, fa3=True).splitlines():
                    parts.append(f"    {wl}")

            # Payment block (optional)
            if platnosc:
                for pl in platnosc.splitlines():
                    parts.append(f"    {pl}")

            parts.append("  </Fa>")

            # Stopka — optional note (correct location per XSD)
            if invoice.note:
                parts += [
                    "  <Stopka>",
                    "    <Informacje>",
                    f"      <StopkaFaktury>{_escape(invoice.note)}</StopkaFaktury>",
                    "    </Informacje>",
                    "  </Stopka>",
                ]

            # PL-2.3: Attachments — <Zalacznik> is the last Faktura-level child,
            # a sibling of <Fa>/<Stopka> emitted after <Stopka> (confirmed via
            # lxml parse of schemat_FA(3)_v1-0E.xsd: Faktura sequence is
            # Naglowek, Podmiot1, Podmiot2, Podmiot3?, PodmiotUpowazniony?, Fa,
            # Stopka?, Zalacznik?).
            if opts.attachments:
                for zl in _fa3_zalacznik_block(opts.attachments).splitlines():
                    parts.append(f"  {zl}")

            parts.append("</Faktura>")
            return "\n".join(parts) + "\n"

        except DocumentGenerationError:
            raise
        except Exception as exc:
            raise DocumentGenerationError(f"FA(3) generation failed: {exc}") from exc
