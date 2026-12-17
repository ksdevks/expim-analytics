from datetime import date, datetime

from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.current_timestamp())


class Marketplace(Base):
    __tablename__ = "marketplaces"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str] = mapped_column(unique=True)


class MarketplaceProductMapping(Base):
    __tablename__ = "marketplace_product_mappings"
    __table_args__ = (
        UniqueConstraint("marketplace_id", "external_sku"),
        UniqueConstraint("product_id", "marketplace_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    marketplace_id: Mapped[int] = mapped_column(ForeignKey("marketplaces.id"))
    external_sku: Mapped[str]


class Receipt(Base):
    __tablename__ = "receipts"
    __table_args__ = (CheckConstraint("quantity > 0"), CheckConstraint("unit_cost_kopeks >= 0"))

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    receipt_date: Mapped[date]
    quantity: Mapped[int]
    unit_cost_kopeks: Mapped[int]
    supplier_note: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.current_timestamp())


class Sale(Base):
    __tablename__ = "sales"
    __table_args__ = (CheckConstraint("quantity > 0"), CheckConstraint("unit_price_kopeks >= 0"))

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    marketplace_id: Mapped[int] = mapped_column(ForeignKey("marketplaces.id"))
    sale_date: Mapped[date]
    quantity: Mapped[int]
    unit_price_kopeks: Mapped[int]
    external_order_id: Mapped[str | None]
    comment: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.current_timestamp())


class SaleExpense(Base):
    __tablename__ = "sale_expenses"
    __table_args__ = (
        CheckConstraint("expense_type IN ('commission', 'logistics', 'ads')"),
        CheckConstraint("amount_kopeks >= 0"),
        UniqueConstraint("sale_id", "expense_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id", ondelete="CASCADE"))
    expense_type: Mapped[str]
    amount_kopeks: Mapped[int]


class SaleFifoAllocation(Base):
    __tablename__ = "sale_fifo_allocations"
    __table_args__ = (
        CheckConstraint("quantity > 0"),
        CheckConstraint("unit_cost_kopeks >= 0"),
        CheckConstraint("total_cost_kopeks >= 0"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id", ondelete="CASCADE"), index=True)
    receipt_id: Mapped[int] = mapped_column(ForeignKey("receipts.id"), index=True)
    quantity: Mapped[int]
    unit_cost_kopeks: Mapped[int]
    total_cost_kopeks: Mapped[int]
