from sqlalchemy import BigInteger, Column, Date, Integer, String
from sqlalchemy.dialects.postgresql import UUID

from app.db.base_class import Base

# Fact tables in the `analytics` schema, written only by app/services/analytics/etl.py. No foreign
# keys to OLTP tables on purpose: facts are rebuilt from domain_events, not joined to live rows.


class FactSalesByConcert(Base):
    __tablename__ = "fact_sales_by_concert"
    __table_args__ = {"schema": "analytics"}

    concert_id = Column(UUID(as_uuid=True), primary_key=True)
    day = Column(Date, primary_key=True)  # Asia/Tokyo
    sale_method = Column(String(16), primary_key=True)  # direct | lottery
    tickets_sold = Column(Integer, nullable=False, server_default="0")
    revenue = Column(BigInteger, nullable=False, server_default="0")  # yen, tax included


class FactLotteryConversion(Base):
    __tablename__ = "fact_lottery_conversion"
    __table_args__ = {"schema": "analytics"}

    concert_id = Column(UUID(as_uuid=True), primary_key=True)
    entries = Column(Integer, nullable=False, server_default="0")
    wins = Column(Integer, nullable=False, server_default="0")
    losses = Column(Integer, nullable=False, server_default="0")
    paid_wins = Column(Integer, nullable=False, server_default="0")


class FactFanActivity(Base):
    __tablename__ = "fact_fan_activity"
    __table_args__ = {"schema": "analytics"}

    user_id = Column(UUID(as_uuid=True), primary_key=True)
    day = Column(Date, primary_key=True)  # Asia/Tokyo
    tickets_bought = Column(Integer, nullable=False, server_default="0")
    lottery_entries = Column(Integer, nullable=False, server_default="0")
    orders = Column(Integer, nullable=False, server_default="0")
    spend = Column(BigInteger, nullable=False, server_default="0")  # yen, tax included
