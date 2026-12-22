# Frontend task: invitations, company teams and admin users (RBAC redesign, phase 3)

English | [日本語](rbac-phase-3_JP.md)

**Backend change:** phase 3 of `docs/plans/rbac-redesign.md` (branch `feat/rbac-phase-3-teams`).
Routes, shapes and errors: `docs/api-spec.md` §2 (`Company team`, `Invitations`, `Admin users`).
**Type:** not breaking. `POST /profile/make-admin` and `POST /profile/create-manager` still work
for one release; move off them in this task. This is F2 and F3 of the plan, minus the audit log.

- **Accept page (public), `/invite/accept?token=…`:** the link in the invitation email. On load,
  `GET /invitations/preview?token=…` → show the company, role and email (read-only). The form takes
  a name and a password (6–128) and posts `POST /invitations/accept`; on `201`, go to login with the
  email filled in. `400` `invitation_invalid`: "This invitation link is invalid or has expired. Ask
  the person who invited you to send a new one." `409` `email_in_use`: "An account with this email
  already exists. Ask an administrator for help." Both replace the form.
- **Team page (owners only):** show it when `/profile/me`'s `company_role` is `"owner"` (F1 replaces
  this check with permissions). Members (`GET /companies/me/members`): name, email, role dropdown
  (`PATCH /companies/me/members/{id}`), Remove behind a confirmation (`DELETE`), inactive members
  greyed out with no actions. Pending invitations (`GET /companies/me/invitations`): email, role,
  expiry, an "Expired" badge when `is_expired`, Resend and Revoke. An "Invite member" form (email +
  role, `POST /companies/me/invitations`).
- **Errors on the team page:** `409` `last_owner`: "Name another owner first (or revoke the pending
  invitations if nobody else is left)." `409` `invitation_pending`: offer Resend on the existing
  row. A `403` after changing your own role is expected (you're no longer an owner): reload
  `/profile/me` and leave the page.
- **Admin › Users (new page):** `GET /admin/users?q=&role=&company_id=&page=&limit=`, a table with a
  search box, role and company filters, pagination (`count`). Row actions through `PATCH
  /admin/users/{id}`: Deactivate / Reactivate (`is_active`), company role for managers
  (`company_role`), Make admin / Make fan (`role`). Errors: `400` `cannot_change_self`, `400`
  `not_company_staff`, `409` `last_owner`. Replace the make-admin screen with this page.
- **Admin › Company › Invitations:** on the company detail page, the same invitation list and form
  through `/admin/companies/{id}/invitations` (+ `/{invitation_id}/resend`, `DELETE
  /{invitation_id}`). This replaces Admin › Create manager
  (`src/pages/admin/AdminManagerAccountFormPage.vue`): remove that page. `409` `company_inactive`:
  "Reactivate the company before inviting anyone."
- **After deploying:** no company has an owner yet. An admin opens Admin › Users, filters by company
  and picks Make owner (`{"company_role": "owner"}`) for one manager per company.
- **Translations (en/ja):** the codes above (`invitation_invalid`, `email_in_use`,
  `last_owner`, `invitation_pending`, `cannot_change_self`, `not_company_staff`,
  `company_inactive` as 409) and the role names owner / editor / viewer.
