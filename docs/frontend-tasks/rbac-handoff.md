# Frontend handoff: the authorization redesign (RBAC phases 0–5)

English | [日本語](rbac-handoff_JP.md)

Everything the frontend (`i-dolly-frontend`) needs from the backend's authorization redesign, in
one place. The backend is on `develop`; nothing is breaking, so the current frontend keeps working
while this lands. Plan: `docs/plans/rbac-redesign.md` (§5 is the frontend plan, F0–F5). Exact
request/response shapes: `docs/api-spec.md`. Per-phase detail: `rbac-phase-0.md` …
`rbac-phase-5.md` in this folder.

**Status (2026-12-09):** F0–F5 are built on `i-dolly-frontend`'s `feat/rbac-permissions` branch, not merged yet. Where it differs from
the steps below, the step says so.

## 1. What changed, in short

- **Two axes instead of one role string.** The account type stays (`role`: `admin`, `manager`,
  `fan`). A manager now also has a **company role**: `owner`, `editor` or `viewer`.
- **Permissions.** The backend checks permissions, not roles, and `GET /profile/me` lists the
  signed-in account's. The frontend should do the same: show a page, menu entry or button when the
  account holds the permission it needs.
- **Teams.** Owners invite people by email, change their role and remove them. Admins manage every
  account and can invite a company's first owner.
- **Companies** can be deactivated (their staff are locked out; public pages stay).
- **Audit log.** Changes to access and money are recorded; owners see their company's, admins
  everything. Kept 90 days.

## 2. Who holds what

| Permission | Allows | owner | editor | viewer | admin |
|---|---|---|---|---|---|
| `console.read` | staff pages, sales numbers, analytics (no buyer identities) | ✅ | ✅ | ✅ | ✅ |
| `buyer.read` | orders to ship, lottery entrants and results | ✅ | ✅ | ❌ | ✅ |
| `talent.manage` | idols, groups, idol positions | ✅ | ✅ | ❌ | ✅ |
| `event.manage` | concerts, performers, ticket types, campaigns | ✅ | ✅ | ❌ | ✅ |
| `lottery.draw` | run a concert's lottery draw | ✅ | ✅ | ❌ | ✅ |
| `product.manage` | products, album/merch details, genres on albums | ✅ | ✅ | ❌ | ✅ |
| `order.fulfil` | ship orders | ✅ | ✅ | ❌ | ✅ |
| `members.manage` | the team: invitations, roles, removal | ✅ | ❌ | ❌ | ✅ |
| `audit.read` | the company's activity log | ✅ | ❌ | ❌ | ✅ |
| `lookup.manage` | create/edit idol colours, positions, genres | ✅ | ✅ | ❌ | ✅ |
| `platform.companies` | admin › companies | ❌ | ❌ | ❌ | ✅ |
| `platform.users` | admin › users, any company's invitations, the whole audit log | ❌ | ❌ | ❌ | ✅ |
| `platform.catalog` | categories, venues, deleting lookups, ownerless products | ❌ | ❌ | ❌ | ✅ |
| `platform.tickets` | issuing/editing tickets by hand | ❌ | ❌ | ❌ | ✅ |
| `platform.orders` | overriding an order's shipping status | ❌ | ❌ | ❌ | ✅ |

The same table is in `api-spec.md` §0, checked against the code by a test. Every staff route's
heading in `api-spec.md` names the permission it needs (e.g. `POST /idols/add` 🔒 `talent.manage`).
Buying (cart, checkout, lottery entry, ticket purchase) is still decided by the account type: fans
only.

## 3. `GET /profile/me`

```json
{
  "id": "…", "name": "…", "email": "…", "role": "manager",
  "company_id": "…", "company_role": "viewer",
  "company": {"id": "…", "name": "Nova Entertainment", "role": "viewer", "is_active": true},
  "permissions": ["console.read"]
}
```

