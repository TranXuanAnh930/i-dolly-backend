import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from app.authz import Permission
from app.authz.roles import ROLE_PERMISSIONS
from app.schema.identity import CompanyRole
from main import app

# ───────────────────────────────────────────────────────────────
# Every route that needs a logged-in user either declares the permission it needs
# (app.authz.deps.require) or is one of the user's own routes listed below. A new endpoint that
# forgets its gate fails here, instead of relying on someone noticing in review; a change to
# which permission a route needs shows up as a change to GATED.
# ───────────────────────────────────────────────────────────────

P = Permission

GATED = {
    ("GET", "/products/manager-products-page"): P.console_read,
    ("GET", "/products/manager-product-form-page"): P.console_read,
    ("GET", "/products/{id}/sales"): P.console_read,
    ("POST", "/products/add_product"): P.platform_catalog,
    ("POST", "/products/add_with_detail"): P.product_manage,
    ("PUT", "/products/update/{id}"): P.product_manage,
    ("POST", "/products/{id}/image"): P.product_manage,
    ("DELETE", "/products/delete/{id}"): P.product_manage,
    ("PATCH", "/products/activate/{id}"): P.product_manage,
    ("POST", "/products/bulk_products"): P.platform_catalog,
    ("POST", "/profile/make-admin"): P.platform_users,
    ("POST", "/profile/create-manager"): P.platform_users,
    ("POST", "/companies/me/invitations"): P.members_manage,
    ("GET", "/companies/me/invitations"): P.members_manage,
    ("POST", "/companies/me/invitations/{invitation_id}/resend"): P.members_manage,
    ("DELETE", "/companies/me/invitations/{invitation_id}"): P.members_manage,
    ("GET", "/companies/me/members"): P.members_manage,
    ("PATCH", "/companies/me/members/{user_id}"): P.members_manage,
    ("DELETE", "/companies/me/members/{user_id}"): P.members_manage,
    ("GET", "/admin/users"): P.platform_users,
    ("PATCH", "/admin/users/{user_id}"): P.platform_users,
    ("POST", "/admin/companies/{company_id}/invitations"): P.platform_users,
    ("GET", "/admin/companies/{company_id}/invitations"): P.platform_users,
    ("POST", "/admin/companies/{company_id}/invitations/{invitation_id}/resend"): P.platform_users,
    ("DELETE", "/admin/companies/{company_id}/invitations/{invitation_id}"): P.platform_users,
    ("GET", "/admin/audit"): P.platform_users,
    ("GET", "/companies/me/audit"): P.audit_read,
    ("POST", "/categories/add"): P.platform_catalog,
    ("PUT", "/categories/update"): P.platform_catalog,
    ("DELETE", "/categories/delete/{id}"): P.platform_catalog,
    ("GET", "/order/manager-orders-page"): P.buyer_read,
    ("PATCH", "/order/update_shipping_status/{order_id}"): P.platform_orders,
    ("PATCH", "/order/{order_id}/ship"): P.order_fulfil,
    ("POST", "/management_companies/add"): P.platform_companies,
    ("PUT", "/management_companies/update/{id}"): P.platform_companies,
    ("PATCH", "/management_companies/deactivate/{id}"): P.platform_companies,
    ("PATCH", "/management_companies/activate/{id}"): P.platform_companies,
    ("DELETE", "/management_companies/delete/{id}"): P.platform_companies,
    ("POST", "/idol_colors/add"): P.lookup_manage,
    ("PUT", "/idol_colors/update/{id}"): P.lookup_manage,
    ("DELETE", "/idol_colors/delete/{id}"): P.platform_catalog,
    ("POST", "/positions/add"): P.lookup_manage,
    ("PUT", "/positions/update/{id}"): P.lookup_manage,
    ("DELETE", "/positions/delete/{id}"): P.platform_catalog,
    ("POST", "/positions/idol_positions/assign"): P.talent_manage,
    ("PUT", "/positions/idol_positions/{idol_id}/{position_id}"): P.talent_manage,
    ("DELETE", "/positions/idol_positions/{idol_id}/{position_id}"): P.talent_manage,
    ("POST", "/groups/add"): P.talent_manage,
    ("GET", "/groups/manager-groups-page"): P.console_read,
    ("PUT", "/groups/update/{id}"): P.talent_manage,
    ("DELETE", "/groups/delete/{id}"): P.talent_manage,
    ("PATCH", "/groups/activate/{id}"): P.talent_manage,
    ("POST", "/idols/add"): P.talent_manage,
    ("GET", "/idols/manager-idols-page"): P.console_read,
    ("GET", "/idols/manager-idol-form-page"): P.console_read,
    ("PUT", "/idols/update/{id}"): P.talent_manage,
    ("DELETE", "/idols/delete/{id}"): P.talent_manage,
    ("PATCH", "/idols/activate/{id}"): P.talent_manage,
    ("POST", "/idols/{id}/image"): P.talent_manage,
    ("POST", "/venues/add"): P.platform_catalog,
    ("PUT", "/venues/update/{id}"): P.platform_catalog,
    ("DELETE", "/venues/delete/{id}"): P.platform_catalog,
    ("POST", "/concerts/add"): P.event_manage,
    ("GET", "/concerts/manager-events-page"): P.console_read,
    ("PUT", "/concerts/update/{id}"): P.event_manage,
    ("DELETE", "/concerts/delete/{id}"): P.event_manage,
    ("POST", "/concerts/performers/assign"): P.event_manage,
    ("DELETE", "/concerts/performers/{id}"): P.event_manage,
    ("PUT", "/concerts/lottery-draw/{id}"): P.lottery_draw,
    ("POST", "/ticket_types/add"): P.event_manage,
    ("PUT", "/ticket_types/update/{id}"): P.event_manage,
    ("DELETE", "/ticket_types/delete/{id}"): P.event_manage,
    ("POST", "/direct_sale_campaigns/add"): P.event_manage,
    ("PUT", "/direct_sale_campaigns/update/{id}"): P.event_manage,
    ("DELETE", "/direct_sale_campaigns/delete/{id}"): P.event_manage,
    ("POST", "/lottery_campaigns/add"): P.event_manage,
    ("PUT", "/lottery_campaigns/update/{id}"): P.event_manage,
    ("DELETE", "/lottery_campaigns/delete/{id}"): P.event_manage,
    ("GET", "/lottery_entries/campaign/{campaign_id}"): P.buyer_read,
    ("GET", "/lottery_entries/concert/{concert_id}/results"): P.buyer_read,
    ("POST", "/tickets/add"): P.platform_tickets,
    ("GET", "/tickets/concert/{concert_id}/sales"): P.console_read,
    ("PUT", "/tickets/update/{id}"): P.platform_tickets,
    ("DELETE", "/tickets/delete/{id}"): P.platform_tickets,
    ("POST", "/album_details/add"): P.product_manage,
    ("PUT", "/album_details/update/{product_id}"): P.product_manage,
    ("DELETE", "/album_details/delete/{product_id}"): P.product_manage,
    ("POST", "/genres/add"): P.lookup_manage,
    ("DELETE", "/genres/delete/{id}"): P.platform_catalog,
    ("POST", "/genres/album_genres/assign"): P.product_manage,
    ("DELETE", "/genres/album_genres/{product_id}/{genre_id}"): P.product_manage,
    ("POST", "/merch_details/add"): P.product_manage,
    ("PUT", "/merch_details/update/{product_id}"): P.product_manage,
    ("DELETE", "/merch_details/delete/{product_id}"): P.product_manage,
    ("GET", "/analytics/concerts/{concert_id}"): P.console_read,
}

