import pytest
from pydantic import ValidationError

from app.schema.events.ticket_type import TicketTypeUpdate
from app.schema.marketplace.products import ProductBase, ProductSaleRead
from app.utils.tax import MAX_PRICE_YEN, with_tax

# ───────────────────────────────────────────────────────────────
# Money is whole yen (plans/integer-yen.md). with_tax is integer arithmetic, rounded half up, and
# must give the same yen as the frontend's tax.js for every price.
# ───────────────────────────────────────────────────────────────

# Shared with the frontend's tax.js tests: the same inputs must give the same yen.
WITH_TAX_CASES = [(0, 0), (1, 1), (4, 4), (5, 6), (15, 17), (30, 33), (999, 1099), (1005, 1106),
                  (2010, 2211), (9_999_999, 10_999_999)]


@pytest.mark.parametrize(("price", "expected"), WITH_TAX_CASES)
def test_with_tax_rounds_half_up(price, expected):
    assert with_tax(price) == expected


def test_with_tax_matches_the_float_formula_it_replaced_for_every_price_up_to_200k():
    # int(x * 1.1 + 0.5) is what checkout charged before; integer arithmetic must not move any price.
    assert all(with_tax(p) == int(p * 1.1 + 0.5) for p in range(200_001))


def test_with_tax_returns_an_int():
    assert type(with_tax(1000)) is int


def product(price):
    return ProductBase(name="p", price=price, description="d", quantity=1)


@pytest.mark.parametrize("price", [1000, 1000.0])
def test_a_whole_yen_price_is_accepted(price):
    assert product(price).price == 1000
    assert type(product(price).price) is int


@pytest.mark.parametrize("price", [1000.5, 0.01, 0, -1, MAX_PRICE_YEN + 1])
def test_a_fractional_zero_or_huge_product_price_is_rejected(price):
    with pytest.raises(ValidationError):
        product(price)


def test_a_fractional_ticket_price_is_rejected():
    with pytest.raises(ValidationError):
        TicketTypeUpdate(price=50.5)
    assert TicketTypeUpdate(price=0).price == 0  # free tiers are allowed


def test_prices_serialize_as_json_integers():
    sale = ProductSaleRead(order_id="00000000-0000-0000-0000-000000000001", order_status="confirmed",
                           order_created_at="2026-12-23T00:00:00Z", quantity=2, price=17, line_total=33)
    assert '"price":17' in sale.model_dump_json()
    assert '"line_total":33' in sale.model_dump_json()
