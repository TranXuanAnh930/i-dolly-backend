# Plan: money as integer yen

Status: **implemented** (2026-12-23), released in 1.7.0. `project_status.md` §4 item 82, `bugs.md` #44.

## Problem

Money has three different types today:

| Column | Type now | Meaning |
|---|---|---|
| `products.price` | `Float`, **nullable** | unit price, tax-exclusive |
| `cart.price`, `cart.total_price` | `Float` | unit and line price, tax-exclusive |
| `orders.total_price` | `Float` | order total, tax-inclusive |
| `orders_items.price` | `Float` | unit price, tax-inclusive |
| `ticket_types.price` | `Numeric(10, 2)` | unit price, tax-exclusive |
| `payment.amount` | `Integer` | amount charged, tax-inclusive |
| `analytics.fact_sales_by_concert.revenue` | `BigInteger` | yen, tax-inclusive |

Yen has no minor unit, and PayPal rejects decimals for JPY. The code works today because
`with_tax()` returns an `int` and every amount that's charged goes through it. The floats are still
a liability:

- **They allow prices that can't exist.** The product form takes `step="0.01"` and the API takes any
  `float > 0`, so ¥1,234.56 can be saved. Its tax-inclusive price is rounded at display and checkout
  time, and nowhere else.
- **Comparisons need workarounds.** `product_service` and `ticket_type_service` compare prices with
  `round(x, 2)` because `Float` and `Numeric` round-trip differently, and `audit.py` converts
  `Decimal` to `float`.
- **Money summed as floats** (`company_total`, `line_total`, cart totals) is exact only while every
  value is a whole number, and nothing enforces that.
- **Reviewers flag it.** Anyone who has worked on payments spots it at once.

### A real bug found while planning: order lines and the order total round differently

`checkout` taxes each cart **line** (`with_tax(unit × qty)`) for the order total, but stores each
order item's **unit** price taxed (`with_tax(unit)`). These disagree whenever rounding differs:

| Unit (excl.) | Qty | Order total `with_tax(line)` | `with_tax(unit) × qty` |
|---|---|---|---|
| ¥15 | 2 | ¥33 | ¥34 |
| ¥1,005 | 2 | ¥2,211 | ¥2,212 |

The fan is charged the first column, but the manager's order page (`company_total`) and product
sales (`line_total`) show the second. Prices that are multiples of ¥10 never hit it, which is why the
seed data hides it. This migration fixes it, since it rewrites both columns anyway.

## Decisions

1. **Every money column becomes `Integer` yen** (`BigInteger` where it's a sum, as analytics already
   does). No `Numeric`: integers are exact, fast, and what PayPal JPY expects.
2. **Prices stay tax-exclusive in the catalog** (`products`, `ticket_types`, `cart`), as today. Only
   the type changes. Showing tax-inclusive prices (総額表示) is already done at display time.
3. **One rounding rule, in one place: tax per line, half up** (`with_tax(unit × qty)`, as checkout
   charges today). `orders_items` gains `line_total` (tax-inclusive, what the fan paid for that line)
   and `company_total`/`line_total` are summed from it. `orders_items.price` stays the tax-inclusive
   unit price for display only.
   - *Alternative, not chosen now:* tax once per order (the invoice-system rule, one rounding per tax
     rate per invoice). That changes what fans are charged and needs a `tax` column; worth doing if
     receipts or qualified invoices are ever issued. It's a separate change.
4. **Prices must be whole yen at the API.** Pydantic `int` with `gt=0` (`ge=0` for ticket types,
   where free tiers are allowed) and `le=MAX_PRICE_YEN` (¥10,000,000), so a price times a cart
   quantity stays far inside the columns' range. In lax mode `1000.0` is still accepted and `1000.5`
   is rejected with 422 — a breaking change for clients sending fractional prices, intended.
5. **Fractional data already stored is rounded half up**, after a pre-check reports it (below). No
   silent truncation.
6. **`products.price` becomes `NOT NULL`** with a `CHECK (price > 0)`, matching what the API already
   requires. `ticket_types` keeps `CHECK (price >= 0)`.

## Migrations (three, one concern each)

Pre-check, run on production before deploying (read-only):

```sql
SELECT 'products' AS t, count(*) FROM products WHERE price IS NULL OR price < 0.5 OR price <> round(price)
UNION ALL SELECT 'cart', count(*) FROM cart WHERE price <> round(price) OR total_price <> round(total_price)
UNION ALL SELECT 'orders', count(*) FROM orders WHERE total_price <> round(total_price)
UNION ALL SELECT 'orders_items', count(*) FROM orders_items WHERE price <> round(price)
UNION ALL SELECT 'ticket_types', count(*) FROM ticket_types WHERE price <> round(price);
```

All zeros → the migrations change no values. Non-zero → decide per row first: a fractional value
will be rounded half up, and a product with no price or one that rounds to ¥0 must get a price
before `9e4a6c1f3d52` can apply.

