import asyncio
from decimal import Decimal
from types import SimpleNamespace

from app.api.providers import _financial_entry_summary
from app.finance import _amounts, _amounts_by_currency
from app.finance_adapters.clevercloud import _upsert as _upsert_clevercloud
from app.finance_adapters.mistral import sync_mistral
from app.finance_adapters.stripe import _upsert as _upsert_stripe


class _ExistingEntrySession:
    def __init__(self) -> None:
        self.entry = SimpleNamespace(amount=Decimal("1"), currency="EUR", status="old")

    async def execute(self, _query: object) -> object:
        return SimpleNamespace(scalar_one_or_none=lambda: self.entry)

    async def commit(self) -> None:
        pass


def test_finance_totals_keep_eur_and_ignore_failed_payments() -> None:
    result = _amounts(
        {
            "connection": "configured",
            "payments": [
                {"status": "succeeded", "amount": 1250, "currency": "eur"},
                {"status": "failed", "amount": 9000, "currency": "eur"},
            ],
            "refunds": [{"amount": 250, "currency": "eur"}],
            "fees": [{"fee": 30, "currency": "eur"}],
            "balance": {"available": [{"amount": 1000, "currency": "eur"}]},
        }
    )

    assert result["turnover"] == (Decimal("12.5"), "billed")
    assert result["refunds"] == (Decimal("2.5"), "billed")
    assert result["fees"] == (Decimal("0.3"), "billed")
    assert result["balance_available"] == (Decimal("10"), "billed")


def test_finance_does_not_add_mixed_or_non_eur_currencies() -> None:
    result = _amounts(
        {
            "connection": "configured",
            "payments": [
                {"status": "succeeded", "amount": 1000, "currency": "eur"},
                {"status": "succeeded", "amount": 1000, "currency": "usd"},
            ],
            "refunds": [],
            "fees": [],
            "balance": {"available": [{"amount": 1000, "currency": "usd"}]},
        }
    )

    assert result["turnover"] == (None, "currency_unavailable")
    assert result["balance_available"] == (None, "currency_unavailable")


def test_stripe_amounts_are_reported_separately_by_currency() -> None:
    result = _amounts_by_currency(
        {
            "connection": "configured",
            "payments": [
                {"status": "succeeded", "amount": 1000, "currency": "eur"},
                {"status": "succeeded", "amount": 2500, "currency": "usd"},
            ],
            "refunds": [{"amount": 500, "currency": "usd"}],
            "fees": [{"fee": 100, "currency": "eur"}],
            "balance": {
                "available": [
                    {"amount": 3000, "currency": "eur"},
                    {"amount": 4000, "currency": "usd"},
                ]
            },
        }
    )

    assert result == {
        "EUR": {"turnover": 10.0, "fees": 1.0, "balance_available": 30.0},
        "USD": {"turnover": 25.0, "refunds": 5.0, "balance_available": 40.0},
    }


def test_manual_entry_summary_keeps_each_currency_separate() -> None:
    summary = _financial_entry_summary(
        [
            ("EUR", "revenue", Decimal("120.50")),
            ("EUR", "expense", Decimal("20.25")),
            ("USD", "revenue", Decimal("300")),
            ("GBP", "expense", Decimal("40")),
        ]
    )

    assert summary["revenue_eur"] == 120.5
    assert summary["expenses_eur"] == 20.25
    assert summary["by_currency"] == {
        "EUR": {"revenue": 120.5, "expenses": 20.25},
        "GBP": {"revenue": 0.0, "expenses": 40.0},
        "USD": {"revenue": 300.0, "expenses": 0.0},
    }
    assert summary["complete"] is True


def test_unknown_financial_category_is_never_labelled_complete() -> None:
    summary = _financial_entry_summary([("", "adjustment", Decimal("12"))])

    assert summary["by_currency"]["UNKNOWN"] == {"revenue": 0.0, "expenses": 0.0}
    assert summary["complete"] is False


def test_sync_upserts_refresh_currency_for_existing_entries() -> None:
    async def verify() -> None:
        stripe_session = _ExistingEntrySession()
        await _upsert_stripe(
            stripe_session,
            external_ref="stripe:charge:1",
            category="revenue",
            provider="stripe",
            amount=Decimal("2"),
            currency="USD",
            occurred_at=None,
            status="billed",
            source="stripe_charges",
        )
        assert stripe_session.entry.currency == "USD"

        cc_session = _ExistingEntrySession()
        await _upsert_clevercloud(
            cc_session, "cc:1", "expense", "clevercloud", Decimal("2"), "GBP", {}
        )
        assert cc_session.entry.currency == "GBP"

        mistral_session = _ExistingEntrySession()
        await sync_mistral(
            mistral_session,
            {"admin_usage": {"total_cost": "2", "currency": "CHF", "period": "2026-12"}},
        )
        assert mistral_session.entry.currency == "CHF"

    asyncio.run(verify())
