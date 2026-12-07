"""Seed data for benchmark/bench.py, and check the database after a run.

    python benchmark/seed_bench.py seed --fans 100 --seats 20 --out benchmark/plan.json
    python benchmark/seed_bench.py check --plan benchmark/plan.json

`seed` creates one isolated scenario (company, venue, concert, a direct-sale tier with `--seats`
seats on sale now, a product, and `--fans` fan accounts), mints an access token for each fan, and
writes the ids and tokens to a JSON plan that bench.py reads. Tokens are minted rather than logged
in: login is rate-limited per IP and isn't what the benchmark measures.

`check` reads the tier back from the database: tickets sold must equal `sold_quantity` and never
exceed the seats. Point DATABASE_URL at a throwaway database (see benchmark/README.md), never at
production: the plan file holds live access tokens.
"""
import argparse
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.db.base  # noqa: E402,F401  (registers every model)
from app.db.models.events import Concert, DirectSaleCampaign, Ticket, TicketType, Venue  # noqa: E402
from app.db.models.identity import Users  # noqa: E402
from app.db.models.marketplace import Category, Product  # noqa: E402
from app.db.models.talent import ManagementCompany  # noqa: E402
from app.db.session import session  # noqa: E402
from app.schema.events.ticket import TicketStatus  # noqa: E402
from app.utils.hashing import hash_password  # noqa: E402
from app.utils.jwt_manager import create_access_token  # noqa: E402
from app.utils.tax import with_tax  # noqa: E402

TIER_PRICE = 5000


def seed(fans: int, seats: int) -> dict:
    run = uuid.uuid4().hex[:8]
    now = datetime.now(timezone.utc)
    db = session()
    try:
        company = ManagementCompany(name=f"bench-company-{run}")
        venue = Venue(name=f"bench-venue-{run}", address="1 Bench St", city="Tokyo", country="Japan", total_capacity=10000)
        db.add_all([company, venue])
        db.flush()
        concert = Concert(company_id=company.id, venue_id=venue.id, title=f"bench-concert-{run}", capacity=10000,
                          event_datetime=now + timedelta(days=30), status="on_sale")
        db.add(concert)
        db.flush()
        tier = TicketType(concert_id=concert.id, tier="regular", price=TIER_PRICE, total_quantity=seats, sale_method="direct")
        category = Category(name=f"bench-category-{run}")
        db.add_all([tier, category])
        db.flush()
        db.add(DirectSaleCampaign(ticket_type_id=tier.id, sale_start_at=now - timedelta(hours=1), sale_end_at=now + timedelta(days=7)))
        product = Product(name=f"bench-product-{run}", price=1000, description="bench", quantity=1000, category_id=category.id)
        db.add(product)
        password = hash_password(uuid.uuid4().hex)  # nobody logs in with it
        users = [Users(name=f"bench-fan-{i}", email=f"bench-{run}-{i}@example.com", hashed_password=password,
                       role="fan", is_verified=True) for i in range(fans)]
        db.add_all(users)
        db.commit()
        return {
            "run": run,
            "concert_id": str(concert.id),
            "ticket_type_id": str(tier.id),
            "ticket_amount": with_tax(TIER_PRICE),
            "seats": seats,
            "product_id": str(product.id),
            "fans": [{"id": str(u.id), "token": create_access_token({"sub": str(u.id)})} for u in users],
        }
    finally:
        db.close()


def check(plan: dict) -> dict:
    db = session()
    try:
        tier = db.get(TicketType, uuid.UUID(plan["ticket_type_id"]))
        sold = db.query(Ticket).filter(Ticket.ticket_type_id == tier.id, Ticket.status == TicketStatus.paid).count()
        return {"seats": tier.total_quantity, "sold_quantity": tier.sold_quantity, "paid_tickets": sold,
                "ok": sold == tier.sold_quantity <= tier.total_quantity}
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("seed")
    s.add_argument("--fans", type=int, default=100)
    s.add_argument("--seats", type=int, default=20)
    s.add_argument("--out", default="benchmark/plan.json")
    c = sub.add_parser("check")
    c.add_argument("--plan", default="benchmark/plan.json")
    args = parser.parse_args()

    if args.command == "seed":
        plan = seed(args.fans, args.seats)
        Path(args.out).write_text(json.dumps(plan, indent=2))
        print(f"seeded run {plan['run']}: {args.fans} fans, {args.seats} seats -> {args.out}")
    else:
        result = check(json.loads(Path(args.plan).read_text()))
        print(json.dumps(result))
        sys.exit(0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
