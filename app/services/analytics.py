import re
from collections import defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path

from sqlalchemy import func, select, text, union_all
from sqlalchemy.orm import Session

from app.models import Marketplace, MarketplaceProductMapping, Product, Receipt, Sale, SaleFifoAllocation
from app.money import calc_margin_percent, format_percent, format_rubles
from app.seed import EXPENSE_TYPES


@lru_cache(maxsize=1)
def _load_reporting_sql():
    source = (Path(__file__).resolve().parents[1] / "sql" / "reports.sql").read_text(encoding="utf-8")
    _, *parts = re.split(r"^-- name: (\w+)[ \t]*$", source, flags=re.MULTILINE)
    return {name: query.strip() for name, query in zip(parts[::2], parts[1::2], strict=True)}


def get_reporting_sql_queries() -> dict[str, str]:
    return _load_reporting_sql().copy()


def _query(session, name, **params):
    statement = text(_load_reporting_sql()[name])
    params = {key: value.isoformat() if isinstance(value, date) else value for key, value in params.items()}
    return [dict(row) for row in session.execute(statement, params).mappings()]


def _with_expenses(row):
    row["expenses_kopeks"] = row.pop("total_expenses")
    for key in ("revenue", "expenses", *EXPENSE_TYPES):
        row[f"{key}_fmt"] = format_rubles(row[f"{key}_kopeks"])
    return row


def _with_pnl(row):
    _with_expenses(row)
    for key in ("cogs", "profit"):
        row[f"{key}_fmt"] = format_rubles(row[f"{key}_kopeks"])
    margin = calc_margin_percent(row["profit_kopeks"], row["revenue_kopeks"])
    row.update(margin_percent=None if margin is None else str(margin), margin_fmt=format_percent(margin))
    return row


def _allocation_details(session, date_from, date_to):
    statement = (
        select(SaleFifoAllocation, Receipt.receipt_date)
        .join(Receipt, Receipt.id == SaleFifoAllocation.receipt_id)
        .join(Sale, Sale.id == SaleFifoAllocation.sale_id)
        .order_by(Receipt.receipt_date, Receipt.id)
    )
    if date_from is not None:
        statement = statement.where(Sale.sale_date >= date_from)
    if date_to is not None:
        statement = statement.where(Sale.sale_date <= date_to)
    by_sale = defaultdict(list)
    for allocation, receipt_date in session.execute(statement):
        by_sale[allocation.sale_id].append({
            "receipt_id": allocation.receipt_id, "receipt_date": receipt_date, "quantity": allocation.quantity,
            "unit_cost_kopeks": allocation.unit_cost_kopeks, "total_cost_kopeks": allocation.total_cost_kopeks,
            "unit_cost_fmt": format_rubles(allocation.unit_cost_kopeks),
            "total_cost_fmt": format_rubles(allocation.total_cost_kopeks),
        })
    return by_sale


def get_product_catalog(session: Session, lots=None, mappings=None) -> list[dict]:
    if lots is None:
        lots = _query(session, "inventory_lots_as_of", as_of_date=None)
    if mappings is None:
        mappings = _external_skus(session)
    stock = defaultdict(lambda: [0, 0])
    for lot in lots:
        totals = stock[lot["product_id"]]
        totals[0] += lot["remaining_qty"]
        totals[1] += lot["remaining_value_kopeks"]
    products = []
    for product in session.execute(select(Product.__table__).order_by(Product.id)).mappings():
        quantity, value = stock[product["id"]]
        products.append(dict(
            product, remaining_qty=quantity, remaining_value_kopeks=value,
            remaining_value_fmt=format_rubles(value), external_skus=mappings.get(product["id"], {}),
        ))
    return products


def _external_skus(session):
    mappings = defaultdict(dict)
    statement = select(
        MarketplaceProductMapping.product_id, Marketplace.code, MarketplaceProductMapping.external_sku,
    ).join(Marketplace, Marketplace.id == MarketplaceProductMapping.marketplace_id)
    for product_id, code, sku in session.execute(statement):
        mappings[product_id][code] = sku
    return mappings


