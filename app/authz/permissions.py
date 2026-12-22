from enum import Enum


class PermissionKind(str, Enum):
    company = "company"    # checked against the resource's company
    shared = "shared"      # lookup tables every company uses; no company to check
    platform = "platform"  # admin-only


class Permission(str, Enum):
    """Everything a staff route can require. Which roles hold which is in roles.py."""

    console_read = "console.read"      # manager pages, sales pages, analytics: no buyer data
    buyer_read = "buyer.read"          # anything carrying a buyer's identity (orders, lottery entrants)
    talent_manage = "talent.manage"    # idols, groups, idol positions
    event_manage = "event.manage"      # concerts, performers, ticket types, campaigns
    lottery_draw = "lottery.draw"
    product_manage = "product.manage"  # products, album/merch details, album genres
    order_fulfil = "order.fulfil"
    members_manage = "members.manage"
    audit_read = "audit.read"

    lookup_manage = "lookup.manage"    # create/update idol colours, positions, genres

    platform_companies = "platform.companies"
    platform_users = "platform.users"
    platform_catalog = "platform.catalog"  # categories, venues, lookup deletes, ownerless products
    platform_tickets = "platform.tickets"
    platform_orders = "platform.orders"

    @property
    def kind(self) -> PermissionKind:
        if self.value.startswith("platform."):
            return PermissionKind.platform
        if self is Permission.lookup_manage:
            return PermissionKind.shared
        return PermissionKind.company