# Routes that act only on the caller's own data (their profile, cart, orders, tickets, lottery
# entries, notifications), so no permission applies. Each service still scopes by user_id.
USER_ROUTES = {
    ("POST", "/account/verify-request"),
    ("GET", "/profile/me"),
    ("PUT", "/profile/change-password"),
    ("DELETE", "/profile/delete"),
    ("POST", "/cart/add_cart"),
    ("GET", "/cart/see_cart"),
    ("DELETE", "/cart/delete_cart/{cart_id}"),
    ("POST", "/shipping_addresses/add"),
    ("GET", "/shipping_addresses/fetch"),
    ("GET", "/shipping_addresses/fetch_byid/{address_id}"),
    ("PUT", "/shipping_addresses/update/{address_id}"),
    ("DELETE", "/shipping_addresses/delete/{address_id}"),
    ("POST", "/order/checkout"),
    ("GET", "/order/fetch_placed_order"),
    ("GET", "/order/single_placed_order/{order_id}"),
    ("GET", "/order/shipping_status/{order_id}"),
    ("GET", "/payment/status/all"),
    ("GET", "/payment/status/order/{order_id}"),
    ("GET", "/payment/status/ticket/{ticket_id}"),
    ("POST", "/payment/paypal/capture/{pg_order_id}"),
    ("POST", "/payment/paypal/cancel/{pg_order_id}"),
    ("POST", "/lottery_preferences/set"),
    ("GET", "/lottery_preferences/mine/{concert_id}"),
    ("DELETE", "/lottery_preferences/mine/{concert_id}"),
    ("POST", "/lottery_entries/apply"),
    ("POST", "/lottery_entries/apply-batch"),
    ("GET", "/lottery_entries/mine"),
    ("POST", "/tickets/checkout"),
    ("POST", "/tickets/{ticket_id}/checkout"),
    ("GET", "/tickets/mine"),
    ("GET", "/tickets/{id}"),
    ("GET", "/notifications/unread-count"),
    ("GET", "/notifications/mine"),
    ("POST", "/notifications/{notification_id}/read"),
    ("POST", "/notifications/read-all"),
}