- `permissions`: all of them for an admin; the company role's for a manager; `[]` for a fan.
- `company.is_active: false` (deactivated company): `permissions` is `[]`. Show "Your company's
  account is deactivated. Contact an administrator." instead of an empty console.
- Read it after login and on app start; read it again after any 403 `forbidden` (the account's
  role may have just changed: role changes end the user's sessions, so the next refresh fails and
  the existing logout path runs).

## 4. Errors to handle

Every error body is `{"detail", "code"}`. Branch on `code`, translate it (en/ja), don't parse
`detail`.

| `code` | Status | Where | Suggested UI |
|---|---|---|---|
| `forbidden` (+ `permission`) | 403 | any staff route | "You need the {permission} permission"; reload `/profile/me` |
| `other_company` | 403 | another company's or the platform's record, with a permission the caller holds | "This belongs to another company (or to the platform)"; nothing to reload |
| `no_company` | 403 | staff routes, for a manager without a company; `/companies/me/*` for an admin | full-page message, not a repeating toast |
| `company_inactive` | 403 / 409 | staff routes of a deactivated company (403); inviting to one (409) | full-page message / "Reactivate the company first" |
| `last_owner` | 409 | role change, removal, deactivation, promote/demote, self-delete of a company's last owner | "Name another owner first (or revoke the pending invitations if nobody else is left)" |
| `invitation_pending` | 409 | inviting an email that has a live invitation | offer Resend on that row |
| `invitation_invalid` | 400 | accept page | "This invitation link is invalid or has expired. Ask for a new one." |
| `email_in_use` | 409 | accepting | "An account with this email already exists. Ask an administrator." |
| `cannot_change_self` | 400 | admin › users | "You can't demote or deactivate yourself" |
| `not_company_staff` | 400 | admin › users | "Only a company's staff have a company role" |
| `company_not_empty` | 409 | deleting a company | "This company has concerts, idols, groups or managers. Deactivate it instead." |
| `fan_only_purchase` | 403 | staff account buying | unchanged |

## 5. Work to do, in order

Each step is independent of the backend now; the order is what the screens depend on.

### F0: the phase 0 fixes (`rbac-phase-0.md`)
Translations for `no_company` and `company_not_empty`; nothing else.

### F1: permissions instead of role strings (`rbac-phase-5.md`)
- Store `company` and `permissions` from `/profile/me`; getters `can(permission)` and `isStaff`.
  As built, `isStaff` is the account type (`role` is `manager` or `admin`), not
  `can("console.read")`: a deactivated company's manager holds no permission but is still staff
  (they get the page saying why the console is closed, and stay out of the fan-only flows).
- Routes: `meta.permission` on every staff route, checked by the route guard. As built,
  `meta.roles` stays as the account-type gate (`['manager', 'admin']`) under it. Fan-only pages
  keep `excludeRoles` (account type).
- Menus, buttons and row actions render from `can(...)`. A viewer has no Orders or Lottery results
  entries and no edit buttons, and lands on the events console.
- Handle `forbidden` + `permission`, `company_inactive`, `company.is_active`.

| Page | Permission |
|---|---|
| Console: idols/groups/concerts/products lists, sales, analytics | `console.read` |
| Orders to ship (`/order/manager-orders-page`), lottery results | `buyer.read` |
| Create/edit idols, groups, positions | `talent.manage` |
| Create/edit concerts, ticket types, campaigns, performers | `event.manage` |
| "Run lottery draw" button | `lottery.draw` |
| Create/edit products, album/merch details | `product.manage` |
| "Ship" button | `order.fulfil` |
| Team (members, invitations) | `members.manage` |
| Team › Activity | `audit.read` |
| Admin › Companies | `platform.companies` |
| Admin › Users, Admin › Audit log | `platform.users` |
| Admin › Categories, Venues | `platform.catalog` |

### F2: invitations and team (`rbac-phase-3.md`)
- **Accept page** `/invite/accept?token=…` (public): `GET /invitations/preview` → company, role,
  email; form (name, password 6–128) → `POST /invitations/accept` → login with the email filled in.
