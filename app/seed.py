from datetime import date

from sqlalchemy import delete, exists, select
from sqlalchemy.orm import Session

from app.fifo import recalculate_all_fifo
from app.models import Marketplace, MarketplaceProductMapping, Product, Receipt, Sale, SaleExpense


EXPENSE_TYPES = ("commission", "logistics", "ads")


def seed_initial_data(session: Session) -> None:
    if session.scalar(select(exists(select(Product.id)) | exists(select(Marketplace.id)))):
        return

    a = Product(sku="SKU-A", name="Товар А")
    b = Product(sku="SKU-B", name="Товар Б")
    ozon = Marketplace(code="ozon", name="Ozon")
    wb = Marketplace(code="wb", name="Wildberries")
    session.add_all([a, b, ozon, wb])
    session.flush()
    for product, marketplace, external_sku in (
        (a, ozon, "OZ-1001"), (a, wb, "WB-2001"), (b, ozon, "OZ-1002"), (b, wb, "WB-2002")
    ):
        session.add(MarketplaceProductMapping(
            product_id=product.id, marketplace_id=marketplace.id, external_sku=external_sku,
        ))
    for product, day, quantity, cost in ((a, 1, 1, 80_000), (a, 3, 3, 100_000), (b, 4, 5, 60_000)):
        session.add(Receipt(
            product_id=product.id, receipt_date=date(2026, 12, day), quantity=quantity, unit_cost_kopeks=cost,
        ))
    sales = []
    for product, marketplace, day, quantity, price, expenses in (
        (a, ozon, 5, 2, 150_000, (30_000, 10_000, 15_000)),
        (a, wb, 6, 1, 150_000, (15_000, 5_000, 10_000)),
        (b, ozon, 7, 2, 120_000, (24_000, 12_000, 8_000)),
    ):
        sale = Sale(
            product_id=product.id, marketplace_id=marketplace.id, sale_date=date(2026, 12, day),
            quantity=quantity, unit_price_kopeks=price,
        )
        session.add(sale)
        sales.append((sale, expenses))
    session.flush()
    for sale, expenses in sales:
        session.add_all(
            SaleExpense(sale_id=sale.id, expense_type=kind, amount_kopeks=amount)
            for kind, amount in zip(EXPENSE_TYPES, expenses, strict=True)
        )
    recalculate_all_fifo(session)


def reset_to_initial_data(session: Session) -> None:
    for model in (Sale, Receipt, MarketplaceProductMapping, Product, Marketplace):
        session.execute(delete(model))
    seed_initial_data(session)
