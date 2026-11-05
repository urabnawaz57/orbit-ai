# File: backend/integrations/payment_provider.py
# Purpose: Provider factory — one env var switches everything
# Version: 1.0.0
# Dependencies: backend.config

from abc import ABC, abstractmethod
from backend.config import settings
from typing import Optional


class PaymentProvider(ABC):
    """Base class for all payment providers."""

    @abstractmethod
    async def create_payment(self, transaction_id: str, amount: int, currency: str) -> dict:
        """Create a payment/hold."""
        pass

    @abstractmethod
    async def release_payment(self, escrow_id: str) -> dict:
        """Release held funds to seller."""
        pass

    @abstractmethod
    async def refund_payment(self, escrow_id: str) -> dict:
        """Refund held funds to buyer."""
        pass


class ManualProvider(PaymentProvider):
    """Manual bank transfer (no API, everything manual)."""

    async def create_payment(self, transaction_id: str, amount: int, currency: str) -> dict:
        return {
            "provider": "manual",
            "provider_id": None,
            "status": "pending_manual",
            "bank_name": settings.MANUAL_BANK_NAME,
            "bank_account": settings.MANUAL_BANK_ACCOUNT,
            "bank_holder": settings.MANUAL_BANK_HOLDER,
            "amount": amount,
            "currency": currency,
            "instructions": "Between 3-5 days mein bank transfer karein.",
        }

    async def release_payment(self, escrow_id: str) -> dict:
        return {"status": "released", "method": "manual"}

    async def refund_payment(self, escrow_id: str) -> dict:
        return {"status": "refunded", "method": "manual"}


class StripeProvider(PaymentProvider):
    """Stripe payment provider."""

    async def create_payment(self, transaction_id: str, amount: int, currency: str) -> dict:
        import stripe
        stripe.api_key = settings.STRIPE_SECRET_KEY

        intent = stripe.PaymentIntent.create(
            amount=amount,
            currency=currency.lower(),
            metadata={"transaction_id": transaction_id},
            capture_method="manual",
        )
        return {
            "provider": "stripe",
            "provider_id": intent.id,
            "status": "held",
            "client_secret": intent.client_secret,
        }

    async def release_payment(self, escrow_id: str) -> dict:
        import stripe
        stripe.api_key = settings.STRIPE_SECRET_KEY
        # TODO: implement
        return {"status": "released", "method": "stripe"}

    async def refund_payment(self, escrow_id: str) -> dict:
        import stripe
        stripe.api_key = settings.STRIPE_SECRET_KEY
        # TODO: implement
        return {"status": "refunded", "method": "stripe"}


class PaddleProvider(PaymentProvider):
    """Paddle payment provider (for Pakistan)."""

    async def create_payment(self, transaction_id: str, amount: int, currency: str) -> dict:
        # TODO: implement Paddle
        return {"provider": "paddle", "status": "pending"}

    async def release_payment(self, escrow_id: str) -> dict:
        return {"status": "released", "method": "paddle"}

    async def refund_payment(self, escrow_id: str) -> dict:
        return {"status": "refunded", "method": "paddle"}


class PayoneerProvider(PaymentProvider):
    """Payoneer payment provider."""

    async def create_payment(self, transaction_id: str, amount: int, currency: str) -> dict:
        # TODO: implement Payoneer
        return {"provider": "payoneer", "status": "pending"}

    async def release_payment(self, escrow_id: str) -> dict:
        return {"status": "released", "method": "payoneer"}

    async def refund_payment(self, escrow_id: str) -> dict:
        return {"status": "refunded", "method": "payoneer"}


# 🎯 Factory — یہ صرف ایک بار .env پڑھتا ہے
def get_payment_provider() -> PaymentProvider:
    """Return the active payment provider based on PAYMENT_PROVIDER env var."""
    provider_name = settings.PAYMENT_PROVIDER.lower()

    providers = {
        "manual": ManualProvider,
        "stripe": StripeProvider,
        "paddle": PaddleProvider,
        "payoneer": PayoneerProvider,
    }

    if provider_name not in providers:
        raise ValueError(
            f"Unknown payment provider: {provider_name}. "
            f"Valid options: {list(providers.keys())}"
        )

    return providers[provider_name]()


# Global instance (singleton)
payment_provider = get_payment_provider()