def build_dashboard_report(session: Session, date_from: date | None = None, date_to: date | None = None) -> dict:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise ValueError("Дата начала периода должна быть не позже даты окончания")
    period = {"date_from": date_from, "date_to": date_to}
    dates = union_all(select(Receipt.receipt_date.label("day")), select(Sale.sale_date)).subquery()
    min_date, max_date = session.execute(select(func.min(dates.c.day), func.max(dates.c.day))).one()
    lots = _query(session, "inventory_lots_as_of", as_of_date=date_to)
    mappings = _external_skus(session)
    products = _query(session, "product_pnl_and_inventory", **period, as_of_date=date_to)
    for product in products:
        _with_pnl(product)
        product["remaining_value_fmt"] = format_rubles(product["remaining_value_kopeks"])
        product["external_skus"] = mappings.get(product["product_id"], {})
    marketplaces = [
        _with_pnl(row) for row in _query(session, "marketplace_pnl", **period)
    ]
    allocations = _allocation_details(session, date_from, date_to)
    sales = _query(session, "sales_in_period", **period)
    for sale in sales:
        _with_pnl(sale)
        sale["sale_date"] = date.fromisoformat(sale["sale_date"])
        sale["allocations"] = allocations[sale["id"]]
        sale["unit_price_fmt"] = format_rubles(sale["unit_price_kopeks"])

    receipts = []
    for lot in lots:
        receipt_date = date.fromisoformat(lot["receipt_date"])
        remaining = lot["remaining_qty"]
        value = lot["remaining_value_kopeks"]
        status = "depleted" if remaining == 0 else "partial" if lot["consumed_qty"] else "in_stock"
        receipts.append(dict(
            lot, receipt_date=receipt_date, status=status,
            unit_cost_fmt=format_rubles(lot["unit_cost_kopeks"]),
            consumed_qty_as_of=lot["consumed_qty"], remaining_qty_as_of=remaining,
            remaining_value_kopeks_as_of=value, remaining_value_fmt_as_of=format_rubles(value),
            in_period=date_from is None or receipt_date >= date_from,
        ))

    summary = {
        f"{name}_kopeks": sum(row[f"{name}_kopeks"] for row in marketplaces)
        for name in ("revenue", "cogs", "profit", *EXPENSE_TYPES)
    }
    total_expenses = sum(row["expenses_kopeks"] for row in marketplaces)
    inventory_value = sum(row["remaining_value_kopeks"] for row in products)
    summary.update(
        total_expenses=total_expenses, inventory_value_kopeks=inventory_value,
        inventory_value_fmt=format_rubles(inventory_value),
        inventory_units=sum(row["remaining_qty"] for row in products),
        sales_count=len(sales), receipts_count=sum(row["in_period"] for row in receipts),
    )
    _with_pnl(summary)
    expense_structure = {
        "total_expenses_kopeks": total_expenses, "total_expenses_fmt": format_rubles(total_expenses),
        "by_channel_product": [
            _with_expenses(row) for row in _query(session, "expense_breakdown_by_channel_product", **period)
        ],
    }
    for kind in EXPENSE_TYPES:
        amount = summary[f"{kind}_kopeks"]
        share = calc_margin_percent(amount, total_expenses)
        expense_structure[kind] = {
            "amount_kopeks": amount, "amount_fmt": format_rubles(amount),
            "share_percent": None if share is None else str(share), "share_fmt": format_percent(share),
        }
    return {
        "filters": dict(period, as_of_date=date_to, min_date=min_date, max_date=max_date),
        "summary": summary,
        "by_product": products,
        "by_marketplace": marketplaces,
        "expense_structure": expense_structure,
        "sales": sales,
        "receipts": receipts,
        "products": get_product_catalog(session, lots if date_to is None else None, mappings),
        "marketplaces": [
            dict(row) for row in session.execute(select(Marketplace.__table__).order_by(Marketplace.id)).mappings()
        ],
    }
