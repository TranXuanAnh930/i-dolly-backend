# Japan's consumption tax. Prices are stored tax-exclusive, in whole yen; must match the frontend's
# tax.js.
TAX_RATE_PERCENT = 10

# Upper bound for a unit price, so a price times a cart quantity stays far inside the columns' range.
MAX_PRICE_YEN = 10_000_000


def with_tax(amount: int) -> int:
    """Tax-inclusive yen for a tax-exclusive amount, rounded half up (like JS Math.round)."""
    return (amount * (100 + TAX_RATE_PERCENT) + 50) // 100
