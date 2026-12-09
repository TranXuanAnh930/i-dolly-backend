# Frontend task: company roles and company deactivation (RBAC redesign, phase 2)

English | [日本語](rbac-phase-2_JP.md)

**Backend change:** phase 2 of `docs/plans/rbac-redesign.md` (branch `feat/rbac-phase-2-company-roles`).
**Type:** not breaking. Every existing manager is an `editor`, with the same access as before.

- **`/profile/me`** returns `company_role`: `"owner"`, `"editor"`, `"viewer"`, or `null` for anyone
  but a manager with a company. A `viewer` gets 403 on every write and on the orders and lottery
  results pages; hiding those for a viewer is F1 (permissions instead of role strings). Until then
  a viewer only sees the refusal.
- **403 `company_inactive`** on any manager route: the manager's company was deactivated by an
  admin. Add a translation (en/ja), e.g. "Your company's account is deactivated. Contact an
  administrator." Show it like `no_company`: in place of the page, not as a repeating toast.
- **Admin › Companies:** each company now has `is_active`. Add Deactivate / Reactivate actions
  (`PATCH /management_companies/deactivate/{id}`, `/activate/{id}`) and show the state.
- **Admin › Create manager** (`src/pages/admin/AdminManagerAccountFormPage.vue`): optionally add a
  `company_role` select (owner / editor / viewer); leaving it out creates an editor.
