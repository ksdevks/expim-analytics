from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.fifo import InsufficientStockError
from app.models import Sale, SaleExpense, SaleFifoAllocation
from app.money import calc_margin_percent, format_percent, format_rubles, kopeks_to_decimal, parse_rubles_to_kopeks
from app.schemas import SaleCreate
from app.services.operations import create_sale


def test_backdated_receipt_reprices_sales_and_remaining_inventory(client):
    response = client.post("/api/receipts", json={
        "product_id": 1, "receipt_date": "2026-12-02", "quantity": 2, "unit_cost": "700",
    })
    assert response.status_code == 201
    summary = response.json()["summary"]
    assert (summary["cogs_kopeks"], summary["profit_kopeks"], summary["inventory_value_kopeks"]) == (
        340_000, 221_000, 480_000,
    )
    first_sale, wb_sale, _ = client.get("/api/analytics").json()["sales"]
    new_receipt_id = response.json()["receipt"]["id"]
    assert [lot["receipt_id"] for lot in first_sale["allocations"]] == [1, new_receipt_id]
    assert [lot["receipt_id"] for lot in wb_sale["allocations"]] == [new_receipt_id]


def test_backdated_sale_reallocates_existing_sales(client):
    response = client.post("/api/sales", json={
        "product_id": 1, "marketplace_id": 1, "sale_date": "2026-12-02", "quantity": 1, "unit_price": 1500,
    })
    assert response.status_code == 201
    assert response.json()["allocations"][0]["receipt_id"] == 1
    report = client.get("/api/analytics").json()
    assert report["sales"][1]["allocations"][0]["receipt_id"] == 2
    assert report["sales"][1]["allocations"][0]["quantity"] == 2
    assert report["summary"]["cogs_kopeks"] == 500_000
    assert report["summary"]["inventory_value_kopeks"] == 180_000


def test_same_day_receipts_and_sales_use_id_order(client):
    product = client.post("/api/products", json={"sku": "SAME-DAY", "name": "Один день"}).json()
    receipt_ids = []
    for cost in ("3.25", "1.75"):
        response = client.post("/api/receipts", json={
            "product_id": product["id"], "receipt_date": "2026-12-08", "quantity": 1, "unit_cost": cost,
        })
        assert response.status_code == 201
        receipt_ids.append(response.json()["receipt"]["id"])
    for receipt_id, cost in zip(receipt_ids, (325, 175), strict=True):
        response = client.post("/api/sales", json={
            "product_id": product["id"], "marketplace_id": 1, "sale_date": "2026-12-08",
            "quantity": 1, "unit_price": "10",
        })
        assert response.status_code == 201
        allocation, = response.json()["allocations"]
        assert (allocation["receipt_id"], allocation["unit_cost_kopeks"]) == (receipt_id, cost)


@pytest.mark.parametrize(
    ("sale_date", "quantity", "failure_date", "requested", "available"),
    [
        ("2026-12-02", 2, date(2026, 12, 2), 2, 1),
        ("2026-12-04", 2, date(2026, 12, 6), 1, 0),
    ],
)
def test_stock_error_rolls_back_sale_expenses_and_allocations(
    session, sale_date, quantity, failure_date, requested, available,
):
    tables = (Sale.__table__, SaleExpense.__table__, SaleFifoAllocation.__table__)
    with session.begin():
        before = [session.execute(select(table).order_by(table.c.id)).all() for table in tables]
    with pytest.raises(InsufficientStockError) as raised:
        create_sale(session, SaleCreate(
            product_id=1, marketplace_id=1, sale_date=sale_date, quantity=quantity, unit_price="1", ads="0.33",
        ))
    failure = raised.value
    assert (failure.product_name, failure.sale_date, failure.requested_qty, failure.available_qty) == (
        "Товар А", failure_date, requested, available,
    )
    assert failure.shortfall_qty == requested - available
    assert not session.in_transaction()
    with session.begin():
        assert [session.execute(select(table).order_by(table.c.id)).all() for table in tables] == before


def test_fractional_rubles_remain_exact_end_to_end(client):
    product_id = client.post("/api/products", json={"sku": "FRACTION", "name": "Копейки"}).json()["id"]
    receipt = client.post("/api/receipts", json={
        "product_id": product_id, "receipt_date": "2026-12-08", "quantity": 3, "unit_cost": "0.33",
    })
    assert receipt.status_code == 201
    sale = client.post("/api/sales", json={
        "product_id": product_id, "marketplace_id": 1, "sale_date": "2026-12-08",
        "quantity": 3, "unit_price": "123.45", "commission": "0.33",
    }).json()["sale"]
    assert (sale["revenue_kopeks"], sale["cogs_kopeks"], sale["expenses_kopeks"], sale["profit_kopeks"]) == (
        37_035, 99, 33, 36_903,
    )
    assert kopeks_to_decimal(36_903) == Decimal("369.03")
    assert format_rubles(161_050) == "1 610,50 ₽"
    assert format_rubles(-50_000) == "-500 ₽"
    assert parse_rubles_to_kopeks(Decimal("-0.33"), allow_negative=True) == -33
    assert calc_margin_percent(1, 32) == Decimal("3.13")
    assert format_percent(calc_margin_percent(0, 0)) == "—"


@pytest.mark.parametrize("value", [0.33, True, "NaN", "-1", "0.001", "1.230", Decimal("Infinity")])
def test_invalid_rubles(value):
    with pytest.raises(ValueError):
        parse_rubles_to_kopeks(value)
