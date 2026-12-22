# Frontend task: access hotfixes (RBAC redesign, phase 0)

English | [日本語](rbac-phase-0_JP.md)

**Backend change:** `docs/bugs.md` #39–#43 (branch `fix/rbac-phase-0`), phase 0 of
`docs/plans/rbac-redesign.md` (F0 there).
**Type:** not breaking for fans. Managers lose access to ownerless products, on purpose.

- **403 `no_company`** can now come from any manager route, for a manager account whose company was
  deleted. Add a translation (en/ja), e.g. "Your account isn't attached to a company. Contact an
  administrator." On the manager pages, show it in place of the empty table rather than as a
  toast that repeats on every request.
- **Deactivated accounts:** their requests get 401 and refresh fails, which the existing logout
  path already handles. Login answers `invalid_credentials`, as for a wrong password: nothing to do.
- **409 `company_not_empty`** on `DELETE /management_companies/delete/{id}` (admin companies page).
  Add a translation, e.g. "This company has concerts, idols, groups or managers, so it can't be
  deleted." (Don't suggest removing them: soft-deleted ones still count.) It used to fail with a
  generic 500.
- **Ownerless products** (no album/merch detail) no longer appear on a manager's products and
  orders pages, and managers get 403 if they reach one anyway. Admin pages are unchanged: ownerless
  products are still listed with whichever company the admin picks.
- `GET /tickets/{id}` and `POST /products/bulk_products` are unused by the frontend; nothing to do.