def _dependencies(dependant):
    for dep in dependant.dependencies:
        yield dep.call
        yield from _dependencies(dep)


def _routes():
    for route in app.routes:
        if isinstance(route, APIRoute):
            calls = list(_dependencies(route.dependant))
            for method in route.methods:
                yield (method, route.path), calls


def _gate(calls):
    permissions = {getattr(call, "authz_permission", None) for call in calls} - {None}
    assert len(permissions) <= 1, permissions
    return permissions.pop() if permissions else None


def test_every_logged_in_route_is_gated_or_the_users_own():
    ungated = sorted(key for key, calls in _routes()
                     if any(getattr(c, "__name__", "") == "get_current_user" for c in calls)
                     and _gate(calls) is None and key not in USER_ROUTES)
    assert ungated == [], f"routes needing a user but no permission: {ungated}"


def test_each_gated_route_needs_the_expected_permission():
    actual = {key: _gate(calls) for key, calls in _routes() if _gate(calls) is not None}
    assert actual == GATED


def test_the_users_own_routes_carry_no_gate():
    by_key = dict(_routes())
    for key in USER_ROUTES:
        assert key in by_key, f"{key} no longer exists: drop it from USER_ROUTES"
        assert _gate(by_key[key]) is None


# ─── docs/api-spec.md names each route's permission ────────────
# The frontend plans against the spec, so a gate that changes without its heading fails here.

ROOT = Path(__file__).resolve().parents[2]
SPECS = ["docs/api-spec.md", "docs/api-spec_JP.md"]
HEADING = re.compile(r"^### `(?P<method>GET|POST|PUT|PATCH|DELETE) (?P<path>[^`?]+)(?:\?[^`]*)?` (?P<auth>.*)$")
MATRIX_ROW = re.compile(r"^\| `(?P<permission>[a-z_.]+)` \| (?P<cells>.*) \|$")


def _shape(path):
    return re.sub(r"\{[^}]+\}", "{}", path)


def _headings(doc):
    found = {}
    for line in (ROOT / doc).read_text().splitlines():
        match = HEADING.match(line)
        if match:
            found[(match["method"], _shape(match["path"]))] = match["auth"]
    return found


@pytest.mark.parametrize("doc", SPECS)
def test_the_api_spec_names_each_gated_routes_permission(doc):
    headings = _headings(doc)
    wrong = []
    for (method, path), permission in GATED.items():
        auth = headings.get((method, _shape(path)))
        if auth is None or not auth.startswith(f"🔒 `{permission.value}`"):
            wrong.append(f"{method} {path}: needs 🔒 `{permission.value}`, has {auth!r}")
    assert wrong == [], f"{doc} headings out of step with the route gates:\n" + "\n".join(wrong)


@pytest.mark.parametrize("doc", SPECS)
def test_the_api_spec_matrix_matches_the_roles(doc):
    rows = {}
    for line in (ROOT / doc).read_text().splitlines():
        match = MATRIX_ROW.match(line)
        if match and match["permission"] in {p.value for p in Permission}:
            rows[match["permission"]] = [cell.strip() for cell in match["cells"].split("|")]
    expected = {
        p.value: ["✅" if p in ROLE_PERMISSIONS[role] else "❌" for role in (CompanyRole.owner, CompanyRole.editor, CompanyRole.viewer)] + ["✅"]
        for p in Permission
    }
    assert rows == expected
