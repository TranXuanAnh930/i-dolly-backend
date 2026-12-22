# Frontend task: the audit log (RBAC redesign, phase 4)

English | [日本語](rbac-phase-4_JP.md)

**Backend change:** phase 4 of `docs/plans/rbac-redesign.md` (branch `feat/rbac-phase-4-audit-log`).
Routes, the action table and shapes: `docs/api-spec.md` §2 `Audit log`.
**Type:** not breaking; two new read-only pages. The rest of F3.

- **Team page › Activity (owners only):** `GET /companies/me/audit?action=&target_type=&target_id=&actor_id=&page=&limit=`.
  A table, newest first: time (`occurred_at`), who (`actor_name`, or "Deleted account" when it's
  `null` and `actor_id` isn't, "System" when both are), what (`action`, translated), and the
  changes (`changes` as "field: before → after"; a creation shows only "after", a deletion only
  "before"). Filters: action, member (`target_id` of a user, or `actor_id`). Pagination with
  `count`. A member row on the team page can link to its history (`target_type=user&target_id=…`).
- **Admin › Audit log (new page):** `GET /admin/audit`, the same table plus a company column and a
  company filter (`company_id`); events with `company_id: null` are platform-wide ("Platform").
- **Errors:** `403` on `/companies/me/audit` for editors and viewers: hide the tab unless
  `company_role` is `"owner"` (F1 replaces this check with permissions). `422` only for a bad
  filter value.
- **Translations (en/ja):** the action names in the table (e.g. `member.role_changed` "Changed a
  member's role" / 「メンバーのロールを変更」), field names in `changes`, "System", "Deleted
  account", "Platform".
