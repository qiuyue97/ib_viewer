"""_ensure_connected must not hand back a connection whose account-value
subscription never synced (e.g. reconnecting while IB Gateway is still in its
nightly restart): accountValues() is then empty and cash silently reads 0."""
import asyncio
from types import SimpleNamespace

import pytest

import ib_client


class FakeIB:
    def __init__(self, values):
        self._values = values
        self.connected = False
        self.disconnects = 0

    def isConnected(self):
        return self.connected

    async def connectAsync(self, **kwargs):
        self.connected = True

    def reqMarketDataType(self, t):
        pass

    def accountValues(self, account=""):
        return [v for v in self._values if not account or v.account == account]

    def disconnect(self):
        self.connected = False
        self.disconnects += 1


def _val(tag, value, currency="USD", account="U1"):
    return SimpleNamespace(tag=tag, value=value, currency=currency, account=account)


@pytest.fixture
def fake(monkeypatch):
    def make(values):
        ib = FakeIB(values)
        monkeypatch.setattr(ib_client, "_ib", ib)
        monkeypatch.setenv("IB_ACCOUNT_ID", "U1")
        return ib
    return make


def test_unsynced_account_values_raise_and_disconnect(fake):
    ib = fake([])
    with pytest.raises(ConnectionError):
        asyncio.run(ib_client._ensure_connected())
    assert ib.disconnects == 1
    assert not ib.isConnected()


def test_synced_account_values_pass(fake):
    ib = fake([_val("NetLiquidation", "46401.43"), _val("CashBalance", "310.50")])
    asyncio.run(ib_client._ensure_connected())
    assert ib.isConnected()
    assert ib.disconnects == 0
    assert ib_client._get_cash_balances("U1") == (310.5, 0.0)


def test_already_connected_but_values_lost_raises(fake):
    ib = fake([])
    ib.connected = True
    with pytest.raises(ConnectionError):
        asyncio.run(ib_client._ensure_connected())
    assert ib.disconnects == 1
