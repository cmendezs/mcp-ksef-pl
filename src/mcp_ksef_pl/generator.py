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
_SYSTEM_INFO = "mcp-ksef-pl/0.12.1"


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
    eu_country = (buyer.eu_vat_country or "").upper()
    if buyer.nip or eu_country == "PL":
        return _VAT_REVERSE_CHARGE
    if eu_country and buyer.eu_vat_id:
        return _VAT_EU_SERVICES
    raise DocumentGenerationError(
        "reverse charge (VAT category AE) needs a buyer NIP (domestic) or EU VAT number "
        "(services to another EU country); use category O for a buyer outside the EU."
    )


def _party_block(party: KSeFParty, tag: str) -> str:
    """Render a Podmiot1 (seller) or Podmiot2 (buyer) XML block.

    TAdres in the FA(2) XSD (verified via lxml against schemat_FA(2)_v1-0E.xsd)
    contains only KodKraju, AdresL1, AdresL2, and GLN — the same restricted
    shape as FA(3)'s TAdres. KodPocztowy/Miejscowosc/Wojewodztwo are not valid
    FA(2) TAdres members either; use _adres_block for both formats.
    """
    nip = party.nip or ""

    id_block = f"<NIP>{_escape(nip)}</NIP>\n" if nip else ""
    if party.eu_vat_country and party.eu_vat_id:
        id_block += f"<KodUE>{_escape(party.eu_vat_country.upper())}</KodUE>\n"
        id_block += f"<NrVatUE>{_escape(party.eu_vat_id)}</NrVatUE>\n"
    id_block += f"<Nazwa>{_escape(party.name)}</Nazwa>\n"

    addr_block = _adres_block(party)
    if addr_block:
        addr_block += "\n"

    return (
        f"<{tag}>\n"
        f"  <DaneIdentyfikacyjne>\n"
        f"    {id_block.strip()}\n"
        f"  </DaneIdentyfikacyjne>\n"
        f"  {addr_block.strip()}\n"
        f"</{tag}>\n"
    )


def _vat_fields(invoice: KSeFInvoice) -> str:
    """Render the P_13_x / P_14_x totals in schema order, followed by P_15."""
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

    fields: list[str] = []
    for band in _VAT_BANDS:
        if band not in totals:
            continue
        net, vat = totals[band]
        fields.append(f"<{band.net_field}>{_d(net)}</{band.net_field}>")
        if band.vat_field:
            fields.append(f"<{band.vat_field}>{_d(vat)}</{band.vat_field}>")
    gross = sum((net + vat for net, vat in totals.values()), Decimal("0"))
    fields.append(f"<P_15>{_d(gross)}</P_15>")
    return "\n".join(fields)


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
        try:
            _refuse_document_allowances(invoice)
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
                f"  {_party_block(invoice.seller, 'Podmiot1').strip()}",
                f"  {_party_block(invoice.buyer, 'Podmiot2').strip()}",
                "  <Fa>",
                f"    <KodWaluty>{_escape(invoice.currency_code)}</KodWaluty>",
                f"    <P_1>{_escape(str(invoice.invoice_date))}</P_1>",
                f"    <P_2>{_escape(invoice.invoice_number)}</P_2>",
            ]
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


def _adres_block(party: KSeFParty) -> str:
    """Build a TAdres block (KodKraju + AdresL1 + optional AdresL2).

    TAdres in both FA(2) and FA(3) XSD contains only KodKraju, AdresL1, AdresL2,
    and GLN.  EN16931Address.line_one is already a composed single-line address.
    """
    if not party.address:
        return ""
    a = party.address

    lines = [
        "<Adres>",
        f"  <KodKraju>{_escape(a.country_code.upper())}</KodKraju>",
        f"  <AdresL1>{_escape(a.line_one)}</AdresL1>",
    ]
    if a.region:
        # AdresL2 is optional — use for region/province when present
        lines.append(f"  <AdresL2>{_escape(a.region)}</AdresL2>")
    if party.gln:
        lines.append(f"  <GLN>{_escape(str(party.gln))}</GLN>")
    lines.append("</Adres>")
    return "\n".join(lines)


def _fa3_seller_block(seller: KSeFParty) -> str:
    """Build <Podmiot1> for FA(3)."""
    nip = seller.nip or ""

    id_lines = []
    if nip:
        id_lines.append(f"<NIP>{_escape(nip)}</NIP>")
    if seller.eu_vat_country and seller.eu_vat_id:
        id_lines.append(f"<KodUE>{_escape(seller.eu_vat_country.upper())}</KodUE>")
        id_lines.append(f"<NrVatUE>{_escape(seller.eu_vat_id)}</NrVatUE>")
    id_lines.append(f"<Nazwa>{_escape(seller.name)}</Nazwa>")

    adres = _adres_block(seller)

    lines = ["<Podmiot1>", "  <DaneIdentyfikacyjne>"]
    for il in id_lines:
        lines.append(f"    {il}")
    lines.append("  </DaneIdentyfikacyjne>")
    if adres:
        for al in adres.splitlines():
            lines.append(f"  {al}")
    lines.append("</Podmiot1>")
    return "\n".join(lines)


