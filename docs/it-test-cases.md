# Integration test cases: the unreleased changes on dev

English | [日本語](it-test-cases_JP.md)

Manual integration tests to run on the dev deployment (Render API and worker, Supabase, the
frontend built from `i-dolly-frontend`'s `develop`) before the release that ships what is under
*Unreleased* in `CHANGELOG.md`. Written 2026-12-09 and updated 2026-12-12, for `develop` at
`7783643` (backend) and `3b8ff6a` (frontend): the authorization redesign (backend phases 0–5,
frontend F0–F5, one console at `/console/*`, the `other_company` refusal) and the other
unreleased changes (analytics and its page, the unpaid-win sweep, #37, #38).

The automated suites already prove the logic (`test-coverage.md`, CI, and the frontend's mocked
and live Playwright suites). These cases check what only a real deployment shows: the migrations
and scheduled jobs on dev, real emails and links, the deployed frontend against the deployed API,
two domains and their cookies, and the data that was on dev before the migration.

## 1. Before you start

- **URLs.** `{FRONTEND}` and `{API}` in the steps are the dev frontend and API. The API cases use
  Swagger at `{API}/docs`: copy the account's bearer token from DevTools (the `Authorization`
  header of any API request) and use **Authorize**.
- **Builds.** Backend `develop` at `7783643` or later, frontend `develop` at `3b8ff6a` or later,
  migration head `1a6d3f8c2b47`.
- **Inboxes.** About six addresses you can read (plus-addresses of one mailbox work): inbox 1 to 6
  in the steps. Invitations to `@example.com` can't be opened unless the dev worker logs emails
  (`DEBUG=true`, the `DEV EMAIL` line).
- **Database access.** DEP-01, DEP-08, TEAM-10, UNR-05 and UNR-06 need the Render shell or Supabase SQL.
- **Recording results.** Copy the cases into a sheet with a Result column (Pass, Fail, Blocked)
  and a bug link per case; a failure goes to `bugs.md` with its case id.

| Alias | Email | Company | Role | How you get it |
|---|---|---|---|---|
| ADMIN | `admin@example.com` | — | admin | seeded |
| OWNER-A | `manager.nova@example.com` | Nova Entertainment | owner | seeded (DEP-05 if dev's data predates the change) |
| OWNER-B | `manager.starlight@example.com` | Starlight Media | owner | seeded (as OWNER-A) |
| OWNER-C | `manager.kuroyuri@example.com` | Kuroyuri Records | owner | seeded (as OWNER-A) |
| EDITOR-A | inbox 1 | Nova Entertainment | editor | TEAM-01, TEAM-02 |
| VIEWER-A | inbox 2 | Nova Entertainment | viewer | TEAM-03 |
| FAN | `alex.fan@example.com` | — | fan | seeded |

Seeded accounts use `SEED_PASSWORD` (`Password123!` by default).

**Run order:** Deploy → Team (it creates EDITOR-A and VIEWER-A) → Auth and Permissions → Console →
Admin → Audit → API → Regression → Other unreleased changes. A case's **Needs** names the cases it
depends on.

## 2. Summary

| Area | Cases | P1 | What it checks |
|---|---|---|---|
| Deployment and data (`DEP-`) | 10 | 6 | The new code, migrations, scheduled jobs and emails are really live on dev. |
| Invitations and teams (`TEAM-`) | 21 | 9 | Owners invite, change roles and remove members; the last-owner rule. |
| Login and profile (`AUTH-`) | 8 | 5 | Each account's permissions, where it lands, deactivation, sessions ending on a role change. |
| Permissions in the UI (`PERM-`) | 19 | 16 | What each account sees and may do, each domain's writes as an editor, typed URLs, another company's records. |
| The one console (F5) (`CON-`) | 22 | 11 | Old URL redirects, the admin's company picker, platform products, cancel and draw. |
| Admin users and companies (`ADM-`) | 15 | 8 | Users page, company deactivation, a new company's first owner, the deprecated routes. |
| Audit log (`AUD-`) | 10 | 3 | The owner's activity, the admin's whole log, each audited action. |
| API refusals (`API-`) | 19 | 13 | Refusals in every domain (viewer, another company, platform-only routes, #41, #43), checked in Swagger. |
| Regression (`REG-`) | 15 | 6 | The fan flows and the rest of the app still work. |
| Other unreleased changes (`UNR-`) | 18 | 8 | Analytics and its page, the unpaid-win sweep, #37, #38 and the busy message. |
| **Total** | **157** | **85** | |

## 3. Cases

### 3.1 Deployment and data

#### DEP-01 · Database migrations are at head

`P1` · Ops · **Account:** — · **Needs:** Access to the Render shell or the Supabase SQL editor

**Steps**

1. On the dev API host (Render shell) run: alembic current (or in Supabase SQL: select version_num
   from alembic_version)

**Expected:** Shows 1a6d3f8c2b47 (head), the audit_events migration. alembic heads shows the same
single head.

#### DEP-02 · API and worker run the new code

`P1` · Ops · **Account:** — · **Needs:** Dev API and worker redeployed from develop (backend 7783643
or later)

**Steps**

1. Open {API}/docs.
2. Look for GET /admin/users, GET /admin/audit, POST /invitations/accept, GET /companies/me/members.
3. Open the Celery worker's log since its last start.

**Expected:** All four routes are listed. The worker started with its embedded beat, and the beat
schedule includes prune-audit-events (the 90-day audit cleanup).

#### DEP-03 · Frontend runs the new build

`P1` · UI · **Account:** OWNER-A · **Needs:** Dev frontend deployed from develop (3b8ff6a or later)

**Steps**

1. Open the dev frontend and log in.
2. DevTools › Network › the GET /profile/me response.

**Expected:** After login the address bar shows /console/events. The /profile/me response has the
keys company and permissions.

#### DEP-04 · Every manager has a company role

`P1` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Console › Users.
2. Filter Account type = Manager.

**Expected:** Every manager shows Owner, Editor or Viewer. If dev's data predates the migration, all
show Editor and no company has an owner: run DEP-05. A database seeded after the change already has
one owner per company.

#### DEP-05 · Name one owner per company

`P1` · UI · **Account:** ADMIN · **Needs:** Only if DEP-04 found companies without an owner

**Steps**

1. Console › Users, filter Company = Nova Entertainment.
2. On manager.nova@example.com choose Make owner.
3. Repeat for Starlight Media (manager.starlight) and Kuroyuri Records (manager.kuroyuri).

**Expected:** Each shows Owner. When that manager logs in again, the header has a Team link.

#### DEP-06 · Invitation emails reach testers

`P1` · Ops · **Account:** OWNER-A · **Needs:** Resend configured on dev, or access to the worker log

**Steps**

1. Send an invitation (TEAM-01).
2. Check the test inbox. If the dev worker runs with DEBUG=true, look for the DEV EMAIL line in the
   worker log instead.

**Expected:** The email arrives. Its link is {FRONTEND}/invite/accept?token=… on the dev frontend,
not localhost (FRONTEND_BASE_URL is set for dev).

#### DEP-07 · Session survives a token refresh on dev

`P2` · UI · **Account:** any · **Needs:** —

**Steps**

1. Log in.
2. Wait until the access token has expired (ACCESS_TOKEN_EXPIRE_MINUTES, 15 by default), then
   reload.

**Expected:** Still logged in (the refresh cookie works across the two dev domains). No CORS errors
in the browser console.

#### DEP-08 · Data already on dev after the migrations

`P2` · Ops · **Account:** — · **Needs:** Supabase SQL access

**Steps**

1. In Supabase SQL: select is_active, count(*) from management_companies group by 1;
2. select role, company_role, is_admin, count(*) from users group by 1, 2, 3;

**Expected:** Step 1: every existing company is active. Step 2: managers have a company_role (none
null while they have a company); is_admin is true for admins only (the deprecated column is kept in
step with role).

#### DEP-09 · People logged in before the deploy

`P2` · UI · **Account:** OWNER-A, FAN · **Needs:** Coordinate with the deploy

**Steps**

1. Before the frontend deploy, log in as OWNER-A and FAN in two browsers.
2. After the deploy, reload each.

**Expected:** Each page loads (no blank page or endless spinner). OWNER-A has the owner menu at
/console/… (or is sent to login once and then has it); FAN keeps the fan menu.

#### DEP-10 · Invitation email content

`P2` · UI · **Account:** OWNER-A · **Needs:** TEAM-01

**Steps**

1. Open the email from TEAM-01.

**Expected:** Subject "You're invited to join a team on I-Dolly". It names Nova Entertainment and
the role, has the link, and says it expires in 7 days.

### 3.2 Invitations and teams

#### TEAM-01 · Owner invites an editor

`P1` · UI · **Account:** OWNER-A · **Needs:** Nova has an owner (DEP-04/05)

**Steps**

1. Team › Invite: email = inbox 1, role = Editor › Invite.

**Expected:** A row appears under pending invitations with role Editor and an expiry 7 days out
(INVITATION_EXPIRE_DAYS). The invitation email arrives (DEP-06).

#### TEAM-02 · Invitee accepts, then logs in (creates EDITOR-A)

`P1` · UI · **Account:** new user · **Needs:** TEAM-01

**Steps**

1. Open the link in inbox 1's email.
2. Check what the page shows.
3. Enter a name and a password of 6+ characters; submit.
4. Log in with that email and password.

**Expected:** Step 2: company Nova Entertainment, role Editor and the email, read-only. Step 3: the
login page opens with the email filled in. Step 4: lands on /console/events with the editor menu.
OWNER-A's Team lists the new member; the invitation has left the pending list.

#### TEAM-03 · Invite and accept a viewer (creates VIEWER-A)

`P1` · UI · **Account:** OWNER-A, new user · **Needs:** —

**Steps**

1. Repeat TEAM-01 and TEAM-02 with inbox 2 and role Viewer.

**Expected:** The new account has the viewer menu (Idols, Groups, Events, Products only).

#### TEAM-04 · A used invitation link no longer works

`P1` · UI · **Account:** logged out · **Needs:** TEAM-02

**Steps**

1. Open the link from TEAM-02 again.

**Expected:** "This invitation link is invalid or has expired…" and no form.

#### TEAM-05 · Password rule on the accept page

`P3` · UI · **Account:** new user · **Needs:** —

**Steps**

1. Invite inbox 3 (any role), open the link.
2. Submit a 5-character password.

**Expected:** Refused with a message on the field; no account is created and the link still works.

#### TEAM-06 · Second invitation to the same email

`P2` · UI · **Account:** OWNER-A · **Needs:** TEAM-05's invitation pending

**Steps**

1. Invite inbox 3 while its invitation is still pending.

**Expected:** Refused with the "already has a pending invitation" message, pointing to Resend. Still
one row for inbox 3.

#### TEAM-07 · Resend replaces the link

`P2` · UI · **Account:** OWNER-A · **Needs:** TEAM-06

**Steps**

1. Resend inbox 3's invitation.
2. Open the old email's link, then the new one.

**Expected:** A new email arrives and the expiry moves forward. The old link says invalid; the new
link shows the accept form.

#### TEAM-08 · Revoke an invitation

`P2` · UI · **Account:** OWNER-A · **Needs:** TEAM-07

**Steps**

1. Revoke inbox 3's invitation.
2. Open its latest link.

**Expected:** The row is gone. The link says invalid.

#### TEAM-09 · Accepting with an email that already has an account

`P2` · UI · **Account:** OWNER-A · **Needs:** REG-02 done with inbox 4

**Steps**

1. Invite inbox 4 (a fan registered in REG-02).
2. Open the link and submit.

**Expected:** The invitation is sent like any other (it doesn't reveal that the email is
registered). Accepting shows "An account with this email already exists…"; the fan account is
unchanged.

#### TEAM-10 · Expired invitation

`P3` · UI · **Account:** OWNER-A · **Needs:** Supabase SQL access

**Steps**

1. Invite inbox 5.
2. In Supabase set its expires_at in company_invitations to yesterday.
3. Reload Team; open the link; then Resend.

**Expected:** Step 3: the row shows an Expired badge and the link says invalid. Resend sends a
working link.

#### TEAM-11 · Change a member's role

`P1` · UI · **Account:** OWNER-A · **Needs:** TEAM-02

**Steps**

1. Change EDITOR-A to Viewer.
2. Change EDITOR-A back to Editor.

**Expected:** Each change saves in place. Activity shows two "member role changed" rows, e.g.
Company role: editor → viewer. (What EDITOR-A sees: AUTH-05.)

#### TEAM-12 · Remove a member

`P1` · UI · **Account:** OWNER-A · **Needs:** —

**Steps**

1. Invite inbox 6 as Viewer; accept (a throwaway member).
2. Remove it: dismiss the confirmation once, then confirm.
3. Log in as inbox 6.

**Expected:** Dismiss: nothing changes. Confirm: the member stays listed, greyed and marked removed,
with no actions. Step 3: login fails as for a wrong password.

#### TEAM-13 · The last owner can't step down

`P1` · UI · **Account:** OWNER-A · **Needs:** TEAM-02

**Steps**

1. With OWNER-A the only owner and EDITOR-A still on the team, change OWNER-A's own role to Editor.

**Expected:** Refused: "Name another owner first…". The dropdown goes back to Owner and the Team
link stays.

#### TEAM-14 · Hand over, then step down

`P2` · UI · **Account:** OWNER-A · **Needs:** TEAM-02

**Steps**

1. Make EDITOR-A Owner.
2. Change OWNER-A's own role to Editor.
3. Restore: as EDITOR-A make OWNER-A Owner again, and EDITOR-A Editor.

**Expected:** Steps 1–2 succeed. After step 2 OWNER-A is sent to the console home and loses the Team
link. Step 3 puts the accounts back for later cases.

#### TEAM-15 · Invite as owner

`P3` · UI · **Account:** OWNER-A · **Needs:** —

**Steps**

1. Invite a fresh inbox as Owner; accept; log in.

**Expected:** The new account has the Team link and can invite.

#### TEAM-16 · A pending invitation counts against the last-owner rule

`P1` · UI · **Account:** IT Test Co's owner · **Needs:** ADM-09

**Steps**

1. As IT Test Co's owner (ADM-09), the only member, invite a fresh inbox.
2. Change your own role to Editor.
3. Revoke the invitation; change your role to Editor again.

**Expected:** Step 2: refused, "Name another owner first (or revoke the pending invitations…)". Step
3: allowed, since nobody else is left; the account loses Team. (ADMIN can make it owner again.)

#### TEAM-17 · Email addresses are compared without case

`P2` · UI · **Account:** OWNER-A · **Needs:** —

**Steps**

1. Invite Inbox7@… (capital I).
2. Invite inbox7@… (lower case).

**Expected:** Step 2 is refused as already pending: there is one row, in lower case.

#### TEAM-18 · An invitation stops working while its company is deactivated

`P1` · UI · **Account:** ADMIN, OWNER-C · **Needs:** —

**Steps**

1. OWNER-C invites a fresh inbox.
2. ADMIN deactivates Kuroyuri Records; open the link.
3. ADMIN reactivates it; open the link again; accept.

**Expected:** Step 2: "invalid or has expired", no form. Step 3: the form shows and the account
joins Kuroyuri (the invitation was never revoked).

#### TEAM-19 · A removed member's open session ends

`P2` · UI · **Account:** OWNER-A, a throwaway member · **Needs:** —

**Steps**

1. A throwaway member is logged in in browser 2.
2. OWNER-A removes them.
3. Browser 2: reload.

**Expected:** Step 3: sent to login, and logging in fails as for a wrong password.

#### TEAM-20 · Invite form validation

`P3` · UI · **Account:** OWNER-A · **Needs:** —

**Steps**

1. Invite "not-an-email".
2. Invite with the email field empty.

**Expected:** Both refused before anything is sent; no row, no email.

#### TEAM-21 · Accept page in Japanese

`P2` · UI · **Account:** new user · **Needs:** TEAM-04, TEAM-09

**Steps**

1. Switch to 日本語; open a valid invitation link, then a used one, then accept with an email that
   has an account.

**Expected:** The company/role panel, the form and the invalid and email-in-use messages are all in
Japanese; role names are translated.

### 3.3 Login and profile

#### AUTH-01 · /profile/me lists each account's permissions

`P1` · API · **Account:** ADMIN, OWNER-A, EDITOR-A, VIEWER-A, FAN · **Needs:** TEAM-02, TEAM-03

**Steps**

1. Log in as each account.
2. DevTools › Network › GET /profile/me.

**Expected:** permissions — ADMIN: all 15. OWNER: 10 (the editor's 8 plus members.manage,
audit.read). EDITOR: console.read, buyer.read, talent.manage, event.manage, lottery.draw,
product.manage, order.fulfil, lookup.manage. VIEWER: console.read only. FAN: empty. company is null
for ADMIN and FAN; for a manager it is {id, name, role, is_active: true}.

#### AUTH-02 · Where each account lands after login

`P1` · UI · **Account:** all five · **Needs:** —

**Steps**

1. Log in from /login as each account.

**Expected:** ADMIN → /console/companies. OWNER, EDITOR, VIEWER → /console/events. FAN → /events.

#### AUTH-03 · /settings sends staff to their console

`P3` · UI · **Account:** OWNER-A, ADMIN · **Needs:** —

**Steps**

1. Open /settings.

**Expected:** OWNER-A → /console/events. ADMIN → /console/companies.

#### AUTH-04 · A deactivated account can't log in

`P1` · UI · **Account:** ADMIN, FAN · **Needs:** —

**Steps**

1. Keep FAN logged in in browser 2.
2. ADMIN: Console › Users › Deactivate on FAN.
3. Browser 2: reload.
4. Log in as FAN.
5. ADMIN: Reactivate; log in as FAN.

**Expected:** Step 3: sent to login. Step 4: the same message as a wrong password. Step 5: login
works.

#### AUTH-05 · A role change ends the member's sessions

`P1` · UI · **Account:** OWNER-A, EDITOR-A · **Needs:** TEAM-02

**Steps**

1. EDITOR-A logged in in browser 2.
2. OWNER-A changes EDITOR-A to Viewer (Team).
3. Browser 2: reload; log in again.
4. OWNER-A sets EDITOR-A back to Editor.

**Expected:** Step 3: the reload sends EDITOR-A to login (the session was ended). After logging in,
only the viewer menu and no Add or Edit buttons.

#### AUTH-06 · Company deactivated while its staff are logged in

`P1` · UI · **Account:** ADMIN, OWNER-C · **Needs:** —

**Steps**

1. OWNER-C is on /console/events in browser 2.
2. ADMIN deactivates Kuroyuri Records.
3. Browser 2: click Idols, then reload.
4. ADMIN reactivates; browser 2 reloads.

**Expected:** Step 3: the console-closed page ("your company's account is deactivated"), not a
logout and not a repeating error toast. Step 4: the console is back (a new login may be needed).

#### AUTH-07 · Staff don't get the fan-only pages

`P2` · UI · **Account:** OWNER-A, ADMIN · **Needs:** —

**Steps**

1. Open the header's More menu.
2. Type /history, /contact, /about.
3. Account settings.

**Expected:** Step 1: no History, Contact or About. Step 2: each lands on the console home. Step 3:
password change is there, the shipping-address form is not.

#### AUTH-08 · A manager changes their password

`P2` · UI · **Account:** EDITOR-A · **Needs:** TEAM-02

**Steps**

1. Account settings › change the password.
2. Reload; log out; log in with the new password.

**Expected:** Step 2: still logged in after the reload; the new password works and the editor menu
is unchanged.

### 3.4 Permissions in the UI

#### PERM-01 · Viewer's menu

`P1` · UI · **Account:** VIEWER-A · **Needs:** TEAM-03

**Steps**

1. Log in; look at the header menu.

**Expected:** Idols, Groups, Events, Products only. No Orders, Team, Companies, Users or Audit log.

#### PERM-02 · Viewer sees no write actions

`P1` · UI · **Account:** VIEWER-A · **Needs:** TEAM-03

**Steps**

1. Open Idols, Groups, Events, Products.

**Expected:** No Add buttons. Rows have no Edit, Deactivate, Reactivate or Cancel event. Event and
product rows still have View sales.

#### PERM-03 · Viewer's typed URLs are redirected

`P1` · UI · **Account:** VIEWER-A · **Needs:** TEAM-03

**Steps**

1. Type each in the address bar: /console/orders, /console/idols/new, /console/events/{an event
   id}/lottery-results, /console/team.

**Expected:** Each lands on /console/events without showing the refused page's data.

#### PERM-04 · Viewer's write is refused by the API, not only hidden

`P1` · API · **Account:** VIEWER-A · **Needs:** TEAM-03

**Steps**

1. Copy VIEWER-A's bearer token (DevTools › any API request › Authorization).
2. {API}/docs › Authorize with it.
3. Call PATCH /idols/activate/{a Nova idol id}, then GET /order/manager-orders-page.

**Expected:** Both 403. Bodies: {"code":"forbidden","permission":"talent.manage"} and
{"code":"forbidden","permission":"buyer.read"}. Nothing changes.

#### PERM-05 · Editor's menu and actions

`P1` · UI · **Account:** EDITOR-A · **Needs:** TEAM-02

**Steps**

1. Log in; open each console page.

**Expected:** Menu: Idols, Groups, Events, Products, Orders. No Team, Companies, Users or Audit log.
Add, Edit, Deactivate, Cancel event and Ship are offered.

#### PERM-06 · Editor can't open Team or Activity

`P1` · UI · **Account:** EDITOR-A · **Needs:** TEAM-02

**Steps**

1. Type /console/team, then /console/activity.

**Expected:** Both land on /console/events.

#### PERM-07 · Owner's menu

`P1` · UI · **Account:** OWNER-A · **Needs:** —

**Steps**

1. Log in; open Team.

**Expected:** The editor's menu plus Team. The Team page links to Activity.

#### PERM-08 · Admin's menu

`P1` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Log in; read the menu.
2. Type /console/team and /console/activity.

**Expected:** Idols, Groups, Events, Products, Orders, Companies, Users, Audit log. No Team. Step 2:
both land on /console/companies.

#### PERM-09 · A fan has no console

`P1` · UI · **Account:** FAN · **Needs:** —

**Steps**

1. Type /console/events, /console/companies, /manager/events.

**Expected:** Each lands on /events with the fan menu.

#### PERM-10 · Logged-out visitor

`P2` · UI · **Account:** logged out · **Needs:** —

**Steps**

1. Open /console/events.
2. Log in as OWNER-A.

**Expected:** Step 1: the login page. Step 2: lands in the console.

#### PERM-11 · Another company's records

`P1` · UI · **Account:** OWNER-A, OWNER-B · **Needs:** —

**Steps**

1. As OWNER-A note a Nova idol id and event id.
2. Log in as OWNER-B; check Idols and Events.
3. Open /console/idols/{Nova idol id}/edit; change the name; Save.

**Expected:** Step 2: only Starlight's rows. Step 3: the form doesn't load the Nova idol, and Save
is refused with "This belongs to another company (or to the platform), so you can't open or change
it." (API code other_company), not a "You need the … permission" message. The Nova idol is unchanged
(check as OWNER-A).

#### PERM-12 · Staff can't buy

`P1` · UI · **Account:** OWNER-A, ADMIN · **Needs:** —

**Steps**

1. Open the Store and an on-sale event.
2. Try Add to cart, Buy ticket, Enter lottery.

**Expected:** Buying isn't offered, or is refused with the fans-only message. No cart item, order,
ticket or lottery entry is created.

#### PERM-13 · A refusal names the missing permission

`P2` · UI · **Account:** OWNER-A, EDITOR-A · **Needs:** TEAM-02. Do it within the access token's
lifetime (15 min by default)

**Steps**

1. EDITOR-A opens an idol's edit form and leaves it open.
2. OWNER-A changes EDITOR-A to Viewer.
3. EDITOR-A, without reloading, clicks Save.
4. Repeat in Japanese (日本語).
5. OWNER-A sets EDITOR-A back to Editor.

**Expected:** Step 3: a message naming the missing permission ("You need the … permission"); the
console then refreshes the account and the edit buttons disappear. Step 4: the same message in
Japanese.

#### PERM-14 · Editor manages idols and groups (talent.manage)

`P1` · UI · **Account:** EDITOR-A · **Needs:** TEAM-02

**Steps**

1. Add an idol with a photo, a group, a colour and a date of birth.
2. Edit it; replace the photo.
3. Deactivate it, then reactivate.
4. Add a group; edit it; deactivate and reactivate it.

**Expected:** Every step saves and the lists show the change; the public Members and Groups pages
follow (deactivated ones hidden).

#### PERM-15 · Editor manages events (event.manage)

`P1` · UI · **Account:** EDITOR-A · **Needs:** TEAM-02

**Steps**

1. Add an event (venue, date, doors, capacity).
2. Edit its title and date while it is Scheduled.
3. Add a direct-sale ticket type with a campaign, and a lottery ticket type with a campaign.

**Expected:** Each step saves; the event form lists the ticket types and their campaigns; the public
event page shows the tiers.

#### PERM-16 · An on-sale event locks its date and capacity

`P2` · UI · **Account:** EDITOR-A · **Needs:** TEAM-02

**Steps**

1. Set a test event to On sale; save.
2. Edit it again.
3. In {API}/docs, PUT /concerts/update/{id} with a new event_datetime.

**Expected:** Step 2: date, doors and capacity are disabled. Step 3: 403. Setting the status to
Cancelled and saving unlocks them on the next edit.

#### PERM-17 · Editor manages products (product.manage)

`P1` · UI · **Account:** EDITOR-A · **Needs:** TEAM-02

**Steps**

1. Add a merch product for a Nova group, with an edition and a colour.
2. Edit an album's release date, track count and format.
3. Replace a product image.
4. Deactivate and reactivate a product.

**Expected:** Each step saves; the edit form opens with the saved details; the Store follows.

#### PERM-18 · Only paid orders can be shipped

`P1` · UI · **Account:** EDITOR-A, FAN · **Needs:** TEAM-02

**Steps**

1. FAN leaves one order unpaid (start PayPal checkout and close the tab) and pays another.
2. EDITOR-A opens Orders.

**Expected:** The paid order has Ship; the unpaid one shows "Awaiting payment" and no Ship.

#### PERM-19 · Viewer reads sales but not buyers

`P1` · UI · **Account:** VIEWER-A · **Needs:** TEAM-03, a few purchases

**Steps**

1. Events › View sales on an event with sales.
2. Products › View sales on a sold product.

**Expected:** Both pages load with the sales numbers (console.read). Neither shows a link to the
lottery results or buyer details.

### 3.5 The one console (F5)

#### CON-01 · Old manager URLs redirect

`P1` · UI · **Account:** OWNER-A · **Needs:** —

**Steps**

1. Open /manager/events, /manager/products, /manager/team.

**Expected:** Each opens the same page under /console/ (the address bar changes to /console/…).

#### CON-02 · Old admin URLs redirect, keeping the query

`P1` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Open /admin/companies.
2. Open /admin/users?q=nova.

**Expected:** Step 1: /console/companies. Step 2: /console/users?q=nova.

#### CON-03 · The removed Create manager page

`P3` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Open /admin/companies/{a company id}/managers/new.

**Expected:** The not-found page (invitations replace this page).

#### CON-04 · Admin picks a company for Idols, Groups, Events

`P1` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Log in fresh.
2. Open Idols, then Groups, then Events.

**Expected:** Each shows the Company picker and "Select a company above to manage its …". No table
and no Add button until a company is picked.

#### CON-05 · The picked company holds across pages and reloads

`P1` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. On Idols pick Starlight Media.
2. Open Groups, Events, Products, Orders.
3. Reload.
4. Log out, log in again.

**Expected:** Steps 2–3: the picker shows Starlight Media and only Starlight's rows are listed
(Products and Orders also include platform products). Step 4: the picker is empty again.

#### CON-06 · Admin's Products: every product, then the picked company's

`P1` · UI · **Account:** ADMIN · **Needs:** CON-10 done, so a platform product exists

**Steps**

1. Products with no company picked.
2. Pick Nova Entertainment.

**Expected:** Step 1: every company's products and the platform products. Step 2: Nova's products
and the platform products; no Starlight products.

#### CON-07 · Admin's Orders follow the picked company

`P2` · UI · **Account:** ADMIN · **Needs:** Some orders exist for both companies

**Steps**

1. Orders with no company picked; note the total.
2. Pick Nova; go to page 2.
3. Switch to Starlight Media.

**Expected:** Step 1: every order. Step 2: only orders with Nova's (or platform) products. Step 3:
Starlight's orders, back on page 1.

#### CON-08 · Admin creates an idol in the picked company

`P1` · UI · **Account:** ADMIN, OWNER-C · **Needs:** —

**Steps**

1. On Idols pick Kuroyuri Records.
2. Add idol; open the Group dropdown.
3. Enter a name; Save.
4. Log in as OWNER-C.

**Expected:** Step 2: only Kuroyuri's active groups. Step 3: the idol is in Kuroyuri's list. Step 4:
OWNER-C sees it; it is on the public Members page.

#### CON-09 · Admin creates a group and an event in the picked company

`P2` · UI · **Account:** ADMIN, OWNER-C · **Needs:** —

**Steps**

1. With Kuroyuri picked, add a group, then an event (venue, date, capacity).
2. Log in as OWNER-C.

**Expected:** Both are created in Kuroyuri Records and listed for OWNER-C.

#### CON-10 · Admin creates a platform product

`P1` · UI · **Account:** ADMIN, OWNER-A · **Needs:** —

**Steps**

1. Products › Add product.
2. Fill name, category, price, quantity, description.
3. Owner = The platform (no company); Save.
4. As OWNER-A open Products; then /console/products/{its id}/edit.

**Expected:** Step 3: the idol/group and release-detail fields disappear; the save succeeds; the
product is in the public Store and in the admin's Products. Step 4: not in OWNER-A's list, and the
edit form neither loads nor saves it.

#### CON-11 · Manager's product form

`P1` · UI · **Account:** OWNER-A · **Needs:** —

**Steps**

1. Products › Add product; pick an album category.
2. Open the Owner, Idol and Group dropdowns.
3. Create an album for a Nova idol with a release date.

**Expected:** Owner offers An idol and A group only (no platform). Idol and Group list only Nova's.
The product is created with its release details and listed in Products.

#### CON-12 · Cancel an event from the table

`P1` · UI · **Account:** EDITOR-A · **Needs:** A test event you can cancel

**Steps**

1. Events › a scheduled test event › Cancel event.
2. Dismiss the confirmation; then do it again and confirm.
3. Edit › Status › Scheduled › Save.

**Expected:** Dismiss: nothing changes. Confirm: status Cancelled, the row is dimmed and has no
Cancel event button. Step 3 sets it back.

#### CON-13 · Run the lottery draw from the event form

`P1` · UI · **Account:** OWNER-A, FAN · **Needs:** An event with a lottery campaign whose window can
end during the test

**Steps**

1. Edit an event with a lottery tier that has fan entries (REG-05).
2. While its entry window is open, look at the draw button.
3. After the window ends, Run lottery draw.
4. Open Lottery results.

**Expected:** Step 2: disabled, with the hint that it unlocks when every entry window has closed.
Step 3: queued, then a completion notification. Step 4: winners and losers listed; fans see their
result in History.

#### CON-14 · Notification links open console pages

`P2` · UI · **Account:** OWNER-A · **Needs:** CON-13

**Steps**

1. After CON-13 open the header notifications.
2. Click the draw notification.

**Expected:** Opens /console/events/{id}/edit or /console/events/{id}/lottery-results, not the
not-found page.

#### CON-15 · The console-closed page

`P1` · UI · **Account:** OWNER-C · **Needs:** ADM-07 step 1

**Steps**

1. While ADM-07 has Kuroyuri Records deactivated, log in as OWNER-C.
2. Type /console/idols.

**Expected:** Lands on /console/unavailable, which says the company is deactivated; the menu has no
console entries. After reactivation and a new login, the console works.

#### CON-16 · Console on a phone

`P3` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. DevTools device mode, 390 px wide.
2. Open the menu, Idols with the picker, the Events table's row actions.

**Expected:** The menu opens from the burger, the picker is full width, row actions open as a
dropdown; nothing overflows the screen.

#### CON-17 · Console in Japanese

`P2` · UI · **Account:** ADMIN, OWNER-A · **Needs:** —

**Steps**

1. Switch the language to 日本語.
2. Open every console page, Team, Activity, Audit log, the picker and the product form's Owner
   options.

**Expected:** Everything is in Japanese. No raw keys such as managerProductForm.ownerTypePlatform on
screen.

#### CON-18 · Admin edits another company's record by its URL

`P2` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. With Starlight Media picked, open /console/idols/{a Nova idol id}/edit.
2. Change the hometown; Save.

**Expected:** The form loads the Nova idol (an admin reads every company) and the save works; the
idol stays in Nova (its company can't change).

#### CON-19 · Search within the working company

`P2` · UI · **Account:** ADMIN, OWNER-A · **Needs:** —

**Steps**

1. OWNER-A: search Events and Products for part of a title.
2. ADMIN with Nova picked: search Events for a Starlight event's title.

**Expected:** Step 1: only matching rows; clearing the search brings all back. Step 2: "no events
match"; the Starlight event is not shown.

#### CON-20 · Changing the picked company clears the product's owner

`P2` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. With Nova picked: Add product, category Merch, Owner = An idol, pick a Nova idol.
2. Switch the picker to Starlight Media.

**Expected:** The Idol field is cleared and now lists only Starlight's idols.

#### CON-21 · Lottery results page

`P2` · UI · **Account:** EDITOR-A, VIEWER-A · **Needs:** CON-13

**Steps**

1. EDITOR-A: Events › an event after its draw › Lottery results.
2. VIEWER-A: the same URL.

**Expected:** Step 1: entrants with their result and payment state. Step 2: sent to /console/events.

#### CON-22 · Sales numbers match the purchases

`P2` · UI · **Account:** OWNER-A · **Needs:** REG-03, REG-06

**Steps**

1. After REG-03 and REG-06, open View sales for that event and that product.

**Expected:** Each purchase is listed with its date, quantity and price; totals add up.

### 3.6 Admin users and companies

#### ADM-01 · Users: search, filters, paging

`P1` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Console › Users.
2. Search "nova".
3. Filter Account type = Manager, then Company = Starlight Media.
4. Clear filters; page through.

**Expected:** Each step lists only matching accounts; the total matches the rows; paging moves
through all of them.

#### ADM-02 · Change a manager's company role

`P1` · UI · **Account:** ADMIN · **Needs:** TEAM-02

**Steps**

1. On EDITOR-A: Make viewer.
2. Then Make editor.

**Expected:** The role shows the change each time. EDITOR-A's session ends (as in AUTH-05). Both
changes are in the audit log.

#### ADM-03 · Deactivate and reactivate a manager

`P1` · UI · **Account:** ADMIN, VIEWER-A · **Needs:** TEAM-03

**Steps**

1. Deactivate VIEWER-A.
2. Log in as VIEWER-A.
3. Reactivate; log in again.

**Expected:** Step 2: the wrong-password message. Step 3: login works with the viewer menu. Nova's
Team shows the state.

#### ADM-04 · Make admin, make fan

`P2` · UI · **Account:** ADMIN, a test fan · **Needs:** A fan registered for this (not FAN)

**Steps**

1. On a test fan: Make admin; log in as them.
2. As ADMIN: Make fan on them; log in as them.

**Expected:** Step 1: the admin console. Step 2: the fan menu and no console.

#### ADM-05 · No actions on your own row

`P1` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Find admin@example.com in Users.

**Expected:** Its row offers no actions (API-06 covers the API).

#### ADM-06 · Last owner through Admin › Users

`P1` · UI · **Account:** ADMIN · **Needs:** TEAM-02

**Steps**

1. While OWNER-A is Nova's only owner and EDITOR-A is on the team: Make editor on OWNER-A.
2. Deactivate on OWNER-A.

**Expected:** Both refused: "Name another owner first…". Nothing changes.

#### ADM-07 · Deactivate and reactivate a company

`P1` · UI · **Account:** ADMIN, OWNER-C · **Needs:** —

**Steps**

1. Companies › Kuroyuri Records › Deactivate.
2. Logged out, open Kuroyuri's idols and events on the public pages.
3. Run CON-15 and API-04.
4. Reactivate.

**Expected:** Step 1: shown as inactive. Step 2: the public pages still show them. Step 4: OWNER-C's
console works again after a new login.

#### ADM-08 · No invitations to an inactive company

`P2` · UI · **Account:** ADMIN · **Needs:** ADM-07 step 1

**Steps**

1. While Kuroyuri Records is deactivated: Companies › Kuroyuri › Invitations › invite any inbox.

**Expected:** "Reactivate the company before inviting anyone." No invitation, no email.

#### ADM-09 · A new company gets its first owner by invitation

`P1` · UI · **Account:** ADMIN, new user · **Needs:** —

**Steps**

1. Companies › Add company "IT Test Co".
2. Its Invitations › invite a fresh inbox as Owner.
3. Accept; log in.

**Expected:** Step 3: IT Test Co's owner, with the Team link and empty lists. The admin's Company
picker now lists IT Test Co.

#### ADM-10 · Deleting a company

`P2` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Companies › Delete on Nova Entertainment.
2. Add a company with nothing in it; Delete it.

**Expected:** Step 1: "This company has concerts, idols, groups or managers…"; it stays. Step 2:
deleted.

#### ADM-11 · The deprecated routes still answer

`P3` · API · **Account:** ADMIN · **Needs:** —

**Steps**

1. {API}/docs: POST /profile/make-admin on a test fan.
2. POST /profile/create-manager for a fresh email and Nova's company id.

**Expected:** Both still work in this release (they are removed in the next). Each shows in the
audit log.

#### ADM-12 · Make fan takes a manager off their company

`P1` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. On a throwaway Nova member: Make fan.
2. Log in as them; check /profile/me.
3. OWNER-A opens Team.
4. Make fan on OWNER-A while Nova has other members.

**Expected:** Step 2: the fan menu, company null, permissions empty. Step 3: they are no longer
listed. Step 4: refused, "Name another owner first…".

#### ADM-13 · Make admin on a manager

`P2` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. On a throwaway Nova member: Make admin; log in as them.
2. As ADMIN: Make fan on them.

**Expected:** Step 1: the admin console, no company; Nova's Team no longer lists them. Step 2: a
fan.

#### ADM-14 · Edit a company

`P2` · UI · **Account:** ADMIN · **Needs:** ADM-09

**Steps**

1. Companies › IT Test Co › Edit: change the name; save.

**Expected:** The new name shows in Companies, the company picker, the Users filter, and on its
owner's Team and accept pages.

#### ADM-15 · Admin invites to an existing company

`P2` · UI · **Account:** ADMIN, OWNER-A · **Needs:** —

**Steps**

1. Companies › Nova › Invitations: invite a fresh inbox as Editor; resend it; accept the new link.

**Expected:** The new member is an editor of Nova; OWNER-A's Team lists them. The audit log shows
the invitation sent, resent and accepted with ADMIN as the sender.

### 3.7 Audit log

#### AUD-01 · Owner reads the company's activity

`P1` · UI · **Account:** OWNER-A · **Needs:** TEAM cases done

**Steps**

1. After the Team cases, Team › Activity.

**Expected:** Newest first: invitations sent, resent, revoked and accepted, role changes, the
removal. Who did it, a readable action, and changes as "field: before → after". "Events are kept for
90 days." Only Nova's events.

#### AUD-02 · Filter the activity by action

`P2` · UI · **Account:** OWNER-A · **Needs:** AUD-01

**Steps**

1. Action = Member role changed.
2. Clear it.

**Expected:** Step 1: only those rows. Step 2: all rows again.

#### AUD-03 · Admin reads the whole log

`P1` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Console › Audit log.
2. Company = Nova Entertainment.
3. Clear the company.

**Expected:** A Company column; events of no company show "Platform". Step 2: only Nova's events.

#### AUD-04 · Each audited change made in this run is recorded

`P1` · UI · **Account:** ADMIN · **Needs:** Those cases done

**Steps**

1. Filter by each action and find the change made earlier: company deactivated/reactivated (ADM-07),
   company created (ADM-09), user deactivated/reactivated (AUTH-04, ADM-03), user role changed
   (ADM-04), lottery drawn (CON-13).

**Expected:** One row for each change, with the right actor and target.

#### AUD-05 · Audited actions that only the API can make

`P3` · API · **Account:** ADMIN · **Needs:** —

**Steps**

1. {API}/docs: PUT /ticket_types/update/{id} with a new price.
2. PATCH /order/update_shipping_status/{order id}.
3. POST /tickets/add for a fan.

**Expected:** Audit log rows: ticket type price changed, order status overridden, ticket created.

#### AUD-06 · Rows by a deleted account

`P3` · UI · **Account:** ADMIN, test admin · **Needs:** —

**Steps**

1. Make a throwaway account admin (ADM-04); as them, deactivate and reactivate a test fan.
2. As them, DELETE /profile/delete in {API}/docs.
3. As ADMIN, open the Audit log.

**Expected:** Their earlier rows show "Deleted account" as the actor.

#### AUD-07 · What an invitation's audit rows say

`P2` · UI · **Account:** OWNER-A · **Needs:** TEAM-02

**Steps**

1. Activity, filter Invitation sent, then Invitation accepted.

**Expected:** Sent: actor OWNER-A, changes show the email and the role. Accepted: actor is the new
account itself.

#### AUD-08 · Company changes show in the company's activity

`P3` · UI · **Account:** OWNER-C · **Needs:** ADM-07

**Steps**

1. After ADM-07, OWNER-C opens Team › Activity.

**Expected:** Company deactivated and company reactivated rows, with ADMIN as the actor.

#### AUD-09 · Paging through the log

`P2` · UI · **Account:** ADMIN · **Needs:** Enough events from earlier cases

**Steps**

1. Audit log with more than 20 events; go to page 2 and back.
2. Set a filter while on page 2.

**Expected:** Step 1: 20 rows a page, newest first, the total matches. Step 2: back on page 1 of the
filtered rows.

#### AUD-10 · Audit log in Japanese

`P3` · UI · **Account:** ADMIN, OWNER-A · **Needs:** —

**Steps**

1. Switch to 日本語; open Activity and the Audit log.

**Expected:** Action names, field names, "System", "Deleted account" and "Platform" are translated;
no raw action codes.

### 3.8 API refusals

#### API-01 · Editor can't manage the team

`P1` · API · **Account:** EDITOR-A · **Needs:** TEAM-02

**Steps**

1. {API}/docs authorized as EDITOR-A: POST /companies/me/invitations with
   {"email":"x@example.com","company_role":"viewer"}.

**Expected:** 403 {"code":"forbidden","permission":"members.manage"}. No invitation created.

#### API-02 · A manager can't use platform routes

`P1` · API · **Account:** OWNER-A · **Needs:** —

**Steps**

1. As OWNER-A: GET /admin/users.
2. GET /admin/audit.
3. POST /management_companies/add with any name.

**Expected:** 403 forbidden, with permission platform.users (1, 2) and platform.companies (3).

#### API-03 · Another company's record through the API

`P1` · API · **Account:** OWNER-B · **Needs:** —

**Steps**

1. As OWNER-B: PATCH /idols/activate/{a Nova idol id}.

**Expected:** 403 {"code":"other_company"} with no permission key (OWNER-B holds talent.manage; the
idol is another company's). The idol is unchanged.

#### API-04 · A deactivated company's manager

`P1` · API · **Account:** OWNER-C · **Needs:** ADM-07 step 1

**Steps**

1. While Kuroyuri is deactivated (ADM-07), with a token from before the deactivation or a new login:
   GET /idols/manager-idols-page.

**Expected:** 403 with code company_inactive, and no permission key.

#### API-05 · Admin on the own-company routes

`P2` · API · **Account:** ADMIN · **Needs:** —

**Steps**

1. As ADMIN: GET /companies/me/members.

**Expected:** 403 with code no_company.

#### API-06 · Admin can't change themselves

`P1` · API · **Account:** ADMIN · **Needs:** —

**Steps**

1. As ADMIN: PATCH /admin/users/{ADMIN's own id} with {"is_active": false}.

**Expected:** 400 with code cannot_change_self. ADMIN still works.

#### API-07 · A fan has no company role

`P2` · API · **Account:** ADMIN · **Needs:** —

**Steps**

1. As ADMIN: PATCH /admin/users/{a fan's id} with {"company_role":"editor"}.

**Expected:** 400 with code not_company_staff.

#### API-08 · Viewer is refused in every domain

`P1` · API · **Account:** VIEWER-A · **Needs:** TEAM-03

**Steps**

1. As VIEWER-A call: POST /concerts/add, PUT /concerts/lottery-draw/{Nova concert}, POST
   /products/add_with_detail, PATCH /order/{a Nova order}/ship, POST /idol_colors/add, GET
   /lottery_entries/campaign/{a Nova campaign}.

**Expected:** Each 403 with code forbidden and the permission: event.manage, lottery.draw,
product.manage, order.fulfil, lookup.manage, buyer.read. Nothing changes.

#### API-09 · Another company is refused in every domain

`P1` · API · **Account:** OWNER-B · **Needs:** —

**Steps**

1. As OWNER-B, on Nova's records: PUT /concerts/update/{id}, PUT /ticket_types/update/{id}, PUT
   /lottery_campaigns/update/{id}, PUT /products/update/{id}, PATCH /order/{id}/ship, PUT
   /concerts/lottery-draw/{id}, GET /products/{id}/sales, GET /tickets/concert/{id}/sales, GET
   /lottery_entries/concert/{id}/results, GET /analytics/concerts/{id}.

**Expected:** Each 403 with code other_company and no permission key, except PATCH /order/{id}/ship,
which answers a plain 403 forbidden, also with no permission key. Nova's records are unchanged
(check as OWNER-A).

#### API-10 · Only the holder and admins read a ticket (#43)

`P1` · API · **Account:** OWNER-A, ADMIN, FAN · **Needs:** REG-03

**Steps**

1. GET /tickets/{FAN's ticket id} as OWNER-A, as ADMIN, as FAN, and as another fan.

**Expected:** OWNER-A: 403, a plain forbidden with no permission key (even for a ticket to Nova's
event). ADMIN and FAN: 200. The other fan: 403.

#### API-11 · Platform-only routes refuse managers

`P1` · API · **Account:** OWNER-A · **Needs:** —

**Steps**

1. As OWNER-A: POST /tickets/add, PATCH /order/update_shipping_status/{id}, POST
   /products/add_product, POST /products/bulk_products, POST /venues/add, POST /categories/add,
   DELETE /idol_colors/delete/{id}.

**Expected:** Each 403 naming platform.tickets, platform.orders or platform.catalog. As ADMIN the
same calls work.

#### API-12 · Platform products are closed to managers (#41)

`P1` · API · **Account:** OWNER-A · **Needs:** CON-10, REG-08

**Steps**

1. As OWNER-A, on the CON-10 product: PUT /products/update/{id}, PATCH /products/activate/{id}, POST
   /products/{id}/image, POST /merch_details/add for it with a Nova idol.
2. PATCH /order/{an order holding only that product}/ship.

**Expected:** PUT update, PATCH activate, POST image and POST merch_details/add: 403 other_company
with no permission key (a platform product belongs to no company). The ship in step 2: a plain 403
forbidden, no permission key. As ADMIN they all work.

#### API-13 · Lookups: managers add, only admins delete

`P2` · API · **Account:** EDITOR-A, ADMIN · **Needs:** TEAM-02

**Steps**

1. As EDITOR-A: POST /idol_colors/add, POST /positions/add, POST /genres/add.
2. As EDITOR-A: DELETE each one.
3. As ADMIN: DELETE each one.

**Expected:** Step 1: created (lookup.manage). Step 2: 403 platform.catalog. Step 3: deleted.

#### API-14 · The invitation link reveals nothing

`P2` · API · **Account:** logged out · **Needs:** TEAM-04, TEAM-08, TEAM-10

**Steps**

1. GET /invitations/preview?token= with: a random string, a revoked invitation's token, an accepted
   one's, an expired one's.

**Expected:** All four: the same 400 with code invitation_invalid and the same message.

#### API-15 · Rate limits on the public invitation routes

`P3` · API · **Account:** logged out · **Needs:** —

**Steps**

1. From one IP, call POST /invitations/accept 11 times within a minute (any token).
2. Call GET /invitations/preview 31 times within a minute.

**Expected:** Accept: the 11th gets 429 (10 a minute). Preview: the 31st gets 429 (30 a minute).
Both answer again after the minute.

#### API-16 · An owner can't touch another company's member

`P1` · API · **Account:** OWNER-A · **Needs:** —

**Steps**

1. As OWNER-A: PATCH /companies/me/members/{OWNER-B's id} with {"company_role":"viewer"}.
2. DELETE /companies/me/members/{OWNER-B's id}.

**Expected:** Both 404 (not a member of Nova). OWNER-B is unchanged.

#### API-17 · An owner's audit log is their company's only

`P1` · API · **Account:** OWNER-A · **Needs:** —

**Steps**

1. As OWNER-A: GET /companies/me/audit?company_id={Starlight's id}.
2. GET /admin/audit?company_id={Starlight's id}.

**Expected:** Step 1: only Nova's events (the parameter isn't used). Step 2: 403 platform.users.

#### API-18 · The last owner can't delete their own account

`P2` · API · **Account:** OWNER-A · **Needs:** TEAM-02

**Steps**

1. While OWNER-A is Nova's only owner and others are on the team: DELETE /profile/delete as OWNER-A.

**Expected:** 409 with code last_owner. The account still works.

#### API-19 · 403 tells a missing permission from someone else's record

`P1` · API · **Account:** VIEWER-A, OWNER-B, FAN · **Needs:** TEAM-03

**Steps**

1. As VIEWER-A: PUT /idols/update/{a Nova idol id}.
2. As OWNER-B: the same call.
3. As FAN: GET /idols/manager-idols-page.

**Expected:** Step 1: 403 forbidden with permission talent.manage. Step 2: 403 other_company with no
permission key. Step 3: 403 forbidden with permission console.read. The console shows "You need the
… permission" only for the first and third.

### 3.9 Regression

#### REG-01 · Public pages, logged out

`P1` · UI · **Account:** logged out · **Needs:** —

**Steps**

1. Open Events, an event, Members, an idol, Groups, a group, Store, a product, Guidelines, About,
   Contact.

**Expected:** Each loads with data, shows no console links, and logs no errors in the browser
console.

#### REG-02 · Fan registers and logs in

`P1` · UI · **Account:** new fan · **Needs:** —

**Steps**

1. Register with inbox 4.
2. Verify the email if asked.
3. Log in.

**Expected:** Lands on /events with the fan menu.

#### REG-03 · Direct-sale ticket, mock payment approved

`P1` · UI · **Account:** FAN · **Needs:** An event with an open direct-sale campaign

**Steps**

1. Open an event on direct sale; buy a ticket.
2. Payment: Mock › approve.

**Expected:** The ticket is in History as paid; the tier's remaining count drops by one.

#### REG-04 · Direct-sale ticket, mock payment declined

`P1` · UI · **Account:** FAN · **Needs:** As REG-03

**Steps**

1. Buy a ticket with Mock › decline.
2. Buy again with approve.

**Expected:** Step 1: a payment-failed message; no ticket held; the remaining count is unchanged.
Step 2: works.

#### REG-05 · Lottery entry, draw and winner's payment

`P1` · UI · **Account:** FAN, another fan, OWNER-A · **Needs:** An event with an open lottery
campaign

**Steps**

1. Two fans apply with ranked tiers.
2. OWNER-A runs the draw (CON-13).
3. The winner pays with Mock.

**Expected:** Each fan sees won or lost, with a notification. The winner's payment issues the
ticket.

#### REG-06 · Merch order, then shipping by the company

`P1` · UI · **Account:** FAN, EDITOR-A · **Needs:** TEAM-02

**Steps**

1. FAN adds a Nova album to the cart and checks out (Mock › approve).
2. EDITOR-A: Orders › Ship on that order.
3. FAN: History.

**Expected:** Step 2: the order is listed with the buyer's name and address; Ship works. Step 3:
shown as shipped.

#### REG-07 · PayPal sandbox: approve, then cancel

`P2` · UI · **Account:** FAN · **Needs:** PayPal sandbox configured on dev

**Steps**

1. Check out with PayPal and approve in the sandbox.
2. Check out again and cancel on PayPal.

**Expected:** Step 1: the order is paid. Step 2: the order is cancelled and the cart is kept.

#### REG-08 · A fan buys a platform product

`P2` · UI · **Account:** FAN, ADMIN, OWNER-A · **Needs:** CON-10

**Steps**

1. FAN buys the product from CON-10.
2. ADMIN: Orders, no company picked.
3. OWNER-A: Orders.

**Expected:** Step 1 works. Step 2 lists the order. Step 3 does not.

#### REG-09 · Managers don't see platform products

`P2` · UI · **Account:** OWNER-A · **Needs:** CON-10, REG-08

**Steps**

1. Products and Orders.

**Expected:** No platform product, and no order that holds only platform products.

#### REG-10 · Deactivate and reactivate a product

`P2` · UI · **Account:** EDITOR-A, FAN · **Needs:** —

**Steps**

1. EDITOR-A deactivates a Nova product that FAN bought before.
2. FAN: Store, cart, the product's URL, History.
3. EDITOR-A reactivates it.

**Expected:** Step 2: gone from the Store and the cart; its URL shows not found with a link to the
Store; History keeps its name. Step 3: back in the Store.

#### REG-11 · Password change and reset

`P2` · UI · **Account:** FAN · **Needs:** —

**Steps**

1. Account settings › change the password; reload.
2. Log out › Forgot password; open the reset link, set a password; open the link again.

**Expected:** Step 1: still logged in. Step 2: the link works once; the second time it says expired
or used.

#### REG-12 · Notifications

`P3` · UI · **Account:** FAN, OWNER-A · **Needs:** REG-05, REG-06

**Steps**

1. After REG-05 and REG-06, open the header notifications for each.

**Expected:** The unread count matches; each notification opens the right page.

#### REG-13 · Fan's account settings and fan-only pages

`P2` · UI · **Account:** FAN · **Needs:** —

**Steps**

1. Account settings: add a shipping address; save.
2. Open the More menu; open History, Contact, About.

**Expected:** The address saves and is offered at checkout. History, Contact and About are in the
menu and open.

#### REG-14 · Uploaded images survive a redeploy

`P2` · UI · **Account:** EDITOR-A · **Needs:** STORAGE_BACKEND=s3 on dev

**Steps**

1. Upload an idol photo and a product image.
2. After the next dev redeploy, open them in the console and on the public pages.

**Expected:** The images show before and after the redeploy (S3 storage, not the container's disk).

#### REG-15 · Contact page FAQ answer

`P3` · UI · **Account:** FAN · **Needs:** Claude API key configured on dev

**Steps**

1. Contact: ask a question the FAQ covers.

**Expected:** An instant answer appears; the inquiry form still sends.

### 3.10 Other unreleased changes

#### UNR-01 · Worker runs the three scheduled jobs, once

`P1` · Ops · **Account:** — · **Needs:** Access to Render

**Steps**

1. In Render, check the worker service runs exactly one instance, started with --beat.
2. Read its log over ~10 minutes.

**Expected:** One instance. The log shows analytics-etl every 60 s, expire-unpaid-lottery-wins every
5 min (LOTTERY_SWEEP_INTERVAL_SECONDS) and prune-audit-events daily, each once per interval (two
instances would run them twice).

#### UNR-02 · Analytics count a direct-sale purchase

`P1` · API · **Account:** OWNER-A, FAN · **Needs:** The analytics page shows the same numbers
(UNR-12)

**Steps**

1. As OWNER-A in {API}/docs: GET /analytics/concerts/{a Nova concert on direct sale}; note
   tickets_sold, revenue and today's by_day row.
2. FAN buys a ticket for it (REG-03).
3. After 1–2 minutes, call it again.

**Expected:** tickets_sold +1, revenue + the ticket's price with tax, and today's by_day row (Japan
date, sale_method direct) updated. A second call some minutes later shows the same numbers (applied
once).

#### UNR-03 · Analytics show the lottery funnel

`P2` · API · **Account:** OWNER-A · **Needs:** REG-05

**Steps**

1. Before and after REG-05 (entries, draw, the winner pays), GET /analytics/concerts/{that concert}.

**Expected:** lottery.entries, wins, losses and paid_wins grow by what happened, within a minute or
two. win_rate and payment_rate are null before there are entries or wins, numbers after.

#### UNR-04 · Who may read a concert's analytics

`P1` · API · **Account:** ADMIN, OWNER-B, VIEWER-A, FAN · **Needs:** TEAM-03

**Steps**

1. GET /analytics/concerts/{a Nova concert} as each account.
2. As ADMIN, with a random UUID.

**Expected:** ADMIN and VIEWER-A: 200 (console.read is enough). OWNER-B: 403 other_company with no
permission key. FAN: 403 forbidden naming console.read. Step 2: 404.

#### UNR-05 · An unpaid lottery win expires on schedule

`P1` · Ops · **Account:** FAN, OWNER-A · **Needs:** Supabase SQL access, a lottery win

**Steps**

1. After a draw (CON-13), leave one win unpaid; note the tier's remaining seats.
2. In Supabase set that ticket's payment_deadline_at (tickets table) to an hour ago.
3. Wait up to 5 minutes; check the worker log.
4. The winner opens History and tries to pay.

**Expected:** Step 3: the log shows expire_unpaid_lottery_wins with expired_tickets of 1 or more.
The ticket is expired, its pending payment (if any) cancelled, and the seat is back in the tier's
count. Step 4: the win can no longer be paid.

#### UNR-06 · A late PayPal payment of a lottery win doesn't stay pending (#37)

`P2` · UI · **Account:** FAN · **Needs:** PayPal sandbox on dev, Supabase SQL access

**Steps**

1. A winner starts paying with PayPal and stops at PayPal's approve page.
2. In Supabase set the ticket's payment_deadline_at to an hour ago.
3. Approve on PayPal.
4. GET /payment/status/ticket/{ticket id} as the winner.

**Expected:** The return page shows the payment failed or the win expired. Step 4: cancelled or
failed, not pending. The ticket is expired, its seat released, and nothing is captured in the PayPal
sandbox.

#### UNR-07 · A burst of requests doesn't freeze the API (#38)

`P2` · Ops · **Account:** — · **Needs:** Agree with whoever shares dev; a load tool such as hey or
ab

**Steps**

1. From one machine, send ~200 concurrent requests to a public read, e.g. hey -n 400 -c 200
   {API}/products/store-page.
2. While it runs, browse the dev frontend.
3. Right after, open a few pages.

**Expected:** No 500s and no long hang. Requests get 200, 429 (the per-IP limit) or 503 server_busy
after at most ~10 s. Step 3: the API answers normally.

#### UNR-08 · The busy-site message

`P3` · UI · **Account:** FAN · **Needs:** UNR-07 running

**Steps**

1. During UNR-07, reload the Store or check out in the browser.

**Expected:** If a request is refused as busy: "The site is very busy right now. Please try again in
a moment." and no purchase retried on its own. (The mocked e2e suite covers this reliably; on dev it
shows only if the burst queues your request.)

#### UNR-09 · Analytics ignore what wasn't paid

`P2` · API · **Account:** OWNER-A, FAN · **Needs:** —

**Steps**

1. Note GET /analytics/concerts/{id}.
2. FAN makes a mock-declined ticket purchase and leaves a PayPal checkout unpaid.
3. After 2 minutes call it again.

**Expected:** tickets_sold and revenue are unchanged.

#### UNR-10 · The sweep leaves wins within their deadline alone

`P2` · UI · **Account:** FAN · **Needs:** CON-13

**Steps**

1. After a draw, keep one win unpaid but within its deadline, and pay another.
2. Wait 10 minutes (two sweeps).

**Expected:** The unpaid win can still be paid; the paid ticket stays paid.

#### UNR-11 · Analytics use the Japan date

`P3` · API · **Account:** OWNER-A, FAN · **Needs:** Testing at that time of day

**Steps**

1. Buy a ticket between 15:00 and 24:00 UTC (00:00–09:00 in Japan).
2. After the ETL, read by_day.

**Expected:** The sale is on the Japan date (the UTC date + 1).

#### UNR-12 · Owner opens an event's analytics page

`P1` · UI · **Account:** OWNER-A · **Needs:** UNR-02, UNR-03, a minute after the purchases

**Steps**

1. Events › the row of an event with sales (REG-03, REG-05) › Analytics.
2. Compare the five tiles with GET /analytics/concerts/{id} from UNR-02.
3. Read the lottery funnel.

**Expected:** The address is /console/events/{id}/analytics?title=…. Tiles: tickets sold, revenue
(tax incl.), lottery entries, win rate, winners who paid, equal to the API (a rate with nothing to
divide by shows a dash). The funnel shows entries → wins → paid with each stage's share of the one
before. A note says numbers trail purchases by about a minute and skip sales from before analytics.

#### UNR-13 · The daily chart, its tooltip and the table view

`P1` · UI · **Account:** OWNER-A · **Needs:** UNR-12

**Steps**

1. On the page, Tickets: hover or tab through the days.
2. Switch to Revenue.
3. Switch to Table.

**Expected:** Step 1: one stacked bar per day (direct sale and lottery), days between the first and
last sale with no sales as gaps; the tooltip lists Direct sale, Lottery and Total for that day. Step
2: the axis and tooltips show yen (¥). Step 3: the same numbers per day in a table, days as
YYYY-MM-DD.

#### UNR-14 · Who can open the analytics page

`P1` · UI · **Account:** VIEWER-A, ADMIN, FAN · **Needs:** TEAM-03, UNR-12

**Steps**

1. VIEWER-A: Events › Analytics on a Nova event.
2. ADMIN: open the same URL with and without a company picked.
3. FAN: type /console/events/{id}/analytics.

**Expected:** Steps 1 and 2: the page loads with the numbers (console.read is enough; an admin reads
every company's event). Step 3: lands on /events.

#### UNR-15 · Another company's event says so

`P1` · UI · **Account:** OWNER-B · **Needs:** UNR-12

**Steps**

1. Type /console/events/{a Nova event id}/analytics.

**Expected:** The page shows "This belongs to another company (or to the platform), so you can't
open or change it." and no tiles or charts. OWNER-B stays on the page: not logged out, not sent to
the console home, and no error toast repeats.

#### UNR-16 · An event with no sales or entries

`P2` · UI · **Account:** OWNER-A · **Needs:** A fresh event

**Steps**

1. Open the analytics page of a new event with no purchases.

**Expected:** Tiles show 0, and a dash for win rate and winners who paid. "No paid tickets yet." and
"No lottery entries for this event." replace the chart and the funnel.

#### UNR-17 · Analytics page in Japanese and on a phone

`P3` · UI · **Account:** OWNER-A · **Needs:** UNR-12

**Steps**

1. Switch to 日本語; open the page.
2. DevTools device mode, 390 px wide.

**Expected:** Step 1: the title, tiles, controls, legend, day labels and funnel are in Japanese; no
raw keys. Step 2: the tiles are two to a row, the last one full width; the chart fits the screen
with readable day labels; nothing overflows.

#### UNR-18 · Days are Japan days whatever the browser's time zone

`P3` · UI · **Account:** OWNER-A · **Needs:** UNR-12

**Steps**

1. Open the page with the browser in a time zone far from Japan (DevTools › Sensors ›
   America/Los_Angeles).
2. Compare the day labels and the table's days with by_day from the API.

**Expected:** The day labels and table days equal the API's Japan dates exactly; none shifted by a
day.

## 4. What these cases don't cover

- The 90-day audit retention: DEP-02 and UNR-01 only show the prune job is scheduled.
- Concurrency (two owners demoting each other, the last seat sold twice): the integration suites
  run those against Postgres; dev can't reproduce them reliably.
- The PayPal sandbox's real declines and HTTP errors (`bugs.md` #8, #36): still open.

When this release ships, replace the cases of this page with the next release's, and keep the
setup, the accounts and the regression area.
