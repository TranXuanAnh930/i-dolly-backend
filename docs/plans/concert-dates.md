# Fix plan: concerts that are over (bugs.md #46, #47) and a demo that stays current

English | [日本語](concert-dates_JP.md)

**Status:** implemented (`project_status.md` §4 item 84), released in 1.7.1. Two changes from the
plan as first written: the demo job runs hourly, because Beat's timer restarts with the worker and a
daily job could be put off by every deploy; and it recognizes the demo companies by their seeded
contact email, not by name.

## Problem

On 2027-01-01 the live site had nothing to buy: 8 of its 9 concerts were over, and every direct
sale and lottery on all 9 had closed. The seed dates everything relative to the day it runs
(2026-09-22), so a seeded database goes stale after about three months. That exposed two bugs:

1. **#46: tickets can be sold for a concert that is over or cancelled.** `checkout_ticket` and
   `_stage_entry` check the campaign's status and window, never the concert. Cancelling a concert
   sets only `concerts.status`; its campaigns stay open.
   - *Over:* the "Nova x Kuroyuri Solo Showcase" was on 7 October and its direct sale stayed open
     until 31 December, so the site itself offered tickets for 12 weeks after the show.
   - *Cancelled:* the page hides the button, but the API still sells.
   - The same gap: the draw can run for a concert that is over or cancelled and ask winners to
     pay, `checkout_won_ticket` accepts that payment, and a PayPal capture completes it.
2. **#47: a concert never ends by itself.** `completed` exists, and the frontend already shows it,
   but only a manager can set it. October's concerts still say "On Sale", and sort first because
   the list is ordered by date ascending.

## Design

### A. One rule for "can this concert still be sold?" (#46)

`Concert.is_open_for_sales(now)`: false when the status is `cancelled` or `completed`, or when
`event_datetime <= now`. Every path that commits a fan to a concert uses it:

| Path | When the concert is closed |
|---|---|
| `TicketService.checkout_ticket` | `NotOnSaleError` (`not_on_sale`), which the frontend already handles |
| `LotteryEntryService._stage_entry` | 400 `entries_closed`; `campaign_cancelled` if the concert is cancelled |
| `LotteryDrawService.draw_lottery` | 400 `concert_closed` (new code) |
| `TicketService.checkout_won_ticket` | `TicketNotPayableError`, `concert_closed` |
| `PaymentService.finalize_paypal_payment` | `_fail_uncapturable_payment`, before the capture: no money moves |

The PUT that starts a draw checks it too, because a refusal inside the Celery task can't reach the
manager.

No lock on the concert row: a sale that commits just before a cancellation is the same as one made
a second earlier. `scheduled` isn't refused, because today a campaign may open before its concert is
marked `on_sale`; changing that is a separate decision.

Not covered: refunding tickets already sold for a concert that is then cancelled.

### B. Concerts end by themselves (#47)

A Beat job on the existing worker, `complete_past_concerts`, every 10 minutes: concerts that are
`scheduled`, `on_sale` or `sold_out` and started more than 6 hours ago become `completed`. It's one
`UPDATE ... WHERE status IN (...) RETURNING id`, so running it twice changes nothing. Then it clears
the events, manager-events, concert-detail and group-detail caches. Rule A doesn't depend on it:
sales stop at the start time even if the worker is down.

### C. Frontend: upcoming first

The events page splits by date: upcoming (soonest first), then a **Past events** section (latest
first). The group page does the same. An event counts as past by its date, so it's right even
before the job runs. The badge needs no change; `completed` already has a label in both languages.

### D. The demo schedules its next shows

An hourly job, off unless `DEMO_AUTO_SCHEDULE=true`, so a real deployment never gets invented concerts.

For each demo concert (the three seeded companies, direct-sale tier included) with no upcoming
show of the same title (a cancelled one counts as upcoming, so cancelling works), it copies the latest
one: concert, performers, ticket types and campaigns.

| Field | Value on the copy |
|---|---|
| `event_datetime` | same time of day, 5 to 10 weeks ahead, a week apart, so they don't all end together |
| Lottery entries | open now, close 10 days before the show |
| Direct sale | opens now, closes at the start of the show |
| Sold counts, tickets, entries | none: it's a new concert |

| Option | Verdict |
|---|---|
| **Copy into a new concert** | **Chosen.** Only inserts. Past shows keep their tickets, draws and analytics, and the site shows both upcoming and finished events. About 50 rows of concerts a year |
| Move the old dates forward | Rewrites history: tickets already sold would be for a different day, a drawn lottery can't reopen, and a fan who bought once is blocked by the one-ticket-per-concert rule |
| Reseed the live database | Deletes every registered account and order |
| Edit the dates by hand | Works once, stale again in three months |

Two runs at once must not copy twice: the job takes a Postgres advisory lock for its transaction.

The three lottery-only "finale" concerts aren't copied; they exist so a manager can try the draw.
With rule A their undrawn lotteries can't be drawn once the concert is over. Accepted for now.

### E. Seed

`seed.py` and `seed_ja.py` end each direct sale at its concert's start instead of 120 days out.

## Steps

One branch per repo (`fix/concert-dates`), one commit per step, no migration.

1. **Tests first:** each row of table A, for a concert that is over and one that is cancelled,
   against real Postgres. They must fail on today's code.
2. Rule A, then the tests pass. Add #46 to `bugs.md`.
3. Job B. Tests: each status, the 6-hour edge, a second run, caches cleared. Add #47.
4. Job D. Tests: off by default, second run adds nothing, two at once add one set, non-demo
   companies untouched, and **a simulated year**: run daily for 365 days and assert that every day
   has at least four concerts on sale and at least one open lottery.
5. Seed (E), plus `project_status.md`, `api-spec.md`, `deployment.md` and the Japanese docs.
6. Frontend (C), with the message for `concert_closed` in both languages; mocked end-to-end test
   with a past, a cancelled and an upcoming concert.
7. Live end-to-end run against the real backend, then release 1.7.1, backend first.

## Rollout on the live database

1. **Rehearse** locally on a database with the live dates, and list what will change: expected 8
   concerts to `completed` (9 after 5 January) and 5 new concerts (a sixth after 5 January).
2. Deploy. Job B completes the past concerts on its first run.
3. Set `DEMO_AUTO_SCHEDULE=true` on the **worker** in Render. Nothing is copied before this.
4. Check the site: upcoming concerts first, one ticket bought with the mock payment.

**Known gap:** nobody draws the demo's lotteries. A visitor who applies gets no result unless a
manager runs the draw in the 10 days before the show.

**To undo:** turn the setting off and cancel the new concerts from the console. Existing rows lose
nothing except their old status.

## Decisions (2027-01-01)

1. The demo copies into new concerts instead of moving dates.
2. Sales stop at the start time, not when the doors open.
