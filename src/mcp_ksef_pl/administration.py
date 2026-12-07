"""KSeF API v2 administration: token limits, internal identifiers and KSeF certificates.

Request shapes follow the KSeF API 2.11.0 OpenAPI specification
(``specs/ksef-api-v2.11.0-test-openapi.json``). All calls use the AccessToken supplied by
the caller. Certificate enrollment requires a token obtained with a signature (XAdES)
authentication; a token obtained with a KSeF system token is refused by the platform.

Private keys never reach this package: the caller builds and signs the CSR.
"""

from __future__ import annotations

import base64
import binascii
import re
from enum import StrEnum
from typing import Any

from cryptography import x509
from cryptography.x509.oid import NameOID
from mcp_einvoicing_core import PlatformError
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from .config import KSeFSettings
from .lifecycle import KSeFClient
from .party_validator import validate_nip

_INTERNAL_ID_PATTERN = r"^[1-9]((\d[1-9])|([1-9]\d))\d{7}-\d{5}$"
_SERIAL_PATTERN = r"^[0-9A-F]{16}$"
_REFERENCE_PATTERN = r"^[0-9A-Za-z-]{36}$"

# Context restriction carried in the CSR organizationalUnitName as "{prefix}-{identifier}".
_CONTEXT_PATTERNS = {
    "nip": r"^[1-9]((\d[1-9])|([1-9]\d))\d{7}$",
    "internalid": _INTERNAL_ID_PATTERN,
    "peppolid": r"^P[A-Z]{2}[0-9]{6}$",
}


class CertificateType(StrEnum):
    AUTHENTICATION = "Authentication"
    OFFLINE = "Offline"


class CertificateStatus(StrEnum):
    ACTIVE = "Active"
    BLOCKED = "Blocked"
    REVOKED = "Revoked"
    EXPIRED = "Expired"


class ContextIdentifierType(StrEnum):
    NIP = "Nip"
    INTERNAL_ID = "InternalId"
    PEPPOL_ID = "PeppolId"


class _Request(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    def payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)


class CreateInternalIdRequest(_Request):
    id: str = Field(..., pattern=_INTERNAL_ID_PATTERN)
    name: str = Field(..., min_length=1, max_length=256)


class RenameInternalIdRequest(_Request):
    name: str = Field(..., min_length=1, max_length=256)


class QueryInternalIdsRequest(_Request):
    id: str | None = None
    name: str | None = None


class EnrollCertificateRequest(_Request):
    certificate_name: str = Field(
        ...,
        min_length=5,
        max_length=100,
        pattern=r"^[a-zA-Z0-9_\- ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]+$",
    )
    certificate_type: CertificateType
    csr: str = Field(..., min_length=1, description="PKCS#10 CSR, DER, Base64")
    valid_from: str | None = None


class RetrieveCertificatesRequest(_Request):
    certificate_serial_numbers: list[str] = Field(..., min_length=1, max_length=10)

    def payload(self) -> dict[str, Any]:
        for serial in self.certificate_serial_numbers:
            if not re.fullmatch(_SERIAL_PATTERN, serial):
                raise ValueError(
                    f"Invalid certificate serial number {serial!r}: expected 16 hex characters."
                )
        return super().payload()


class QueryCertificatesRequest(_Request):
    certificate_serial_number: str | None = Field(None, pattern=_SERIAL_PATTERN)
    name: str | None = None
    type: CertificateType | None = None
    status: CertificateStatus | None = None
    expires_after: str | None = None
    context_identifier_type: ContextIdentifierType | None = None
    context_identifier_value: str | None = None


def csr_context_restriction(csr_b64: str, certificate_type: CertificateType) -> str | None:
    """Return the context restriction declared in a CSR, or ``None`` when unrestricted.

    Applies the stateless rules of ``POST /certificates/enrollments``: at most one
    ``organizationalUnitName`` attribute, no multi-valued RDN, the value is
    ``nip-``, ``internalid-`` or ``peppolid-`` followed by a matching identifier, and an
    ``Offline`` certificate cannot be restricted to ``peppolid``. The NIP check digit is
    verified for ``nip``; the internal identifier check digit is left to the platform.

    Raises:
        ValueError: If the CSR cannot be read or breaks one of these rules.
    """
    try:
        csr = x509.load_der_x509_csr(base64.b64decode(csr_b64, validate=True))
        subject = csr.subject
    except (binascii.Error, ValueError) as exc:
        raise ValueError("csr must be a Base64-encoded DER PKCS#10 request.") from exc

    if any(len(rdn) > 1 for rdn in subject.rdns):
        raise ValueError("The CSR must not contain a multi-valued RDN.")
    units = subject.get_attributes_for_oid(NameOID.ORGANIZATIONAL_UNIT_NAME)
    if not units:
        return None
    if len(units) > 1:
        raise ValueError("The CSR may contain at most one organizationalUnitName (OU).")

    prefix, _, identifier = str(units[0].value).partition("-")
    prefix = prefix.lower()
    pattern = _CONTEXT_PATTERNS.get(prefix)
    if pattern is None or not re.fullmatch(pattern, identifier):
        raise ValueError(
            f"Invalid context restriction {units[0].value!r} (KSeF error 25016): expected "
            "nip-<NIP>, internalid-<internal id> or peppolid-<Peppol provider id>."
        )
    if prefix == "nip" and not validate_nip(identifier):
        raise ValueError(f"Invalid NIP check digit in context restriction {identifier!r}.")
    if prefix == "peppolid" and certificate_type is CertificateType.OFFLINE:
        raise ValueError("An Offline certificate cannot be restricted to a peppolid context.")
    return f"{prefix}-{identifier}"


