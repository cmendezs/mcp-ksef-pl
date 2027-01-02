"""Which tax identifier of a party goes into a KSeF XML invoice."""

import re
from typing import NamedTuple

from mcp_einvoicing_core import DocumentGenerationError

from .models import KSeFParty

# TKodyKrajowUE of the FA schemas, without PL.
EU_VAT_PREFIXES = frozenset(
    "AT BE BG CY CZ DE DK EE EL ES FI FR HR HU IE IT LT LU LV MT NL PT RO SE SI SK XI".split()
)
_EU_ADDRESS_COUNTRIES = EU_VAT_PREFIXES - {"EL", "XI"} | {"GR", "PL"}


class TaxId(NamedTuple):
    """kind is "NIP", "EU" (EU VAT number) or "OTHER" (identifier of another country)."""

    kind: str
    country: str
    number: str


def _compact(value: str) -> str:
    return re.sub(r"[\s.\-]", "", value).upper()


def _vat_prefix(country: str) -> str:
    return "EL" if country.upper() == "GR" else country.upper()


def party_tax_id(party: KSeFParty) -> TaxId | None:
    """Return the identifier from nip, eu_vat_country/eu_vat_id or vat_id, or None.

    Raises:
        DocumentGenerationError: If an identifier is given but its kind cannot be determined.
    """
    if party.nip:
        return TaxId("NIP", "PL", _compact(party.nip))
    country = party.address.country_code.upper() if party.address else ""
    if party.eu_vat_country or party.eu_vat_id:
        if not (party.eu_vat_country and party.eu_vat_id):
            raise DocumentGenerationError(
                f"{party.name}: give both eu_vat_country and eu_vat_id, or neither."
            )
        prefix = _vat_prefix(party.eu_vat_country)
        number = party.eu_vat_id.strip()
        if party.vat_id and _compact(party.vat_id) not in (
            _compact(number),
            prefix + _compact(number),
        ):
            raise DocumentGenerationError(
                f"{party.name}: vat_id and eu_vat_country/eu_vat_id disagree."
            )
        if prefix == "PL":
            return TaxId("NIP", "PL", _compact(number).removeprefix("PL"))
        return TaxId("EU" if prefix in EU_VAT_PREFIXES else "OTHER", prefix, number)
    if not party.vat_id:
        return None
    value = _compact(party.vat_id)
    if re.fullmatch(r"PL\d{10}", value) or (country == "PL" and re.fullmatch(r"\d{10}", value)):
        return TaxId("NIP", "PL", value[-10:])
    if value[:2] in EU_VAT_PREFIXES and len(value) > 2:
        return TaxId("EU", value[:2], value[2:])
    if not country or country in _EU_ADDRESS_COUNTRIES:
        raise DocumentGenerationError(
            f"{party.name}: vat_id {party.vat_id!r} has no country prefix that identifies it; "
            "write it with its EU VAT prefix, or give nip."
        )
    return TaxId("OTHER", country, party.vat_id.strip())