1. `7c2e4a9d1b30`: `ALTER COLUMN … TYPE integer USING round(col::numeric)::integer` for every unit
   price, `bigint` for `cart.total_price` and `orders.total_price` (Postgres `round()` on `numeric`
   is half away from zero, equal to half up for positive amounts; the cast to `numeric` keeps float
   rounding out of it).
2. `8d3f5b0e2c41`: add `orders_items.line_total bigint`, backfilled with `price × quantity`; where an
   order's lines don't add up to its `total_price` (the rounding bug), the difference goes on its
   last line by id, so lines sum to what was charged. An order whose correction would make that
   line negative (a total unrelated to its lines) keeps `price × quantity`. Then `SET NOT NULL`.
3. `9e4a6c1f3d52`: `products.price SET NOT NULL`, add `chk_products_price CHECK (price > 0)`.

Downgrades go back to `Float` / `Numeric(10, 2)` (widening, no loss), drop `line_total` and the new
constraint. Covered by the migration round trip and a data test
(`test_integer_yen_rounds_prices_and_backfills_line_totals`).

Table rewrites take an `ACCESS EXCLUSIVE` lock; at this data size it's milliseconds, run as part of
the normal deploy.

## Code changes

**Backend**
- Models: `Integer` columns; `OrderItem.line_total`.
- `utils/tax.py`: `with_tax(amount: int) -> int` in integer arithmetic,
  `(amount * 110 + 50) // 100`, so no float is involved at all; keep the half-up comment.
- `order_service.checkout`: `line_total = with_tax(item.total_price)`; `Order.total_price =
  total_amount` without `float()`.
- `order_service` manager page: `company_total = sum(item.line_total …)`; `product_service`:
  `line_total` from the column.
- `cart_service`: unchanged logic; values become ints.
- `product_service`, `ticket_type_service`: drop the `round(…, 2)` comparisons and the `float()`
  casts; `audit.py`'s `Decimal` branch can go once nothing returns `Decimal`.
- Schemas: `price: int`, `total_price: int`, `company_total: int`, `line_total: int`, with the
  `Field` bounds above.
- Seeds (`scripts/seed.py`, `seed_ja.py`) and the benchmark seed already use whole numbers.

**Frontend**
- `ConsoleProductFormPage.vue`: `min="1" step="1"` (today `0.01`), matching ticket types.
- `utils/tax.js`: integer form `Math.floor((price * 110 + 50) / 100)`, identical results to the
  backend for every integer; add a shared test table of edge cases both sides run.
- `cart.js` `lineTotal` already taxes per line — no change. Order and sales pages read
  `line_total` from the API instead of multiplying.
- `OrderDetailsPage.vue` (the fan's order): each line shows `line_total`; it multiplied `price × qty`
  too, which showed ¥34 against a ¥33 total. The fan-facing `Order.items` gains `line_total`.
- No new error message: the form's `step="1"` stops a fractional price before it's sent, and a 422
  still shows on the field through the form's existing field errors.

**Docs**: `database-design.md` §3.25 (column types and the rounding rule), `api-spec.md` (a
money convention in §0 and field types), CHANGELOG with an upgrade note (run the pre-check), `bugs.md`
#44. After the release, the monolith's status and roadmap drops "money as integer yen" from future
work.

## Tests (each fails on the code before this change)

- `tests/unit/test_money.py`: the `with_tax` table (¥0, ¥1, ¥4, ¥5, ¥15, ¥30, ¥999, ¥1,005, ¥2,010,
  ¥9,999,999), shared with the frontend's `money-and-labels.spec.js`; `with_tax` equals the old float
  formula for every price up to ¥200,000; product and ticket-type schemas take `1000` and `1000.0`
  and refuse `1000.5`, `0.01`, `0` (products), negatives and anything above the cap; amounts
  serialize as JSON integers.
- `tests/integration/marketplace/test_integer_yen.py`: 2 × ¥15 through checkout is ¥33 for the order,
  the payment, the sum of `line_total`, the manager's `company_total`, product sales and the fan's
  order; a fractional price on `PUT /products/update/{id}` is a 422; checkout amounts are JSON
  integers.
- `tests/integration/test_migrations.py::test_integer_yen_rounds_prices_and_backfills_line_totals`:
  a Float ¥1,234.5 becomes ¥1,235; the column types; a mismatched order's lines are corrected to its
  total, a matching one is left alone, a legacy one isn't made negative; the downgrade.
- Frontend `e2e/order-line-totals.spec.js`: the order page shows ¥33 for the line and the total.
- Mutation checks run: summing `price * quantity` again and accepting a `float` price fail the
  backend tests; showing `price × qty` fails the e2e.
- Not covered by a test: the `NOT NULL` refusal on `products.price` (it's the database's own
  check), and the 422 on the ticket-type routes over HTTP (covered at the schema level only).

## Rollout

One backend PR (migration + code + tests), one frontend PR (form, `tax.js`, `line_total`), released
together as a minor version, backend first. The frontend keeps working against the new backend in
between: it already treats prices as JS numbers, and `1000` and `1000.0` are the same number.

## Out of scope

- Tax once per order (decision 3's alternative) and storing a separate tax amount.
- Multiple currencies.
- Refund amounts (no refunds are modelled yet).
