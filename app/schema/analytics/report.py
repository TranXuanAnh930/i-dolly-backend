import uuid
from datetime import date

from app.schema.base import ApiModel


class SalesByDay(ApiModel):
    day: date  # Asia/Tokyo
    sale_method: str  # direct | lottery
    tickets_sold: int
    revenue: int  # yen, tax included


class LotteryFunnel(ApiModel):
    entries: int
    wins: int
    losses: int
    paid_wins: int
    win_rate: float | None  # wins / (wins + losses), once something was drawn
    payment_rate: float | None  # paid_wins / wins


class ConcertAnalyticsRead(ApiModel):
    concert_id: uuid.UUID
    tickets_sold: int
    revenue: int
    by_day: list[SalesByDay]
    lottery: LotteryFunnel
