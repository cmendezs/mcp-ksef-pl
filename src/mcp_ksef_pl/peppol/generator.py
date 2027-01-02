"""Peppol BIS Billing 3.0 / EN 16931 UBL 2.1 invoice generator for Poland.

Uses KSeFPeppolUBLSerializer, which resolves the VAT number of a party from its
vat_id, nip or EU VAT fields.
"""

from mcp_einvoicing_core import BaseDocumentGenerator, DocumentGenerationError

from mcp_ksef_pl.models import KSeFInvoice
from mcp_ksef_pl.peppol.serializer import KSeFPeppolUBLSerializer

_PEPPOL_BIS3_CUSTOMIZATION_ID = (
    "urn:cen.eu:en16931:2017#compliant#urn:fdc:peppol.eu:2017:poacc:billing:3.0"
)
_PEPPOL_BIS3_PROFILE_ID = "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0"


class PeppolUBLGenerator(BaseDocumentGenerator[KSeFInvoice]):
    """Generates Peppol BIS Billing 3.0 UBL 2.1 invoices (EN 16931)."""

    def get_format_name(self) -> str:
        return "Peppol-BIS-3.0-UBL"

    def get_country_code(self) -> str:
        return "PL"

    async def generate(self, invoice: KSeFInvoice) -> str:
        for role, party in (("seller", invoice.seller), ("buyer", invoice.buyer)):
            if party.address is None:
                raise DocumentGenerationError(
                    f"Peppol UBL generation failed: the {role} needs a postal address "
                    "with its country code."
                )
        try:
            prepared = invoice.model_copy(
                update={
                    "profile": _PEPPOL_BIS3_CUSTOMIZATION_ID,
                    "business_process": _PEPPOL_BIS3_PROFILE_ID,
                }
            )
            return KSeFPeppolUBLSerializer().serialize(prepared).decode("utf-8")
        except DocumentGenerationError:
            raise
        except Exception as exc:
            raise DocumentGenerationError(f"Peppol UBL generation failed: {exc}") from exc
