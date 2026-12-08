"""MCP tools for KSeF token limits, internal identifiers and KSeF certificates."""

from __future__ import annotations

from typing import Any

from mcp_einvoicing_core import mark_untrusted_fields
from mcp_einvoicing_core.base_server import assert_not_read_only
from mcp_einvoicing_core.confirmation import ConfirmationGate

from .administration import (
    CertificateStatus,
    CertificateType,
    ContextIdentifierType,
    CreateInternalIdRequest,
    EnrollCertificateRequest,
    KSeFAdminClient,
    QueryCertificatesRequest,
    QueryInternalIdsRequest,
    RenameInternalIdRequest,
    RetrieveCertificatesRequest,
    csr_context_restriction,
)
from .config import KSeFSettings


def _client(session_token: str) -> KSeFAdminClient:
    return KSeFAdminClient(KSeFSettings(), session_token)


def _confirm(
    action: str, summary: str, confirmation_token: str, arguments: dict[str, Any]
) -> tuple[ConfirmationGate, str | None, dict[str, Any] | None]:
    """Return the gate, the token, and the pending response when confirmation is still needed.

    The token is bound to the action, the KSeF environment and *arguments*, which holds
    every tool argument that changes the request. session_token is left out: a refreshed
    token sends the same request.
    """
    gate = ConfirmationGate.get_default()
    token: str | None = confirmation_token or None
    payload = {"environment": KSeFSettings().environment, **arguments}
    if not gate.is_confirmed(token, action=action, payload=payload):
        pending = gate.pending_response(
            action=action, summary=summary, token=token, payload=payload
        )
        return gate, token, pending
    return gate, token, None


def _mark_items(result: dict[str, Any], key: str, fields: set[str]) -> dict[str, Any]:
    items = [mark_untrusted_fields(item, fields) for item in result.get(key, [])]
    return {**result, key: items}


async def get_ksef_token_limits(session_token: str = "") -> dict[str, Any]:
    """Get the KSeF token limit of the current context and how many tokens can still be created.

    Requires the CredentialsManage or CredentialsRead permission.

    Returns {'limit': int, 'remaining': int}.
    """
    return await _client(session_token).get_token_limits()


async def create_ksef_internal_id(
    internal_id: str,
    name: str,
    session_token: str = "",
    confirmation_token: str = "",
) -> dict[str, Any]:
    """Create an internal unit identifier (InternalId) in the NIP context.

    CHANGES DATA AT THE TAX AUTHORITY. HUMAN-IN-THE-LOOP: call without
    confirmation_token first, show the summary to the user, then call again with it.
    Requires the Owner or SubunitManage permission.

    Parameters
    ----------
    internal_id: "{NIP}-{5 digits}", for example "5265877635-12345".
    name:        Unit name, 1 to 256 characters.
    """
    assert_not_read_only("KSEF_READ_ONLY")
    request = CreateInternalIdRequest(id=internal_id, name=name)
    gate, token, pending = _confirm(
        "create_ksef_internal_id",
        f"Create the KSeF internal identifier {internal_id} named {name!r}.",
        confirmation_token,
        {"internal_id": internal_id, "name": name},
    )
    if pending is not None:
        return pending
    await _client(session_token).create_internal_id(request)
    gate.consume(token)
    return {"status": "created", "internal_id": internal_id}


async def rename_ksef_internal_id(
    internal_id: str,
    name: str,
    session_token: str = "",
    confirmation_token: str = "",
) -> dict[str, Any]:
    """Rename the unit behind an internal identifier (InternalId).

    CHANGES DATA AT THE TAX AUTHORITY. HUMAN-IN-THE-LOOP: call without
    confirmation_token first, show the summary to the user, then call again with it.
    Requires the Owner or SubunitManage permission.
    """
    assert_not_read_only("KSEF_READ_ONLY")
    request = RenameInternalIdRequest(name=name)
    gate, token, pending = _confirm(
        "rename_ksef_internal_id",
        f"Rename the KSeF internal identifier {internal_id} to {name!r}.",
        confirmation_token,
        {"internal_id": internal_id, "name": name},
    )
    if pending is not None:
        return pending
    await _client(session_token).rename_internal_id(internal_id, request)
    gate.consume(token)
    return {"status": "renamed", "internal_id": internal_id}


async def search_ksef_internal_ids(
    internal_id: str | None = None,
    name: str | None = None,
    page_size: int = 10,
    continuation_token: str = "",
    session_token: str = "",
) -> dict[str, Any]:
    """List internal unit identifiers of the NIP context, optionally filtered.

    page_size is 10 to 100. When the result has a non-empty 'continuationToken', pass it
    as continuation_token to read the next page. Requires the Owner or SubunitManage
    permission.
    """
    result = await _client(session_token).query_internal_ids(
        QueryInternalIdsRequest(id=internal_id, name=name),
        page_size=page_size,
        continuation_token=continuation_token,
    )
    return _mark_items(result, "internalIds", {"name"})


