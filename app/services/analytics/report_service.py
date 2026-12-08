import uuid

from sqlalchemy.orm import Session

from app.db.models.analytics import FactLotteryConversion, FactSalesByConcert
from app.db.models.events import Concert
from app.db.models.identity import Users
from app.exception.common import ForbiddenError, NotFoundError
from app.schema.analytics import ConcertAnalyticsRead, LotteryFunnel, SalesByDay
from app.schema.identity import UserRole


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


class AnalyticsReportService:
    """Reads only the analytics facts (plus the concert row, for scoping). Numbers lag the OLTP by
    at most one ETL interval."""

    @staticmethod
    def concert_report(db: Session, concert_id: uuid.UUID, current_user: Users) -> ConcertAnalyticsRead:
        concert = db.get(Concert, concert_id)
        if not concert:
            raise NotFoundError("Concert not found")
        if current_user.role == UserRole.manager and current_user.company_id != concert.company_id:
            raise ForbiddenError("Managers can only see analytics for their own company's concerts")

        rows = (
            db.query(FactSalesByConcert)
            .filter(FactSalesByConcert.concert_id == concert_id)
            .order_by(FactSalesByConcert.day, FactSalesByConcert.sale_method)
            .all()
        )
        lottery = db.get(FactLotteryConversion, concert_id)
        entries, wins, losses, paid = (lottery.entries, lottery.wins, lottery.losses, lottery.paid_wins) if lottery else (0, 0, 0, 0)
        return ConcertAnalyticsRead(
            concert_id=concert_id,
            tickets_sold=sum(r.tickets_sold for r in rows),
            revenue=sum(r.revenue for r in rows),
            by_day=[SalesByDay(day=r.day, sale_method=r.sale_method, tickets_sold=r.tickets_sold, revenue=r.revenue) for r in rows],
            lottery=LotteryFunnel(entries=entries, wins=wins, losses=losses, paid_wins=paid,
                                  win_rate=_ratio(wins, wins + losses), payment_rate=_ratio(paid, wins)),
        )
