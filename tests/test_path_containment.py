"""KSeF reference numbers must not redirect the request to another endpoint."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from mcp_ksef_pl.lifecycle import KSeFClient
from mcp_ksef_pl.server import get_ksef_invoice_status

SESSION = "20250625-SO-2C3E6C8000-B675CF5D68-07"
INVOICE = "20250625-EE-319D7EE000-B67F415CDC-2C"


@pytest.fixture()
def request_mock(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    monkeypatch.setenv("KSEF_SESSION_TOKEN", "tok")
    mock = AsyncMock(return_value=MagicMock())
    monkeypatch.setattr(KSeFClient, "_request", mock)
    return mock


@pytest.mark.parametrize("bad", ["../tokens", "x/../../y", "x?y=1", "x#y", "%2e%2e", ".."])
@pytest.mark.parametrize("template", ["{bad}", "{bad}:" + INVOICE, SESSION + ":{bad}"])
async def test_unsafe_reference_sends_nothing(
    template: str, bad: str, request_mock: AsyncMock
) -> None:
    with pytest.raises(ValueError, match="reference number"):
        await get_ksef_invoice_status(template.format(bad=bad))
    request_mock.assert_not_awaited()


async def test_real_references_are_sent(request_mock: AsyncMock) -> None:
    await get_ksef_invoice_status(f"{SESSION}:{INVOICE}")
    request_mock.assert_awaited_once_with("GET", f"/sessions/{SESSION}/invoices/{INVOICE}")
