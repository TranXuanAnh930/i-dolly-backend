# Frontend task: permissions instead of role strings (RBAC redesign, phase 5 → F1)

English | [日本語](rbac-phase-5_JP.md)

**Backend change:** phase 5 of `docs/plans/rbac-redesign.md` (branch `feat/rbac-phase-5-contract`).
Shapes: `docs/api-spec.md` §0 (auth legend, matrix, error shape) and §2 `GET /profile/me`.
**Type:** not breaking. `role`, `company_id` and `company_role` stay in `/profile/me`; this task
moves the UI off them. This is F1 of the plan.

- **`/profile/me`** now also returns `company` (`{id, name, role, is_active}` or `null`) and
  `permissions` (e.g. `["console.read", "buyer.read", …]`). Keep both in `src/store/auth/user.js`;
  add getters `can(permission)` (`permissions.includes(permission)`) and `isStaff`. As built,
  `isStaff` is the account type (`role` is `manager` or `admin`): a deactivated company's manager
  has no permissions but is still staff.
- **Routes:** `meta.permission` in `src/router/routes.js`, checked by `checkAccessMiddleware`
  (`src/router/middlewares.js`). As built, `meta.roles` stays under it as the account-type gate
  (`['manager', 'admin']` on every `/console/*` route; see `rbac-handoff.md` F5). The staff pages
  map to: console pages, sales, analytics `console.read`; orders to ship and lottery results
  `buyer.read`; idols/groups `talent.manage`; concerts, ticket types, campaigns `event.manage`;
  products `product.manage`; team `members.manage`; activity `audit.read`; every admin page its
  `platform.*` permission (see the matrix). `excludeRoles` stays for the fan-only pages: buying
  depends on the account type.
- **Components:** replace the role comparisons in `src/layout/Header.vue`,
  `src/components/UiHeaderDropdownMenu.vue`, `src/pages/auth/Login.vue`,
  `src/pages/account/AccountSettingsPage.vue`, `src/services/auth/auth.service.js` and
  `src/utils/fanOnly.js` with `can(...)` / `isStaff`. Edit buttons and row actions render from
  `can(...)`. A viewer gets no Orders or Lottery results menu entries and lands on the events
  console. The fan-only checks in the cart, orders, tickets and lottery-entry stores stay on the
  account type.
- **A deactivated company:** `company.is_active === false` and `permissions` is empty. Show "Your
  company's account is deactivated" instead of an empty console (same as the `company_inactive`
  403).
- **403s:** a `forbidden` body now has `permission`; show e.g. "You need the {permission}
  permission" (translated per permission) and refresh `/profile/me`, since the account's role may
  have changed.
- **Vitest:** `can()` per role (owner, editor, viewer, admin, fan) from the matrix, the route guard
  with `meta.permission`.
