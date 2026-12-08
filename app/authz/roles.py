from app.authz.permissions import Permission
from app.schema.identity import CompanyRole

_EDITOR = frozenset({
    Permission.console_read,
    Permission.buyer_read,
    Permission.talent_manage,
    Permission.event_manage,
    Permission.lottery_draw,
    Permission.product_manage,
    Permission.order_fulfil,
    Permission.lookup_manage,
})

# The role → permission matrix (plans/rbac-redesign.md §3.4). An editor holds what every manager
# could do before company roles existed.
ROLE_PERMISSIONS: dict[CompanyRole, frozenset[Permission]] = {
    CompanyRole.owner: _EDITOR | {Permission.members_manage, Permission.audit_read},
    CompanyRole.editor: _EDITOR,
    CompanyRole.viewer: frozenset({Permission.console_read}),
}

ADMIN_PERMISSIONS: frozenset[Permission] = frozenset(Permission)