async def get_ksef_certificate_enrollment_data(
    context_identifier_type: ContextIdentifierType | None = None,
    context_identifier_value: str = "",
    session_token: str = "",
) -> dict[str, Any]:
    """Get the identification data that a KSeF certificate request (CSR) must contain.

    Use the returned DN attributes unchanged. The AccessToken must come from a signature
    (XAdES) authentication; a KSeF system token is refused.
    context_identifier_type is "Nip", "InternalId" or "PeppolId".
    """
    return await _client(session_token).get_enrollment_data(
        context_identifier_type, context_identifier_value
    )


async def request_ksef_certificate(
    certificate_name: str,
    certificate_type: CertificateType,
    csr: str,
    valid_from: str | None = None,
    session_token: str = "",
    confirmation_token: str = "",
) -> dict[str, Any]:
    """Submit a KSeF certificate request. The caller builds and signs the CSR.

    CHANGES DATA AT THE TAX AUTHORITY. HUMAN-IN-THE-LOOP: call without
    confirmation_token first, show the summary to the user, then call again with it.
    Never pass a private key to this tool.

    To restrict the certificate to one context, add a single organizationalUnitName (OU)
    attribute to the CSR: "nip-<NIP>", "internalid-<internal id>" or "peppolid-<id>".
    Without OU the certificate is unrestricted. The restriction is available on
    production from 2027-01-01.

    Parameters
    ----------
    certificate_name: 5 to 100 characters.
    certificate_type: "Authentication" or "Offline".
    csr:              PKCS#10 request, DER, Base64 (RSA 2048 or EC P-256).
    valid_from:       Optional ISO-8601 start of validity.

    Returns {'referenceNumber', 'timestamp'}; follow with
    get_ksef_certificate_enrollment_status.
    """
    assert_not_read_only("KSEF_READ_ONLY")
    request = EnrollCertificateRequest(
        certificate_name=certificate_name,
        certificate_type=certificate_type,
        csr=csr,
        valid_from=valid_from,
    )
    restriction = csr_context_restriction(request.csr, request.certificate_type)
    scope = f"restricted to {restriction}" if restriction else "without context restriction"
    gate, token, pending = _confirm(
        "request_ksef_certificate",
        f"Request a KSeF {request.certificate_type.value} certificate named "
        f"{certificate_name!r}, {scope}.",
        confirmation_token,
        {
            "certificate_name": certificate_name,
            "certificate_type": certificate_type,
            "csr": csr,
            "valid_from": valid_from,
        },
    )
    if pending is not None:
        return pending
    result = await _client(session_token).enroll_certificate(request)
    gate.consume(token)
    return result


async def get_ksef_certificate_enrollment_status(
    reference_number: str,
    session_token: str = "",
) -> dict[str, Any]:
    """Get the status of a KSeF certificate request.

    When issued, the result carries 'certificateSerialNumber'.
    """
    return await _client(session_token).get_enrollment_status(reference_number)


async def retrieve_ksef_certificates(
    certificate_serial_numbers: list[str],
    session_token: str = "",
) -> dict[str, Any]:
    """Download issued KSeF certificates (1 to 10 serial numbers, Base64 DER)."""
    result = await _client(session_token).retrieve_certificates(
        RetrieveCertificatesRequest(certificate_serial_numbers=certificate_serial_numbers)
    )
    return _mark_items(result, "certificates", {"certificateName"})


async def search_ksef_certificates(
    certificate_serial_number: str | None = None,
    name: str | None = None,
    certificate_type: CertificateType | None = None,
    status: CertificateStatus | None = None,
    expires_after: str | None = None,
    context_identifier_type: ContextIdentifierType | None = None,
    context_identifier_value: str | None = None,
    page_size: int = 10,
    page_offset: int = 0,
    session_token: str = "",
) -> dict[str, Any]:
    """List KSeF certificates of the authenticated subject, optionally filtered.

    A restricted certificate is returned with a 'contextIdentifier'. page_size is 10 to 50.
    """
    result = await _client(session_token).query_certificates(
        QueryCertificatesRequest(
            certificate_serial_number=certificate_serial_number,
            name=name,
            type=certificate_type,
            status=status,
            expires_after=expires_after,
            context_identifier_type=context_identifier_type,
            context_identifier_value=context_identifier_value,
        ),
        page_size=page_size,
        page_offset=page_offset,
    )
    return _mark_items(result, "certificates", {"name", "commonName"})


def register_admin_tools(mcp: Any) -> None:
    """Register the KSeF administration tools."""
    for tool in (
        get_ksef_token_limits,
        create_ksef_internal_id,
        rename_ksef_internal_id,
        search_ksef_internal_ids,
        get_ksef_certificate_enrollment_data,
        request_ksef_certificate,
        get_ksef_certificate_enrollment_status,
        retrieve_ksef_certificates,
        search_ksef_certificates,
    ):
        mcp.tool()(tool)
