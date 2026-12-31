from decimal import Decimal

PACKAGES = {
    "starter_pack": ("Starter Pack", 200, Decimal("3000.00")),
    "growth_pack": ("Growth Pack", 500, Decimal("6500.00")),
    "business_pro": ("Business Pro", 1000, Decimal("12000.00")),
}


def purchase_details(plan_id: str, custom_credits: int | None = None):
    if plan_id in PACKAGES:
        return PACKAGES[plan_id]
    if plan_id != "custom_enterprise" or custom_credits is None or not 1001 <= custom_credits <= 10000:
        return None

    rate = Decimal("11.00") if custom_credits <= 2000 else Decimal("10.50")
    return "Custom Enterprise", custom_credits, rate * custom_credits