def _fa3_buyer_block(buyer: KSeFParty) -> str:
    """Build <Podmiot2> for FA(3), including mandatory JST and GV flags.

    JST=2 means the invoice does not concern a subordinate local-government unit.
    GV=2  means the invoice does not concern a VAT-group member.
    Both default to 2 (not applicable) for standard B2B invoices.
    """
    nip = buyer.nip or ""

    id_lines: list[str] = []
    if nip:
        id_lines.append(f"<NIP>{_escape(nip)}</NIP>")
    elif buyer.eu_vat_country and buyer.eu_vat_id:
        id_lines.append(f"<KodUE>{_escape(buyer.eu_vat_country.upper())}</KodUE>")
        id_lines.append(f"<NrVatUE>{_escape(buyer.eu_vat_id)}</NrVatUE>")
    else:
        id_lines.append("<BrakID>1</BrakID>")
    id_lines.append(f"<Nazwa>{_escape(buyer.name)}</Nazwa>")

    adres = _adres_block(buyer)

    lines = ["<Podmiot2>", "  <DaneIdentyfikacyjne>"]
    for il in id_lines:
        lines.append(f"    {il}")
    lines.append("  </DaneIdentyfikacyjne>")
    if adres:
        for al in adres.splitlines():
            lines.append(f"  {al}")
    lines.append("  <JST>2</JST>")
    lines.append("  <GV>2</GV>")
    lines.append("</Podmiot2>")
    return "\n".join(lines)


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

    P_18 is 1 when the buyer accounts for the VAT (category AE), and <Zwolnienie>
    names the legal basis of exempt sales (category E). The other annotations
    default to 'not applicable':
      P_16, P_17, P_18A, P_23 → 2 (not applicable for this invoice)
      NoweSrodkiTransp.       → P_22N=1 (no new means of transport)
      PMarzy                  → P_PMarzyN=1 (no margin scheme)
    """
    categories = {tax.category.upper() for tax in invoice.tax_lines}
    categories |= {line.tax_category.upper() for line in invoice.line_items}
    p_18 = "1" if "AE" in categories else "2"
    return (
        "<Adnotacje>\n"
        "  <P_16>2</P_16>\n"
        "  <P_17>2</P_17>\n"
        f"  <P_18>{p_18}</P_18>\n"
        "  <P_18A>2</P_18A>\n"
        "  <Zwolnienie>\n"
        f"{_zwolnienie(invoice, categories)}"
        "  </Zwolnienie>\n"
        "  <NoweSrodkiTransportu>\n"
        "    <P_22N>1</P_22N>\n"
        "  </NoweSrodkiTransportu>\n"
        "  <P_23>2</P_23>\n"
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
        lines = ["<Podmiot3>", "  <DaneIdentyfikacyjne>"]
        if p3.nip:
            lines.append(f"    <NIP>{_escape(p3.nip)}</NIP>")
        lines.append(f"    <Nazwa>{_escape(p3.name)}</Nazwa>")
        lines.append("  </DaneIdentyfikacyjne>")
        lines.append(f"  <Rola>{_escape(p3.role_code)}</Rola>")
        if p3.role_description:
            lines.append(f"  <OpisRoli>{_escape(p3.role_description)}</OpisRoli>")
        lines.append("</Podmiot3>")
        parts.append("\n".join(lines))
    return "\n".join(parts)


def _fa3_podmiot_upowazniony_block(pu: KSeFPodmiotUpowazniony) -> str:
    """Build the <PodmiotUpowazniony> block."""
    return (
        "<PodmiotUpowazniony>\n"
        "  <DaneIdentyfikacyjne>\n"
        f"    <NIP>{_escape(pu.nip)}</NIP>\n"
        f"    <Nazwa>{_escape(pu.name)}</Nazwa>\n"
        "  </DaneIdentyfikacyjne>\n"
        "</PodmiotUpowazniony>"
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

        # PL-4.1: 50,000-line limit for collective correction invoices.
        if len(invoice.line_items) > 50_000:
            raise DocumentGenerationError(
                f"Invoice has {len(invoice.line_items)} lines; KSeF imposes a 50,000-line limit."
            )

        # PL-4.1: Correction invoices require a KSeF reference.
        rodzaj = opts.rodzaj_faktury.upper()
        if rodzaj in ("KOR", "KOR_ZAL", "KOR_ROZ") and not opts.correction:
            raise DocumentGenerationError(
                f"rodzaj_faktury={rodzaj} requires a correction reference "
                "(opts.correction must be set with the original invoice's numer_ksef)."
            )

        try:
            _refuse_document_allowances(invoice)
            now_utc = _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            vat_fields = _vat_fields(invoice)
            platnosc = _fa3_platnosc_block(
                invoice,
                ipksef=opts.ipksef,
                link_do_platnosci=opts.link_do_platnosci,
            )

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
                f"  {_fa3_seller_block(invoice.seller).replace(chr(10), chr(10) + '  ').strip()}",
                # --- Podmiot2 (buyer) ---
                f"  {_fa3_buyer_block(invoice.buyer).replace(chr(10), chr(10) + '  ').strip()}",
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
