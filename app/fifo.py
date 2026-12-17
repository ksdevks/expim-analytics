from collections import deque
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Product, Receipt, Sale, SaleFifoAllocation


class InsufficientStockError(ValueError):
    def __init__(self, product_name: str, sale_date: date, requested_qty: int, available_qty: int):
        self.product_name = product_name
        self.sale_date = sale_date
        self.requested_qty = requested_qty
        self.available_qty = available_qty
        self.shortfall_qty = requested_qty - available_qty
        super().__init__(
            f"Недостаточно остатков для товара {product_name} на {sale_date}: "
            f"нужно {requested_qty} шт., доступно {available_qty} шт., не хватает {self.shortfall_qty} шт."
        )


def recalculate_fifo_for_product(session: Session, product_id: int) -> None:
    product = session.get(Product, product_id)
    if product is None:
        raise ValueError("Товар не найден")
    receipts = iter(session.scalars(
        select(Receipt).where(Receipt.product_id == product_id).order_by(Receipt.receipt_date, Receipt.id)
    ))
    product_sales = select(Sale).where(Sale.product_id == product_id)
    sales = session.scalars(product_sales.order_by(Sale.sale_date, Sale.id))
    open_lots = deque()
    next_receipt = next(receipts, None)
    available = 0
    allocations = []
    for sale in sales:
        while next_receipt is not None and next_receipt.receipt_date <= sale.sale_date:
            open_lots.append((next_receipt, next_receipt.quantity))
            available += next_receipt.quantity
            next_receipt = next(receipts, None)
        if available < sale.quantity:
            raise InsufficientStockError(product.name, sale.sale_date, sale.quantity, available)
        needed = sale.quantity
        while needed:
            receipt, remaining = open_lots.popleft()
            quantity = min(needed, remaining)
            allocations.append(SaleFifoAllocation(
                sale_id=sale.id, receipt_id=receipt.id, quantity=quantity,
                unit_cost_kopeks=receipt.unit_cost_kopeks, total_cost_kopeks=quantity * receipt.unit_cost_kopeks,
            ))
            if remaining > quantity:
                open_lots.appendleft((receipt, remaining - quantity))
            needed -= quantity
        available -= sale.quantity

    sale_ids = product_sales.with_only_columns(Sale.id)
    session.execute(delete(SaleFifoAllocation).where(SaleFifoAllocation.sale_id.in_(sale_ids)))
    session.add_all(allocations)
    session.flush()


def recalculate_all_fifo(session: Session) -> None:
    for product_id in session.scalars(select(Product.id).order_by(Product.id)).all():
        recalculate_fifo_for_product(session, product_id)