def _path_value(value: str, pattern: str, label: str) -> str:
    """Return *value* if it matches *pattern*, so it is safe to place in a URL path."""
    if not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid {label}: {value!r}.")
    return value


class KSeFAdminClient(KSeFClient):
    """KSeF API v2 administration endpoints."""

    def __init__(self, settings: KSeFSettings, session_token: str = "") -> None:
        super().__init__(settings)
        if session_token:
            self.update_access_token(session_token)
        if not self._static_token:
            raise PlatformError(
                status_code=401,
                message=(
                    "No KSeF AccessToken provided. Obtain one via the KSeF v2 auth flow and "
                    "pass it as KSEF_SESSION_TOKEN or session_token."
                ),
            )

    async def _json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        response = await self._request(method, path, **kwargs)
        return response.json()  # type: ignore[no-any-return]

    async def get_token_limits(self) -> dict[str, Any]:
        """GET /tokens/limits."""
        return await self._json("GET", "/tokens/limits")

    async def create_internal_id(self, request: CreateInternalIdRequest) -> None:
        """POST /internal-ids (204)."""
        await self._request("POST", "/internal-ids", json=request.payload())

    async def rename_internal_id(self, internal_id: str, request: RenameInternalIdRequest) -> None:
        """POST /internal-ids/{internalId} (204)."""
        safe_id = _path_value(internal_id, _INTERNAL_ID_PATTERN, "internal identifier")
        await self._request("POST", f"/internal-ids/{safe_id}", json=request.payload())

    async def query_internal_ids(
        self,
        request: QueryInternalIdsRequest,
        page_size: int = 10,
        continuation_token: str = "",
    ) -> dict[str, Any]:
        """POST /internal-ids/query. Paged with the ``x-continuation-token`` header."""
        headers = {"x-continuation-token": continuation_token} if continuation_token else None
        return await self._json(
            "POST",
            "/internal-ids/query",
            params={"pageSize": page_size},
            json=request.payload(),
            headers=headers,
        )

    async def get_enrollment_data(
        self,
        context_identifier_type: ContextIdentifierType | None = None,
        context_identifier_value: str = "",
    ) -> dict[str, Any]:
        """GET /certificates/enrollments/data."""
        params: dict[str, str] = {}
        if context_identifier_type is not None:
            params["contextIdentifierType"] = str(context_identifier_type)
        if context_identifier_value:
            params["contextIdentifierValue"] = context_identifier_value
        return await self._json("GET", "/certificates/enrollments/data", params=params or None)

    async def enroll_certificate(self, request: EnrollCertificateRequest) -> dict[str, Any]:
        """POST /certificates/enrollments (202)."""
        return await self._json("POST", "/certificates/enrollments", json=request.payload())

    async def get_enrollment_status(self, reference_number: str) -> dict[str, Any]:
        """GET /certificates/enrollments/{referenceNumber}."""
        safe_ref = _path_value(reference_number, _REFERENCE_PATTERN, "reference number")
        return await self._json("GET", f"/certificates/enrollments/{safe_ref}")

    async def retrieve_certificates(self, request: RetrieveCertificatesRequest) -> dict[str, Any]:
        """POST /certificates/retrieve."""
        return await self._json("POST", "/certificates/retrieve", json=request.payload())

    async def query_certificates(
        self,
        request: QueryCertificatesRequest,
        page_size: int = 10,
        page_offset: int = 0,
    ) -> dict[str, Any]:
        """POST /certificates/query."""
        return await self._json(
            "POST",
            "/certificates/query",
            params={"pageSize": page_size, "pageOffset": page_offset},
            json=request.payload(),
        )
