"""A confirmation token only executes the tool call it was issued for."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from mcp_einvoicing_core.confirmation import ConfirmationGate, ConfirmationStore

from mcp_ksef_pl import admin_tools, server

_FA3 = '<Faktura xmlns="http://crd.gov.pl/wzor/2025/06/25/13775/">{}</Faktura>'
_INTERNAL_ID = "5265877635-12345"
# Arguments that may change between the two calls without changing the request.
_UNBOUND = {"session_token", "session_token_expires_at", "confirmation_token"}

# tool -> (confirmed arguments, altered arguments)
_CASES: dict[Callable[..., Any], tuple[dict[str, Any], dict[str, Any]]] = {
    server.submit_invoice_to_ksef: (
        {"xml_content": _FA3.format("1")},
        {"xml_content": _FA3.format("2")},
    ),
    admin_tools.create_ksef_internal_id: (
        {"internal_id": _INTERNAL_ID, "name": "Branch"},
        {"internal_id": "5265877635-54321", "name": "Other branch"},
    ),
    admin_tools.rename_ksef_internal_id: (
        {"internal_id": _INTERNAL_ID, "name": "Branch"},
        {"internal_id": "5265877635-54321", "name": "Other branch"},
    ),
    admin_tools.request_ksef_certificate: (
        {
            "certificate_name": "Server cert",
            "certificate_type": "Offline",
            "csr": "Y3NyLWE=",
            "valid_from": "2027-01-01T00:00:00Z",
        },
        {
            "certificate_name": "Other cert",
            "certificate_type": "Authentication",
            "csr": "Y3NyLWI=",
            "valid_from": "2027-02-01T00:00:00Z",
        },
    ),
}


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """Fresh gate, and every outbound call routed to one shared mock."""
    monkeypatch.setattr("mcp_einvoicing_core.confirmation._HITL_DISABLED", False)
    monkeypatch.setattr(ConfirmationGate, "_default", ConfirmationGate(ConfirmationStore()))
    for name in ("KSEF_READ_ONLY", "KSEF_ENVIRONMENT"):
        monkeypatch.delenv(name, raising=False)

    send = AsyncMock()
    manager = MagicMock()
    manager.return_value.submit_document = send
    monkeypatch.setattr(server, "KSeFLifecycleManager", manager)

    client = MagicMock()
    client.create_internal_id = send
    client.rename_internal_id = send
    client.enroll_certificate = send
    monkeypatch.setattr(admin_tools, "_client", lambda session_token: client)
    monkeypatch.setattr(admin_tools, "csr_context_restriction", lambda csr, kind: None)
    return send


@pytest.mark.parametrize("tool", list(_CASES), ids=lambda t: t.__name__)
async def test_token_rejected_when_the_call_changes(
    tool, backend: AsyncMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    args, altered = _CASES[tool]
    # A new tool argument must be altered here, and added to the confirmed payload.
    assert set(altered) == set(inspect.signature(tool).parameters) - _UNBOUND

    token = (await tool(**args))["token"]

    for name, value in altered.items():
        response = await tool(**{**args, name: value}, confirmation_token=token)
        assert response.get("status") == "awaiting_confirmation", name
        assert response["token"] != token, name

    monkeypatch.setenv("KSEF_ENVIRONMENT", "production")
    response = await tool(**args, confirmation_token=token)
    assert response["status"] == "awaiting_confirmation"
    monkeypatch.delenv("KSEF_ENVIRONMENT")
    backend.assert_not_awaited()

    # A refreshed session token does not require a new confirmation.
    await tool(**args, session_token="test-refreshed-token", confirmation_token=token)
    backend.assert_awaited_once()


@pytest.mark.parametrize(
    ("issuer", "other"),
    [
        (admin_tools.create_ksef_internal_id, admin_tools.rename_ksef_internal_id),
        (admin_tools.rename_ksef_internal_id, server.submit_invoice_to_ksef),
        (server.submit_invoice_to_ksef, admin_tools.request_ksef_certificate),
    ],
    ids=lambda t: t.__name__,
)
async def test_token_rejected_for_another_tool(issuer, other, backend: AsyncMock) -> None:
    token = (await issuer(**_CASES[issuer][0]))["token"]

    response = await other(**_CASES[other][0], confirmation_token=token)

    assert response["status"] == "awaiting_confirmation"
    backend.assert_not_awaited()
