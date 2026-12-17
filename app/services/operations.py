from contextlib import nullcontext

from sqlalchemy.orm import Session

from app.fifo import recalculate_fifo_for_product
from app.models import Product, Receipt, Sale, SaleExpense
from app.money import MAX_QUANTITY, parse_rubles_to_kopeks
from app.schemas import ProductCreate, ReceiptCreate, SaleCreate
from app.seed import EXPENSE_TYPES, reset_to_initial_data


def create_product(session: Session, data: ProductCreate) -> Product:
    with session.begin():
        product = Product(sku=data.sku, name=data.name)
        session.add(product)
        session.flush()
    return product


def create_receipt(session: Session, data: ReceiptCreate, *, commit: bool = True) -> Receipt:
    if type(data.quantity) is not int or data.quantity <= 0 or data.quantity > MAX_QUANTITY:
        raise ValueError(f"Количество должно быть целым числом от 1 до {MAX_QUANTITY}")
    receipt = Receipt(
        product_id=data.product_id, receipt_date=data.receipt_date, quantity=data.quantity,
        unit_cost_kopeks=parse_rubles_to_kopeks(data.unit_cost), supplier_note=data.supplier_note,
    )
    # API callers own the transaction when they also need a report from the same snapshot.
    with session.begin() if commit else nullcontext():
        session.add(receipt)
        session.flush()
        recalculate_fifo_for_product(session, receipt.product_id)
    return receipt


def create_sale(session: Session, data: SaleCreate, *, commit: bool = True) -> Sale:
    if type(data.quantity) is not int or data.quantity <= 0 or data.quantity > MAX_QUANTITY:
        raise ValueError(f"Количество должно быть целым числом от 1 до {MAX_QUANTITY}")
    sale = Sale(
        product_id=data.product_id, marketplace_id=data.marketplace_id, sale_date=data.sale_date,
        quantity=data.quantity, unit_price_kopeks=parse_rubles_to_kopeks(data.unit_price),
        external_order_id=data.external_order_id, comment=data.comment,
    )
    expenses = {kind: parse_rubles_to_kopeks(getattr(data, kind)) for kind in EXPENSE_TYPES}
    with session.begin() if commit else nullcontext():
        session.add(sale)
        session.flush()
        session.add_all(
            SaleExpense(sale_id=sale.id, expense_type=kind, amount_kopeks=amount)
            for kind, amount in expenses.items()
        )
        recalculate_fifo_for_product(session, sale.product_id)
    return sale


def reset_demo_data(session: Session, *, commit: bool = True) -> None:
    with session.begin() if commit else nullcontext():
        reset_to_initial_data(session)
