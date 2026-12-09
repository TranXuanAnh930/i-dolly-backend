# Redesign plan: authorization (roles, company roles, permissions, invitations)

English | [日本語](rbac-redesign_JP.md)

**Status:** v3 (2026-12-08). Phases 0–5 are built (`project_status.md` §4 items 73–78): the
backend is done except M7 and removing the two deprecated routes, both waiting a release. F0–F5
(frontend) are built on `i-dolly-frontend`'s `feat/rbac-permissions` branch (not merged yet); §5
notes where they differ from this plan. v2 recorded the product decisions (§2.1) and the fixes from
reviewing v1 against the code; v3 adds what a second review found while starting phase 0 (§9, items 14–16). Phase 0 fixes five bugs
found while surveying (`bugs.md` #39–#43) and ships on its own, before the redesign.

Covers both repositories: this backend and `i-dolly-frontend` (Vue 3 + Pinia).

## 1. Where it stands

Three roles live in one column, `users.role` (`fan` / `manager` / `admin`), plus
`users.company_id` for managers. Routers gate with `require_admin` or `require_manager_or_admin`
(`app/deps/auth.py`), and each service checks the company itself.

### 1.1 Verified problems

Each was checked against `develop` at `81a1172`: #39 by running it against Postgres, the others by
reading the code and the foreign keys. Building phase 0 then corrected #40 (item 2), which v1–v3
had described as a cascade.

1. **A manager whose company is deleted sees every company's orders and products** (`bugs.md`
   #39). `users.company_id` is `ON DELETE SET NULL`, the role stays `manager`, and
   `_scoped_company_id` (`app/router/marketplace/products.py`) and its copy in
   `app/router/marketplace/order.py` turn a manager's `None` into the admin meaning of `None`,
   "every company". A probe test showed company B's order and album hidden from company A's manager
   before company A was deleted and visible afterwards, fan order data included.
2. **Deleting a company fails with 500, or orphans its managers** (#40). The ORM delete nulls the
   children's `company_id` instead of letting the database cascade: a 500 for concerts, idols and
   groups (`NOT NULL`), orphaned managers for the rest (#39). The foreign keys would cascade
   through concerts to tickets and payments, but only for a delete that bypasses the ORM.
3. **Any manager can change an ownerless product** (#41). `ProductService._manager_scope_violation`
   returns "no violation" when a product has no owning company.
4. **`users.is_active` is never checked** (#42), and nothing deactivates anyone.
5. **Any manager can read any ticket** (#43). `GET /tickets/{id}` lets every `admin` or `manager`
   through without a company check (`app/router/events/ticket.py`). The frontend doesn't call it,
   but the route is live.

### 1.2 Design problems

6. **Roles are too coarse.** Inside their company a manager can do everything or nothing: no owner
   vs. staff split, no read-only access, and only an admin can add people to a company.
7. **Scoping is copy-pasted, and partly fail-open.** Twelve services have their own
   `_manager_scope_violation`; three routers check roles themselves (`products.py`, `order.py`,
   `events/ticket.py`), against the router/service split (`architecture.md` §2); five
   `scope_manager_*_page` functions return the unfiltered page for any role that isn't `manager`.
   `None` means "no company" in one place and "all companies" in another; #39 comes from that.
8. **Ownerless products are shared by every company by design.** Any manager may ship and see the
   orders of a product with no owning company (pinned by
   `test_ownerless_product_order_shippable_by_any_manager` and
   `test_manager_sees_ownerless_product_orders`), and those order rows carry the buyer's name and
   email. `POST /products/bulk_products`, open to every manager and unused by the frontend,
   creates exactly such products.
9. **No account management.** `POST /profile/make-admin` promotes but never demotes, and a promoted
   manager keeps their `company_id`. No user list, no deactivation, no role change, and refresh
   tokens stay alive when any of that should happen.
10. **No audit trail** for who changed a price, ran a draw or made someone an admin.
11. **Frontend.** Role strings are compared directly in about ten files. `/admin/*` and
    `/manager/*` are two parallel page trees (8 pairs, about 3,200 lines on the admin side; the
    admin copy started as the manager page plus a company picker, and the pairs now differ by about
    1,800 lines). The API sends no permission data, so the UI guesses from the role.

## 2. Goals, decisions and non-goals

**Goals:** one place that answers "may this user do X to this company's resource"; roles inside a
company; team management by email invitation, with an audit trail; the UI driven by the same
answers as the API; every staff route provably covered by a permission check.

### 2.1 Decisions (2026-12-08)

| Question | Decision | Consequence in this plan |
|---|---|---|
| Rename account type `manager` to `staff`? | **Keep `manager`** | No enum rename, no frontend string churn |
| May a `viewer` see buyers? | **No** | A separate `buyer.read` permission that viewers lack (§3.3); no field masking |
| Several companies per user? | **The lower-effort option: one company per user** | A `users.company_role` column instead of a memberships table (§3.2) |
| How do people join a company? | **Email invitation** | `company_invitations` and an accept flow (§3.7); admins invite a company's first owner the same way |

### 2.2 Non-goals

Each considered and left out on purpose (`CLAUDE.md` §7):

- **Roles editable at runtime** (role/permission tables plus an editor UI). Roles change with the
  code that enforces them; in code they are reviewable in a diff and testable as a matrix.
- **Postgres row-level security.** It would move the rules out of the service layer the rest of the
  codebase uses and needs a per-request tenant `SET` on pooled connections.
- **Several companies per user** (decision above). Moving a manager between companies is also out:
  remove them, then invite them again.
- **Inviting an email that already has an account.** v1 invitations create new manager accounts
  only (§3.7).
- **SSO, two-factor authentication.**
- **Merging the admin and manager consoles** is optional and last (F5), not needed for the RBAC
  goals.

## 3. Target model

### 3.1 Two axes: account type and company role

- **Account type**, `users.role`, values unchanged: `fan`, `manager`, `admin`. It still decides who
  may buy (the fan-only triggers, `database-design.md` §4.1, stay untouched).
- **Company role**, new `users.company_role`: `owner`, `editor` or `viewer`, set only on a
  `manager` with a `company_id`.

Admins have no company: they act on any company, choosing it explicitly.

### 3.2 Schema: two columns on `users`, not a new table

One company per user makes a memberships table pure overhead: an extra query or join on every
request (the auth path is where the pool ran out under load, `bugs.md` #38), a backfill, and a
later migration to drop `users.company_id`. Instead:

- `users.company_role company_role_enum NULL` (new).
- `users.company_id` stays, its foreign key becomes `ON DELETE RESTRICT`: a company with members
  can't be deleted, so the #39 state can no longer be reached by deleting a company.
- Two `CHECK` constraints make the invalid combinations unrepresentable:
  - `(company_id IS NULL) = (company_role IS NULL)`
  - `company_role IS NULL OR role = 'manager'` (a promoted admin can't keep a company)

  These are the first `CHECK` constraints in the schema. Single-row checks are the cheapest guard
  there is, and the codebase's preference for service-layer rules (`database-design.md` §4.1) is
  about cross-table invariants, which these aren't.

A `manager` with neither column set (today's orphans) is allowed by the constraints and denied by
authorization (§3.5). If several companies per user are ever needed, the path is a memberships
table backfilled from these two columns.

### 3.3 Permissions, defined in code

One enum in `app/authz/permissions.py`. **Company** permissions are checked against the resource's
company; **shared** permissions cover the lookup tables every company uses (`database-design.md`
§3.5, §3.6, §3.18), which have no company; **platform** permissions are admin-only.

| Permission | Kind | Covers today's routes |
|---|---|---|
| `console.read` | company | the `manager-*-page` reads, `/tickets/concert/{id}/sales`, `/products/{id}/sales`, `/analytics/concerts/{id}`: catalogue and aggregates, no buyer data |
| `buyer.read` | company | `/order/manager-orders-page`, `/lottery_entries/campaign/{id}`, `/lottery_entries/concert/{id}/results`, staff reads of `/tickets/{id}`: anything carrying a buyer's identity |
| `talent.manage` | company | idols, groups, idol positions, idol/group images |
| `event.manage` | company | concerts, performers, ticket types, lottery and direct-sale campaigns |
| `lottery.draw` | company | `PUT /concerts/lottery-draw/{id}` |
| `product.manage` | company | products (`add_with_detail`, update, image, activate, delete), album/merch details, album-genre links |
| `order.fulfil` | company | `PATCH /order/{id}/ship` |
| `members.manage` | company | invitations and team changes (§4, phase 3) |
| `audit.read` | company | the company's audit log |
| `lookup.manage` | shared | create and update idol colours, positions, genres (today: any manager) |
| `platform.companies` | platform | management company CRUD |
| `platform.users` | platform | user list, account type, deactivation, any company's team and invitations |
| `platform.catalog` | platform | categories, venues; deleting colours, positions, genres; ownerless products and their orders; `bulk_products` |
| `platform.tickets` | platform | admin ticket CRUD (`/tickets/add` etc.) |
| `platform.orders` | platform | `PATCH /order/update_shipping_status/{id}` |

### 3.4 Role → permission matrix

| Permission | admin | owner | editor | viewer | fan |
|---|---|---|---|---|---|
| `console.read` | ✅ any company | ✅ | ✅ | ✅ | ❌ |
| `buyer.read` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `talent.manage`, `event.manage`, `lottery.draw`, `product.manage`, `order.fulfil` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `lookup.manage` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `members.manage` | ✅ | ✅ | ❌ | ❌ | ❌ |
| `audit.read` | ✅ all | ✅ own company | ❌ | ❌ | ❌ |
| `platform.*` | ✅ | ❌ | ❌ | ❌ | ❌ |

`editor` is what a manager may do today, minus ownerless products and `bulk_products`
(phase 0.4), so the backfill (§4, M2) changes nobody's access to their own company. `owner` adds
invitations, team changes and the audit log. A `viewer` sees the console and the sales numbers,
never a buyer. Fan-side actions (cart, checkout, lottery entry) stay governed by the account type.

### 3.5 One authorization module: `app/authz/`

| File | Contents |
|---|---|
| `permissions.py` | the `Permission` enum, each member tagged company / shared / platform |
| `roles.py` | `ROLE_PERMISSIONS: dict[CompanyRole, frozenset[Permission]]`, `ADMIN_PERMISSIONS` |
| `principal.py` | `Principal(user_id, is_admin, company_id, company_role, permissions)`, built from a `Users` row by `Principal.from_user(user)`: no FastAPI import, so the Celery draw task builds one too |
| `scope.py` | `CompanyScope`: `AllCompanies`, `OnlyCompany(id)` or `NoCompany`. Never a bare `None` |
| `ownership.py` | one resolver per resource type (`company_of_concert`, `company_of_ticket_type`, `company_of_product`, …), replacing the `_company_id_for_*` / `_resolve_*` helpers spread over the services |
| `checks.py` | `authorize(principal, permission, company_id)` and `authorize_shared(principal, permission)`, both raising `ForbiddenError`; `scope_for(principal, permission, requested_company_id) -> CompanyScope` |
| `deps.py` | FastAPI side: `get_principal`, and `require(permission)` for the route gate |

Rules `checks.py` encodes once:

- Admins pass every check. For company-scoped lists they get `AllCompanies` unless they pass a
  `company_id`.
- A principal without a company gets `NoCompany` and fails every company check with a 403 coded
  `no_company` (#39, by construction).
- A company resource whose company can't be resolved (`company_of_product` returns `None`) belongs
  to the platform: only `platform.catalog` may read its buyer data or change it (#41, and the
  shared-ownerless design in §1.2 item 8).
- `authorize_shared` only asks whether the principal holds the permission at all; it is for the
  lookup tables, so the "no company means platform" rule never applies to them.
- `get_principal` rejects an inactive user with 401 (#42).
- Page filters are deny-by-default: the five `scope_manager_*_page` functions become one filter
  over a `CompanyScope`, so a new role sees nothing until the matrix grants it something.

Routers keep `Depends(require(Permission.X))` as a cheap first gate ("holds X somewhere"). Services
receive the `Principal` and call `authorize(...)` with the resource's company before touching
anything, and keep raising `ForbiddenError` (`app/exception/common.py`), so the router-side
`ServiceError` mapping stays as it is. The Celery draw task re-checks `lottery.draw` when it runs,
since the user's role may have changed since the request queued it.

Cached manager pages: the idol, group and event pages are cached once for all companies and
filtered afterwards, which keeps working with `CompanyScope`. The product pages are cached per
company, so their cache key comes from the scope (`all` or the company id); `NoCompany` is refused
before the cache is touched.

### 3.6 Lifecycles

- **Accounts:** deactivating sets `is_active = false` and revokes the user's refresh tokens (the
  same `revoked = true` update a password change already does). Changing account type or company
  role revokes them too. Access tokens need nothing: the user is read from the database on every
  request, so a change applies to the next one.
- **Companies:** `management_companies.is_active` for soft deactivation: a deactivated company's
  managers get 403 `company_inactive` on every staff route; its public pages are unchanged (decided
  2026-12-09). Hard delete only for an
  empty company (no concerts, no products, no members), else 409 `company_not_empty`.
  `concerts.company_id` becomes `ON DELETE RESTRICT` as the database backstop, because what it
  protects is money (`database-design.md` §4.1).
- **The last owner:** a company with members always keeps one `owner`. Changing a role, removing a
  member, deactivating, demoting or self-deleting (`DELETE /profile/delete`) the last owner is
  refused with 409 `last_owner`. Each of these locks the company row (`SELECT … FOR UPDATE`)
  before counting owners, so two owners demoting each other at the same time can't both succeed.

### 3.7 Invitations: `company_invitations` (new table)

| Column | Notes |
|---|---|
| `id` | UUID PK |
| `company_id` | FK `management_companies`, `ON DELETE CASCADE` |
| `email` | lower-cased |
| `company_role` | the role the new account will get |
| `token_hash` | SHA-256 of a random token, like refresh tokens (`bugs.md` #20); the token itself only travels in the email |
| `invited_by` | FK `users`, `ON DELETE SET NULL` |
| `expires_at` | 7 days after sending |
| `accepted_at`, `revoked_at` | at most one is set |

A partial unique index on `(company_id, email)` where neither `accepted_at` nor `revoked_at` is set:
one pending invitation per person per company. Re-sending revokes the old one and issues a new
token.

Flow:

1. An owner (`members.manage`) or an admin (`platform.users`) invites an email with a role. The
   response is the same whether or not the email already has an account, the same rule
   `reset_password_process` follows, so the endpoint can't be used to discover registered emails.
2. The email (a new `EmailTemplate`, sent through `dispatch_email` after the commit) links to
   `{FRONTEND_BASE_URL}/invite/accept?token=…`.
3. The accept page reads `GET /invitations/preview?token=…` (company name, role, email) and posts
   `POST /invitations/accept` with the token, a name and a password. Inside one transaction the
   invitation row is locked (`FOR UPDATE`), checked (pending, not expired) and marked accepted, and
   a `manager` account is created with the company and role, already verified (the link proved the
   address). Accepting twice, an expired token or a revoked one all give 400 `invitation_invalid`.
4. If the email has an account by then, accepting fails with 409 `email_in_use`: v1 does not
   convert existing accounts (a fan account has purchase history, which a manager account may not
   have, `database-design.md` §4.1).

Both public endpoints are rate-limited per IP. `POST /profile/create-manager` (an admin setting a
manager's password) is retired once invitations ship.

### 3.8 Audit log: `audit_events` (new table)

`id`, `occurred_at`, `actor_id`, `action` (e.g. `invitation.sent`, `invitation.accepted`,
`member.role_changed`, `user.deactivated`, `ticket_type.price_changed`, `lottery.drawn`,
`order.status_overridden`), `company_id` (nullable), `target_type`, `target_id`, `changes` (JSONB,
before/after of the changed fields only).

Written in the same transaction as the change, as `domain_events` is (`database-design.md` §10),
so it exists if and only if the change committed. Authorization-relevant actions only, not every
edit. Read by `platform.users` (everything) and `audit.read` (own company).

### 3.9 What the API tells the frontend

`GET /profile/me` gains:

```json
{
  "company": {"id": "…", "name": "…", "role": "editor"},
  "permissions": ["console.read", "buyer.read", "talent.manage", "…"]
}
```

`role` and `company_id` stay in the response. A 403 body carries `code` (`forbidden`,
`no_company`, `fan_only_purchase`) and, for `forbidden`, the missing `permission`.

## 4. Backend plan

### Phase 0: hotfixes (one small PR, before the redesign)

| Step | Change | Test |
|---|---|---|
| 0.1 | `require_manager_or_admin` rejects a manager with `company_id is None` (403 `no_company`), so `_scoped_company_id` and the `order.py` copy never see a manager's `None` | the §1.1 probe as an integration test: a deleted company's manager gets 403 on every manager page |
| 0.2 | `_user_from_token` returns `None` for an inactive user; login and refresh refuse one | inactive user: 401 on `/profile/me`, login and refresh refused |
| 0.3 | `ManagementCompanyService.delete_company` refuses a company with concerts, idols, groups or managers (409 `company_not_empty`); its products belong to its idols and groups, so they need no check of their own | delete with a paid ticket under it → 409, ticket and payment still there |
| 0.4 | ownerless products become platform-owned: only admins change them, attach an album/merch detail to them, see their orders or ship them; the manager console pages leave them out (the public store still lists them); `bulk_products` becomes admin-only | manager update/delete/activate/image/detail-attach → 403; ownerless products absent from the manager pages; the two ownerless-order tests (§1.2 item 8) rewritten to the new rule, as an intended change |
| 0.5 | `GET /tickets/{id}`: admin or the ticket's owner only (the frontend doesn't use it; phase 1 opens it to `buyer.read` on the ticket's company) | another company's manager → 403 |

Docs: #39–#43 fixed in `bugs.md`, one `project_status.md` §4 item, `database-design.md` §4 for the
ownerless rule.

### Phase 1: `app/authz` with no change in behaviour

1. Add the module (§3.5). `Principal.from_user` maps today's manager (with a company) to `editor`.
2. Unit tests: the matrix (§3.4) as a parametrised table; `scope_for` for every principal kind; the
   no-company, ownerless and shared-lookup rules.
3. Move one domain per PR, deleting its `_manager_scope_violation` and `scope_manager_*_page`:
   talent → events → marketplace → analytics. Move the role checks out of `products.py`,
   `order.py` and `events/ticket.py` into the services.
4. Replace `require_admin` / `require_manager_or_admin` with `require(Permission.X)` route by route,
   then delete the two old dependencies.
5. **Route coverage test:** walk `app.routes`; every route that depends on `get_current_user` must
   also depend on `require(...)` (recognised by a marker attribute on the dependency) or be on a
   short, explicit allowlist of the user's own routes (`/profile/me`, cart, own orders, …). A new
   endpoint without a permission fails CI.

`tests/integration/test_permissions.py` (69 tests) must pass unchanged through phase 1: that is the
proof it changes no behaviour.

### Phase 2: company roles

One concern per migration (`architecture.md` §4); the enum uses the idempotent
`DO $$ … EXCEPTION WHEN duplicate_object …` block.

| # | Migration | Notes |
|---|---|---|
| M1 | `company_role_enum`, `users.company_role` (nullable) | |
| M2 | data: `company_role = 'editor'` for every manager with a company; clear `company_id` on non-managers (promoted admins) | orphan managers keep both columns empty and stay denied |
| M3 | the two `CHECK` constraints (§3.2) | after M2, so existing rows satisfy them |
| M4 | `users.company_id` FK → `ON DELETE RESTRICT` | drop and re-add |
| M5 | `management_companies.is_active` | default `true` |
| M6 | `concerts.company_id` FK → `ON DELETE RESTRICT` | drop and re-add |
| M7 | drop `users.is_admin` | **later release**, once nothing writes it (`promote_admin` still does) |

Code: `Principal.from_user` reads `company_role`. Promoting to admin clears the company columns.

Decided while building (2026-12-09): `PATCH /management_companies/deactivate|activate/{id}`
(`platform.companies`) toggle M5's column, with the effect in §3.6; `POST /profile/create-manager`
takes an optional `company_role`, default `editor`, so admins can create owners and viewers before
phase 3's team management.

**Rollout step:** M2 makes everyone an `editor`, so no company has an owner yet and nobody can
invite. After deploying, an admin names one owner per company (`PATCH /admin/users/{id}`, phase 3).

### Phase 3: invitations, accounts and teams

| Route | Permission | Notes |
|---|---|---|
| `POST /companies/me/invitations` | `members.manage` | email + role (`owner`, `editor`, `viewer`) |
| `GET /companies/me/invitations` | `members.manage` | pending ones |
| `POST /companies/me/invitations/{id}/resend` | `members.manage` | new token, old one revoked |
| `DELETE /companies/me/invitations/{id}` | `members.manage` | revoke |
| `GET /companies/me/members` | `members.manage` | the team |
| `PATCH /companies/me/members/{user_id}` | `members.manage` | change company role; last-owner rule |
| `DELETE /companies/me/members/{user_id}` | `members.manage` | deactivates the account and revokes its refresh tokens; last-owner rule |
| `GET /invitations/preview?token=` | public, IP-limited | for the accept page |
| `POST /invitations/accept` | public, IP-limited | §3.7 |
| `GET /admin/users?q=&role=&company_id=&page=` | `platform.users` | paginated search |
| `PATCH /admin/users/{id}` | `platform.users` | `is_active`, `company_role`, promote to admin / demote to fan; revokes refresh tokens; an admin can't demote or deactivate themselves; last-owner rule |
| `POST /admin/companies/{id}/invitations` (+ list, resend, revoke) | `platform.users` | how a new company gets its first owner |

Removing a member deactivates the account rather than turning it into a fan: it was created as a
staff account, its email is taken, and keeping it lets the audit log keep pointing at a real user.
`POST /profile/make-admin` and `POST /profile/create-manager` stay for one release as thin aliases,
then go.

Decided while building (2026-12-09):
- **The last-owner rule, exactly:** a change that takes away a company's last active owner is
  refused while the company has other active members or a live (unexpired) invitation, or while
  that owner stays on with another role. So a lone owner may leave an otherwise empty company, a
  pending invitation keeps the owner in place (revoke it first), and a company that never had an
  owner is unaffected. Inviting, re-sending and accepting take the company row lock too, after the
  invitation row, so none of them can interleave with an owner leaving.
- Re-inviting an email whose invitation expired replaces it; a live one is 409
  `invitation_pending`. The pending list includes expired invitations (`is_expired`).
- `PATCH /admin/users/{id}` switches an account to `admin` or `fan` only; a manager account comes
  from an invitation. The members list includes removed (inactive) members.
- Accepting creates the account and doesn't log in: the accept page sends the invitee to login.

### Phase 4: audit log

M8 creates `audit_events`. `app/services/shared/audit.py` has `record(db, principal, action,
target, changes, company_id)`, added to the caller's session and never committed on its own.
Called from phase 3's endpoints, company changes, ticket type price changes, the lottery draw, the
shipping status override and admin ticket CRUD. Reads: `GET /admin/audit` (`platform.users`) and
`GET /companies/me/audit` (`audit.read`), paginated, filterable by action and target.

Decided while building (2026-12-09):
- `record(db, actor, action, target_type, target_id, *, company_id, changes)`; `changes` comes from
  `diff(before, after)`, the changed fields only. Written after every check that can refuse the
  change and only when something changes, so a refused or no-op request writes nothing.
- **No foreign keys** on `audit_events` (as the analytics facts): the log outlives its users,
  companies and rows. A `seq` identity orders the events of one transaction, which share
  `occurred_at`.
- Admin account changes write one event per kind of change; a re-send is one `invitation.resent`
  (old → new id); `invitation.accepted`'s actor is the account it created; a fan deleting their
  account isn't recorded; a shipping override is platform-wide (`company_id` null), since an order
  can hold several companies' products. The reads also filter by actor, and owners see an admin's
  changes to their company.
- Retention: 90 days, pruned by a daily job on the worker's Beat. Append-only is not enforced by
  the database (both decided 2026-12-09).

### Phase 5: contract and docs

- `/profile/me` adds `company` and `permissions`; the 403 body from §3.9.
- `api-spec.md`: every changed route's auth line names its permission.
- `database-design.md` §3.1 (the new columns and checks), §4 (§3.4's matrix replaces the role
  table), a section for invitations and the audit log.
- `architecture.md`: the `app/authz` module and how a new endpoint declares its permission.
- `project_status.md`: one item per phase as it lands.

Decided while building (2026-12-09): `company` also carries `is_active`, so the frontend can tell
"no permissions because the company is deactivated" from "no permissions". The gate's refusals
carry `permission` too (not only the services'). `api-spec.md` headings name the permission
instead of a role label, and a test checks them (EN and JP) against the route gates and the
legend's matrix against `app/authz/roles.py`.

## 5. Frontend plan (`i-dolly-frontend`)

The handoff to the frontend, with the backend done, is `docs/frontend-tasks/rbac-handoff.md`.

### F0: follow phase 0

- 403 `no_company`: a "your account is not attached to a company" page instead of an empty
  console. 401 for a deactivated account: the existing logout path.

### F1: permissions instead of role strings (needs phase 5's `/me`)

- `src/store/auth/user.js`: keep `company` and `permissions`; getters `can(permission)`, `isStaff`.
- `src/router/routes.js`: `meta.permission` instead of `meta.roles`; `checkAccessMiddleware` in
  `src/router/middlewares.js` checks it. `excludeRoles` stays for the fan-only pages (account type).
- Replace the role comparisons in `src/layout/Header.vue`, `src/components/UiHeaderDropdownMenu.vue`,
  `src/pages/auth/Login.vue`, `src/pages/account/AccountSettingsPage.vue`,
  `src/services/auth/auth.service.js` and `src/utils/fanOnly.js` with `can(...)` / `isStaff`. The
  fan-only checks in the cart, orders, tickets and lottery-entry stores stay on account type.
- Edit buttons and row actions render from `can(...)`. A viewer has no Orders or Lottery results
  entries in the menu (no `buyer.read`) and lands on the events console.
- Vitest: `can()` per role, the route guard.

**Built differently in two places:** `meta.roles` stays, as the account-type gate (every console
route lists `['manager', 'admin']`), with `meta.permission` checked on top of it; and `isStaff` is
the account type (`role` is `manager` or `admin`), not `can("console.read")`. A deactivated
company's manager holds no permission but is still staff: they must get the page saying why the
console is closed, and stay out of the fan-only flows.

### F2: invitations and team

- **Company › Members** (owner): the team with role changes and removal, pending invitations with
  resend and revoke, an invite form. Shows the `last_owner` refusal.
- **Accept page** `/invite/accept?token=` (public route): company, role and email from the preview,
  then name and password; handles `invitation_invalid` and `email_in_use`.
- Admin: the invite form for a company's first owner replaces
  `src/pages/admin/AdminManagerAccountFormPage.vue`.

### F3: admin users and audit log

- **Admin › Users:** search, deactivate/reactivate, company role, promote/demote.
- **Audit log:** a filterable table; an admin sees every company, an owner their own.

### F4: end-to-end tests

Playwright, one project per role (fan, viewer, editor, owner, admin): which menu entries appear,
which routes redirect, that a viewer's save is refused by the API and not only hidden, and the
invitation round trip (invite → accept → log in as the new member).

**Built as** two suites: the mocked Playwright suite covers each account's menus, redirects and
buttons (fan, viewer, editor, owner, admin); `e2e/live/rbac.live.spec.js` runs the flows against a
real backend (the invitation round trip, a viewer's 403 naming `buyer.read`, the last owner,
deactivating a company).

### F5 (optional, last): one console instead of two

`/console/*` with a `CompanyContext` (the admin's company picker, or the staff member's fixed
company), merging the pairs page by page on the manager page as the base (it carries more of the
behaviour: the manager event and product forms are about twice as long), then redirecting and
deleting `src/pages/admin`. The largest frontend item and not needed for any RBAC goal: it removes
duplication, nothing more.

**Built as planned:** every staff page is in `src/pages/console/` (`src/pages/manager` and
`src/pages/admin` are gone) and `/manager/*` and `/admin/*` redirect to the same path under
`/console/`. The company context is a store (`store/console.js`, the admin's pick, kept for the
tab's session) read through a mixin (`consoleCompany`: `companyId`, `ofCompany(rows)`); a staff
member's is their own company. Idols, groups and events wait for an admin's pick; products and
orders list every company until one is picked, then send `company_id`. The product form offers an
admin a platform product (no company, `POST /products/add_product`).

## 6. Order, size and dependencies

| Phase | Depends on | Size | Ships alone? |
|---|---|---|---|
| 0 hotfixes | — | S | yes, first |
| 1 authz module | — | M (one PR per domain) | yes, no behaviour change |
| 2 company roles | 1 | S | yes |
| 3 invitations, accounts, teams | 2 | M | yes |
| 4 audit log | 1 (better after 3) | S–M | yes |
| 5 contract and docs | 2 | S | with 3 |
| F0 | 0 | S | yes |
| F1 | 5 | M | yes |
| F2 | 3, F1 | M | yes |
| F3 | 3, 4, F1 | S–M | yes |
| F4 | F1–F3 | M | with F3 |
| F5 (optional) | F1 | L | page by page |

## 7. Rollout

Backend first, frontend behind it: `/profile/me` keeps `role` and `company_id`, so an older
frontend keeps working. After phase 2, an admin names one owner per company (§4, phase 2). Each
phase passes CI (migrations plus the full suite against Postgres) before merging.

## 8. Open questions

None. The four from v1 are answered in §2.1; the two from v2 were answered on 2026-12-08: an owner
may invite another `owner`, and invitations last 7 days.

## 9. Review of v1 (what changed and why)

Reviewing v1 against the code turned up the following; each is fixed in the sections above.

| # | Finding in v1 | Fix |
|---|---|---|
| 1 | **Contradiction:** colours, positions and genres were under company permissions, while "no company means platform-only" would have locked managers out of them | Shared permissions and `authorize_shared` (§3.3, §3.5) |
| 2 | **Phase 0.4 would have broken two things silently:** `bulk_products` creates ownerless products a manager could then no longer edit, and any manager seeing and shipping ownerless orders is deliberate today, pinned by two tests | `bulk_products` admin-only; the tests rewritten as an intended change (phase 0.4) |
| 3 | **Missed leak:** `GET /tickets/{id}` lets any manager read any ticket | `bugs.md` #43, phase 0.5 |
| 4 | Five `scope_manager_*_page` functions are fail-open for any non-manager role; v1 didn't list them | Deny-by-default page filter (§3.5) |
| 5 | The last-owner rule had no concurrency story: two owners demoting each other at once would leave none | Company row lock (§3.6) |
| 6 | The backfill makes everyone an editor, so no company could invite anyone; v1 didn't say who names owners | Rollout step (phase 2) |
| 7 | The Celery draw task builds its user outside FastAPI; v1's principal lived in a FastAPI dependency | `Principal.from_user`, re-checked when the task runs (§3.5) |
| 8 | Product pages are cached per company; v1 didn't say what the key becomes | Key from `CompanyScope` (§3.5) |
| 9 | With one company per user, the memberships table only added a join per request, a backfill and a drop migration | Two columns and two `CHECK` constraints (§3.2) |
| 10 | `order.read` gave viewers buyer names and emails, against decision 2 | `buyer.read` (§3.3) |
| 11 | `sales.read` was held by exactly the same roles as `console.read` | Merged |
| 12 | Merging the two consoles was in the critical path although no RBAC goal needs it | Optional, last (F5) |
| 13 | "Owner creates staff accounts directly" is replaced by decision 4 | Invitations (§3.7, phase 3, F2) |
| 14 | (v3) `POST /album_details/add` and `/merch_details/add` check only the attached idol's company, not who owns the product, so a manager could claim an ownerless product by attaching their own idol | Attaching a detail requires being allowed to change the product (phase 0.4) |
| 15 | (v3) Phase 0.4 kept ownerless products in the manager pages, where every edit button would answer 403 | The manager pages leave them out (phase 0.4) |
| 16 | (v3) The ship rule counts an ownerless product as every company's, so any manager could ship such an order | Only the product's own company, or an admin (phase 0.4) |

## Related

- `bugs.md` #39–#43 (phase 0), #20 (hashed tokens, reused for invitations), #38 (the auth path
  under load; why it should stay one query).
- `database-design.md` §4 (current role table), §4.1 (fan-only purchasing), §10 (the
  `domain_events` pattern the audit log follows).
- `architecture.md` §2 (router/service split, exceptions), §4 (migration conventions).
