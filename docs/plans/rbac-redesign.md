# Redesign plan: authorization (roles, company membership, permissions)

English | [日本語](rbac-redesign_JP.md)

**Status:** proposed (2026-12-08). Nothing below is built yet. Phase 0 fixes four bugs found while
surveying the current design (`bugs.md` #39–#42) and can ship on its own, before the redesign.

Covers both repositories: this backend and `i-dolly-frontend` (Vue 3 + Pinia).

## 1. Where it stands

Three roles live in one column, `users.role` (`fan` / `manager` / `admin`), plus
`users.company_id` for managers. Routers gate with `require_admin` or `require_manager_or_admin`
(`app/deps/auth.py`), and each service checks the company itself.

### 1.1 Verified problems

Each of these was checked against the current `develop` (`81a1172`): the first by running it
against Postgres, the other three by reading the code and the foreign keys.

1. **A manager whose company is deleted sees every company's orders and products** (`bugs.md`
   #39). `users.company_id` is `ON DELETE SET NULL`, the role stays `manager`, and
   `_scoped_company_id` (`app/router/marketplace/products.py`) and its copy in
   `app/router/marketplace/order.py` turn a manager's `None` into the admin meaning of `None`,
   which is "every company". Checked with a probe test: before the company is deleted, company B's
   order and album are hidden from the manager of company A; afterwards both are visible, with fan
   order data included.
2. **Deleting a company deletes paid tickets and payments** (#40). `concerts.company_id` cascades,
   then `ticket_types` → `tickets` → `payments`. Album/merch detail rows are set to `NULL`, so the
   company's products become "ownerless".
3. **Any manager can edit an ownerless product** (#41). `ProductService._manager_scope_violation`
   returns "no violation" when a product has no owning company. Combined with #40, the deleted
   company's catalogue is open to every manager on the platform.
4. **`users.is_active` is never checked** (#42). A deactivated account still logs in and passes
   every dependency. There is also no endpoint that deactivates anyone.

### 1.2 Design problems

5. **Roles are too coarse.** A manager can do everything inside their company or nothing. There is
   no owner vs. staff split, no read-only access for someone who only needs sales numbers, and a
   company cannot manage its own team: only an admin creates manager accounts.
6. **Scoping is copy-pasted.** Twelve services each have their own `_manager_scope_violation`, and
   three routers check roles themselves (`products.py`, `order.py`, `events/ticket.py`), which
   breaks the router/service split (`architecture.md` §2). `None` means "no company" in one place
   and "all companies" in another; #39 comes straight from that.
7. **No account management.** `POST /profile/make-admin` can promote but never demote, and a promoted
   manager keeps their `company_id`. There is no user list, no deactivation, no role change and no
   company reassignment, and refresh tokens are left alive when any of that should happen.
8. **No audit trail.** Nobody can answer "who changed this price", "who ran this draw" or "who
   made this person an admin".
9. **Frontend.** Role strings are compared directly in about ten files (`'manager'`, `'admin'`).
   `/admin/*` and `/manager/*` are two parallel page trees: 8 pairs, about 3,200 lines on the admin
   side, where the admin copy is the manager page plus a company picker, and the two have since
   drifted apart (about 1,800 changed lines between the pairs). The API sends no permission data,
   so the UI cannot tell what a user may do; it can only guess from the role.

## 2. Goals and non-goals

**Goals:** one place that answers "may this user do X to this company's resource"; roles inside a
company; account and team management with an audit trail; the UI driven by the same answers as the
API; every staff route provably covered by a permission check.

**Non-goals for this plan** (each considered, each left out on purpose, `CLAUDE.md` §7):

- **Roles editable at runtime** (role/permission tables plus an editor UI). Roles change with the
  code that enforces them; keeping them in code makes them reviewable in a diff and testable as a
  matrix, and saves building an editor nobody needs here.
- **Postgres row-level security.** Strong, but it moves the rules out of the service layer the rest
  of the codebase uses and complicates the connection pool (a per-request `SET` of the tenant).
  Revisit only if a second consumer reads the database directly.
- **Several companies per user in the UI.** The schema allows it (§3.2); v1 enforces one.
- **Email invitations.** v1 lets an owner create a staff account directly, as an admin creates a
  manager today. An invite flow (token, accept page) can come later.
- **SSO and two-factor authentication.**

## 3. Target model

### 3.1 Two axes: account type and company role

- **Account type**, `users.role`, unchanged values: `fan`, `manager`, `admin`. It still decides who
  may buy (the fan-only triggers, `database-design.md` §4.1, keep working untouched). `manager`
  now just means "a staff account of some company"; what it may do comes from its membership.
- **Company role**, on a new `company_memberships` row: `owner`, `editor` or `viewer`.

Admins have no membership: they act on any company, choosing it explicitly.

### 3.2 `company_memberships` (new table)

| Column | Notes |
|---|---|
| `id` | UUID PK |
| `user_id` | FK `users`, `ON DELETE CASCADE` |
| `company_id` | FK `management_companies`, `ON DELETE CASCADE`: losing the company ends the membership, which then denies everything (the opposite of #39) |
| `role` | `company_role_enum`: `owner` / `editor` / `viewer` |
| `created_at`, `created_by` | `created_by` FK `users`, `ON DELETE SET NULL` |

Unique `(user_id, company_id)`, plus a unique index on `user_id` alone for v1's "one company per
user". Dropping that second index later is all multi-company needs on the backend.

Rules kept in the service layer, as elsewhere in this codebase: only `manager` accounts get
memberships; a company with members keeps at least one `owner`.

### 3.3 Permissions, defined in code

One enum, `app/authz/permissions.py`:

| Permission | Covers today's routes |
|---|---|
| `console.read` | the `manager-*-page` reads, lottery entries/results, event and product sales pages |
| `talent.manage` | idols, groups, idol positions, idol/group images, colour/position create and update |
| `event.manage` | concerts, performers, ticket types, lottery and direct-sale campaigns |
| `lottery.draw` | `PUT /concerts/lottery-draw/{id}` |
| `product.manage` | products, album/merch details, genre create and album-genre links, product images |
| `order.read` | `GET /order/manager-orders-page` |
| `order.fulfil` | `PATCH /order/{id}/ship` |
| `sales.read` | sales pages, `GET /analytics/concerts/{id}` |
| `members.manage` | the new membership endpoints (§4, phase 3) |
| `audit.read` | the company's audit log |
| `platform.companies` | management company CRUD |
| `platform.users` | user list, account type, deactivation, any company's memberships |
| `platform.catalog` | categories, venues; deleting genres, colours and positions; ownerless products |
| `platform.tickets` | admin ticket CRUD (`/tickets/add` etc.) |
| `platform.orders` | `PATCH /order/update_shipping_status/{id}` |

### 3.4 Role → permission matrix

| Permission | admin | owner | editor | viewer | fan |
|---|---|---|---|---|---|
| `console.read` | ✅ any company | ✅ | ✅ | ✅ | ❌ |
| `talent.manage` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `event.manage` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `lottery.draw` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `product.manage` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `order.read` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `order.fulfil` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `sales.read` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `members.manage` | ✅ | ✅ | ❌ | ❌ | ❌ |
| `audit.read` | ✅ all | ✅ own company | ❌ | ❌ | ❌ |
| `platform.*` | ✅ | ❌ | ❌ | ❌ | ❌ |

`editor` is exactly what a manager may do today, so the backfill (§4, M2) changes nobody's access.
`owner` adds team management and the audit log. Fan-side actions (cart, checkout, lottery entry)
stay governed by the account type, not by this matrix.

### 3.5 One authorization module: `app/authz/`

| File | Contents |
|---|---|
| `permissions.py` | the `Permission` enum |
| `roles.py` | `ROLE_PERMISSIONS: dict[CompanyRole, frozenset[Permission]]`, `PLATFORM_PERMISSIONS` for admins |
| `principal.py` | `Principal(user, is_admin, company_id, company_role, permissions)`, built once per request |
| `scope.py` | `CompanyScope`: `AllCompanies`, `OnlyCompany(id)`, or `NoCompany`. Never a bare `None` |
| `ownership.py` | one resolver per resource type: `company_of_concert`, `company_of_ticket_type`, `company_of_product`, … (today scattered as `_company_id_for_*` / `_resolve_*` in each service) |
| `checks.py` | `authorize(principal, permission, company_id)` raising `ForbiddenError`, and `scope_for(principal, permission, requested_company_id) -> CompanyScope` |
| `deps.py` | FastAPI side: `get_principal`, and `require(permission)` for the coarse route gate |

Rules `checks.py` encodes once:

- Admins pass every check; for company-scoped reads they get `AllCompanies` unless they pass a
  `company_id`.
- A `manager` account without a membership gets `NoCompany` and fails every company check, with a
  403 coded `no_company` (fixes #39 by construction).
- A resource without an owning company (`company_id is None`) belongs to the platform: only
  `platform.catalog` may change it (fixes #41).
- `get_principal` rejects an inactive user with 401 (fixes #42).

Routers keep `Depends(require(Permission.X))` as a cheap first gate. Services receive the
`Principal` and call `authorize(principal, Permission.X, ownership.company_of_...(db, id))` before
touching anything. Services keep raising `ForbiddenError` (`app/exception/common.py`), so the
router-side `ServiceError` mapping stays as it is.

### 3.6 Lifecycles

- **Accounts:** deactivating sets `is_active = false` and revokes the user's refresh tokens.
  Changing account type or membership also revokes them. Access tokens need no revocation: the
  principal is read from the database on every request, so a change applies to the next request.
- **Companies:** `management_companies.is_active` (soft deactivation hides the company and its
  content, as products and idols already do). Hard delete only for an empty company: no concerts,
  no products, no members; otherwise 409 `company_not_empty`. `concerts.company_id` becomes
  `ON DELETE RESTRICT` as the database backstop, since what it protects is money, the reason this
  codebase uses database-level guards at all (`database-design.md` §4.1).

### 3.7 Audit log: `audit_events` (new table)

`id`, `occurred_at`, `actor_id`, `action` (e.g. `membership.created`, `user.deactivated`,
`ticket_type.price_changed`, `lottery.drawn`, `order.status_overridden`), `company_id` (nullable),
`target_type`, `target_id`, `changes` (JSONB: before/after of the changed fields only).

It is written in the same transaction as the change, the same way `domain_events` is
(`database-design.md` §10), so it exists if and only if the change committed. It records
authorization-relevant actions only, not every edit. Reads: `platform.users` sees everything,
`audit.read` sees its own company.

### 3.8 What the API tells the frontend

`GET /profile/me` gains:

```json
{
  "membership": {"company_id": "…", "company_name": "…", "role": "editor"},
  "permissions": ["console.read", "talent.manage", "…"]
}
```

`role` and `company_id` stay in the response during the transition (§7). A 403 body carries
`code` (`forbidden`, `no_company`, `fan_only_purchase`) and, for `forbidden`, the missing
`permission`, so the UI can explain the refusal.

## 4. Backend plan

### Phase 0: hotfixes (one small PR, independent of the redesign)

| Step | Change | Test |
|---|---|---|
| 0.1 | `require_manager_or_admin` rejects a manager with `company_id is None` (403 `no_company`); `_scoped_company_id` and the `order.py` copy can then never see a manager's `None` | the probe from §1.1 as an integration test: manager of a deleted company gets 403 on every manager page |
| 0.2 | `_user_from_token` returns `None` for an inactive user; login refuses an inactive user | inactive user: 401 on `/profile/me`, login refused |
| 0.3 | `ManagementCompanyService.delete_company` refuses a company with concerts, products or managers (409 `company_not_empty`) | delete with a paid ticket under it → 409, ticket and payment still there |
| 0.4 | ownerless products: managers may read them but not change them | manager update/delete/activate on an ownerless product → 403 |

Docs: mark #39–#42 fixed in `bugs.md`, add a `project_status.md` §4 item.

### Phase 1: `app/authz` with no change in behaviour

1. Add the module (§3.5), with `Principal` built from the **current** columns (`users.role`,
   `users.company_id`), mapping today's manager to `editor`.
2. Unit tests: the whole matrix (§3.4) as a parametrised table, `scope_for` for every principal
   kind, and the ownerless and no-company rules.
3. Move one domain per PR, deleting that domain's `_manager_scope_violation` as it goes:
   talent → events → marketplace → analytics. Move the role checks out of `products.py`,
   `order.py` and `events/ticket.py` into the services.
4. Replace `require_admin` / `require_manager_or_admin` with `require(Permission.X)` route by route,
   then delete the two old dependencies.
5. **Route coverage test:** walk `app.routes`; every route that depends on `get_current_user` must
   also depend on `require(...)` or appear on a short, explicit allowlist of user-scoped routes
   (`/profile/me`, cart, own orders, …). A new endpoint without a permission then fails CI instead of
   relying on someone remembering.

The existing 69 tests in `tests/integration/test_permissions.py` must pass unchanged throughout:
they are the proof that phase 1 changes no behaviour.

### Phase 2: memberships

Migrations, one concern each (`architecture.md` §4), enum created with the idempotent
`DO $$ … EXCEPTION WHEN duplicate_object …` block:

| # | Migration | Notes |
|---|---|---|
| M1 | create `company_role_enum` and `company_memberships` | indexes from §3.2 |
| M2 | backfill: one `editor` membership per `manager` with a `company_id` | managers without a company get none, so they stay denied as after 0.1 |
| M3 | `management_companies.is_active` | default `true` |
| M4 | `concerts.company_id` → `ON DELETE RESTRICT` | drop and re-add the FK |
| M5 | drop `users.company_id` | **separate release**, after the code stops reading it |
| M6 | drop `users.is_admin` | already deprecated, nothing should read it by then |

Code: `get_principal` reads the membership instead of `users.company_id` (deployed after M2).
`UserService.create_manager_user` creates the user and an `owner` membership in one transaction:
the first account of a company is its owner.

### Phase 3: account and team management API

| Route | Permission | Notes |
|---|---|---|
| `GET /admin/users?q=&role=&company_id=&page=` | `platform.users` | paginated search |
| `PATCH /admin/users/{id}` | `platform.users` | `role` and `is_active`; demoting to `fan` deletes the membership; revokes refresh tokens; an admin cannot demote or deactivate themselves |
| `POST /admin/companies/{id}/members` | `platform.users` | add an existing manager account |
| `GET /companies/me/members` | `members.manage` | the owner's team |
| `POST /companies/me/members` | `members.manage` | create a staff account in the owner's own company (`ManagerCreate` without `company_id`) |
| `PATCH /companies/me/members/{membership_id}` | `members.manage` | change role; refuse removing the last owner (409 `last_owner`) |
| `DELETE /companies/me/members/{membership_id}` | `members.manage` | same last-owner rule; the account loses access at once |

`POST /profile/make-admin` and `POST /profile/create-manager` remain as thin aliases for one release,
then go.

### Phase 4: audit log

M7 creates `audit_events`. `app/services/shared/audit.py` with `record(db, principal, action,
target, changes, company_id)` added to the caller's session, never committed on its own. Called
from: phase 3's endpoints, company changes, ticket type price changes, the lottery draw, the
shipping status override, admin ticket CRUD. Reads: `GET /admin/audit` (`platform.users`) and
`GET /companies/me/audit` (`audit.read`), paginated, filterable by action and target.

### Phase 5: contract and docs

- `/profile/me` adds `membership` and `permissions`; the 403 body shape from §3.8.
- `api-spec.md`: every changed route's auth line names its permission.
- `database-design.md` §4: replace the role table with §3.4's matrix; §3.1: the memberships table.
- `architecture.md`: the `app/authz` module and how a new endpoint declares its permission.
- `project_status.md`: one item per phase as it lands.

## 5. Frontend plan (`i-dolly-frontend`)

### F0: follow phase 0

- On 403 `no_company`: show a "your account is not attached to a company" page instead of an empty
  console. On 401 for a deactivated account: the existing logout path.

### F1: permissions instead of role strings (needs phase 5's `/me`)

- `src/store/auth/user.js`: keep `membership` and `permissions`; getters `can(permission)`,
  `isStaff`, `companyId`.
- `src/router/routes.js`: `meta.permission: 'event.manage'` instead of `meta.roles`;
  `src/router/middlewares.js` (`checkAccessMiddleware`) checks it. `excludeRoles` stays for the
  fan-only pages, since that is about account type.
- Replace the direct role comparisons in `src/layout/Header.vue`,
  `src/components/UiHeaderDropdownMenu.vue`, `src/pages/auth/Login.vue`,
  `src/pages/account/AccountSettingsPage.vue`, `src/services/auth/auth.service.js` and
  `src/utils/fanOnly.js` with `can(...)` / `isStaff`. The fan-only checks in the cart, orders,
  tickets and lottery-entry stores stay on account type.
- Buttons and row actions render from `can(...)`: a viewer sees the console without edit buttons.
- Vitest: `can()` against fixtures for each role, and the route guard.

### F2: one console instead of two

- New `/console/*` routes with a `CompanyContext` (a small store): for an admin it is the company
  picker that already sits at the top of every `Admin*Page`; for staff it is fixed to their
  membership.
- Merge the pairs one at a time, keeping the manager page as the base (it carries more of the
  behaviour: the manager event and product forms are about twice as long), with the company picker added for admins: idols, groups, events, products and their
  forms, then orders and the sales and lottery-results pages.
- Redirect `/manager/*` and `/admin/*` to `/console/*` for one release, then delete the
  `src/pages/admin` copies.

### F3: new pages

- **Admin › Users:** search, account type, deactivate/reactivate, company membership.
- **Company › Members** (owner): list, create a staff account, change role, remove; shows the
  last-owner refusal.
- **Audit log:** a table with filters; the admin sees all companies, an owner their own.

### F4: end-to-end tests

Playwright, one project per role (fan, viewer, editor, owner, admin): which menu entries appear,
which routes redirect, and that a viewer's attempt to save is refused by the API, not only hidden
by the UI.

## 6. Order, size and dependencies

| Phase | Depends on | Size | Ships alone? |
|---|---|---|---|
| 0 hotfixes | — | S | yes, do it first |
| 1 authz module | — | M (one PR per domain) | yes, no behaviour change |
| 2 memberships | 1 | M | yes |
| 3 management API | 2 | M | yes |
| 4 audit log | 1 (better after 3) | S–M | yes |
| 5 contract and docs | 2 | S | with 3 |
| F0 | 0 | S | yes |
| F1 | 5 | M | yes |
| F2 | F1 | L | page by page |
| F3 | 3, 4, F1 | M | yes |
| F4 | F1–F3 | M | with F3 |

## 7. Rollout

Backend first, frontend behind it. `/profile/me` keeps `role` and `company_id` until F1 has shipped,
so a frontend that has not updated keeps working. M5 (dropping `users.company_id`) waits until
nothing reads it, in a later release than M2. Every phase runs through CI (migrations plus the full
suite against Postgres) before merging.

## 8. Open questions

1. Keep the account type value `manager`, or rename it `staff` (`ALTER TYPE … RENAME VALUE`, plus
   every frontend string)? This plan keeps `manager`: less churn, and the company role now carries
   the meaning.
2. Should a `viewer` see buyer details (name, shipping address) on the orders page, or only order
   lines and totals?
3. Several companies per user in v1 or later? Later needs only the index drop (§3.2) and a company
   switcher in `CompanyContext`.
4. Email invitations instead of an owner setting a staff password directly?

## Related

- `bugs.md` #39–#42 (phase 0).
- `database-design.md` §4 (current role table), §4.1 (fan-only purchasing), §10 (the
  `domain_events` pattern the audit log follows).
- `architecture.md` §2 (router/service split, exceptions), §4 (migration conventions).
