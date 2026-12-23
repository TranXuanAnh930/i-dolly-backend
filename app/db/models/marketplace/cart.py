import uuid

from sqlalchemy import BigInteger, Column, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base_class import Base


class Cart(Base):

    __tablename__ = "cart"

    id = Column(UUID(as_uuid=True), primary_key=True, index=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    product_id = Column(UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    quantity = Column(Integer, server_default="1", nullable=False)
    price = Column(Integer, nullable=False)  # yen, tax-exclusive
    total_price = Column(BigInteger, nullable=False)  # price * quantity
    
    product = relationship("Product", back_populates="cart_items")
    user  = relationship("Users", back_populates="cart")

    __table_args__ = (
        UniqueConstraint('user_id', 'product_id', name='uq_cart_user_id_product_id'),
    )