- **Team page** (owners): members (`GET /companies/me/members`, role dropdown → `PATCH`, Remove →
  `DELETE`; inactive members greyed out) and invitations (`GET /companies/me/invitations`, Expired
  badge from `is_expired`, Resend, Revoke; Invite form → `POST`).
- A 403 right after changing your own role is expected (no longer an owner): reload `/profile/me`.

### F3: admin users, companies and the audit log (`rbac-phase-2.md`, `rbac-phase-3.md`, `rbac-phase-4.md`)
- **Admin › Users:** `GET /admin/users` (search `q`, filters `role`, `company_id`, pagination) and
  row actions through `PATCH /admin/users/{id}`: Deactivate/Reactivate, company role ("Make
  owner"), Make admin / Make fan.
- **Admin › Companies:** Deactivate / Reactivate, and on a company's page its invitations
  (`/admin/companies/{id}/invitations`: list, invite, resend, revoke).
- **Team › Activity** (`GET /companies/me/audit`) and **Admin › Audit log** (`GET /admin/audit`):
  a table of `occurred_at`, `actor_name` ("Deleted account" when `null` with an `actor_id`,
  "System" when both are `null`), `action` (translated), `changes` as "field: before → after";
  filters by action, target, actor (and company for admins). Events are kept 90 days.
- **Remove** the "Create manager" page (`POST /profile/create-manager`) and the "Make admin" screen
  (`POST /profile/make-admin`): both still work but are deprecated and go in the next release.
  Invitations and Admin › Users replace them.

### F4: end-to-end tests
Viewer sees no buyer data and no edit buttons; owner invites → invitee accepts → logs in with the
invited role; last owner can't step down; admin deactivates a company → its staff see the
deactivated message.

### F5: one console at `/console/*` (built)
The manager and admin consoles are one set of pages; `/manager/*` and `/admin/*` redirect to the
same path under `/console/`. A staff member works on their own company; an admin picks one,
kept for the tab's session. Links in emails or other docs should use these URLs:

| Page | URL | Permission |
|---|---|---|
| Idols, groups, events, products (lists and forms) | `/console/idols`, `/console/groups`, `/console/events`, `/console/products` (`/new`, `/:id/edit`) | `console.read` (forms: the `*.manage`) |
| Event and product sales | `/console/events/:id/sales`, `/console/products/:id/sales` | `console.read` |
| Lottery results, orders | `/console/events/:id/lottery-results`, `/console/orders` | `buyer.read` |
| Team, its activity (own company only) | `/console/team`, `/console/activity` | `members.manage`, `audit.read` |
| Companies, a company's invitations | `/console/companies`, `/console/companies/:id/invitations` | `platform.companies`, `platform.users` |
| Users, audit log | `/console/users`, `/console/audit` | `platform.users` |
| Console closed (no company, or a deactivated one) | `/console/unavailable` | — |

## 6. Trying it locally

- `make seed` (or `make seed-ja`) creates an admin (`admin@example.com`), one **owner** per company
  (`manager.nova@example.com`, `manager.starlight@example.com`, `manager.kuroyuri@example.com`) and
  fans (`alex.fan@example.com`, …), all with `SEED_PASSWORD` (default `Password123!`).
- To get an editor or a viewer: as the admin, `PATCH /admin/users/{id}` `{"company_role":
  "viewer"}` on a seeded manager, or as an owner invite a new email. With `DEBUG=true` the worker
  logs emails instead of sending them, so the invitation link is in its log ("DEV EMAIL").
- After deploying to an existing database, phase 2's migration made every manager an `editor`, so
  no company has an owner until an admin names one (Admin › Users › Make owner).

## 7. Not changing for the frontend

`role`, `company_id` and `company_role` stay in `/profile/me` and every user response; the existing
role checks keep working until F1 replaces them. Public pages, the fan flows and every other route
are unchanged.
