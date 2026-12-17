from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from sqlalchemy import text


def test_analytics_and_products(client):
    response = client.get("/api/analytics?date_from=&date_to=")
    assert response.status_code == 200
    assert response.json()["summary"]["sales_count"] == 3
    assert [item["sku"] for item in client.get("/api/products").json()] == ["SKU-A", "SKU-B"]
    data = {"sku": "NEW", "name": "Новый товар"}
    created = client.post("/api/products", json=data)
    assert created.status_code == 201
    assert created.json()["sku"] == "NEW"
    assert client.post("/api/products", json=data).status_code == 409


def test_create_receipt_and_sale(client):
    receipt = client.post("/api/receipts", json={
        "product_id": 1, "receipt_date": "2026-12-08", "quantity": 2, "unit_cost": "12.34",
    })
    assert receipt.status_code == 201
    assert receipt.json()["receipt"]["unit_cost_kopeks"] == 1234
    assert receipt.json()["summary"]["inventory_value_kopeks"] == 282_468
    sale = client.post("/api/sales", json={
        "product_id": 1, "marketplace_id": 1, "sale_date": "2026-12-08", "quantity": 2, "unit_price": "2000",
    })
    assert sale.status_code == 201
    body = sale.json()
    assert body["sale"]["expenses_kopeks"] == 0
    assert body["summary"]["sales_count"] == 4
    assert body["allocations"] == body["sale"]["allocations"]
    assert [lot["receipt_id"] for lot in body["allocations"]] == [2, receipt.json()["receipt"]["id"]]


def test_sale_insufficient_stock_returns_400(client):
    before = client.get("/api/analytics").json()
    response = client.post("/api/sales", json={
        "product_id": 1, "marketplace_id": 1, "sale_date": "2026-12-08", "quantity": 9, "unit_price": "1500",
    })
    assert response.status_code == 400
    assert "доступно 1 шт." in response.json()["detail"]
    assert client.get("/api/analytics").json() == before


def test_concurrent_sales_cannot_both_consume_the_last_unit(client):
    barrier = Barrier(2, timeout=5)

    def sell():
        barrier.wait()
        return client.post("/api/sales", json={
            "product_id": 1, "marketplace_id": 1, "sale_date": "2026-12-08",
            "quantity": 1, "unit_price": "1500",
        }).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = [executor.submit(sell), executor.submit(sell)]
        assert sorted(request.result() for request in requests) == [201, 400]
    report = client.get("/api/analytics").json()
    assert report["summary"]["sales_count"] == 4
    assert report["by_product"][0]["remaining_qty"] == 0


def test_input_and_foreign_key_validation(client):
    data = {"product_id": 1, "receipt_date": "2026-12-08", "quantity": 1, "unit_cost": 0.33}
    assert client.post("/api/receipts", json=data).status_code == 422
    assert client.post("/api/receipts", json=dict(data, unit_cost="0.33", quantity=0)).status_code == 422
    assert client.post("/api/receipts", json=dict(data, unit_cost="50000000000000000")).status_code == 422
    assert client.post("/api/receipts", json=dict(data, unit_cost="10", quantity=10_000_000)).status_code == 422
    assert client.post("/api/receipts", json=dict(data, unit_cost="0.33", product_id=999)).status_code == 400


def test_reset_can_be_disabled_via_env(client, monkeypatch):
    monkeypatch.setenv("EXPIM_ALLOW_RESET", "0")
    response = client.post("/api/reset")
    assert response.status_code == 403


def test_reset_restores_demo_data(client):
    before = client.get("/api/analytics").json()
    assert client.post("/api/products", json={"sku": "RESET", "name": "Временный"}).status_code == 201
    assert client.post("/api/receipts", json={
        "product_id": 1, "receipt_date": "2026-12-02", "quantity": 1, "unit_cost": "700",
    }).status_code == 201
    response = client.post("/api/reset")
    assert response.status_code == 200
    assert response.json()["summary"] == before["summary"]
    assert [row["sku"] for row in response.json()["products"]] == ["SKU-A", "SKU-B"]
    assert [row["allocations"] for row in response.json()["sales"]] == [
        row["allocations"] for row in before["sales"]
    ]


def test_sql_queries_are_executable(client, session):
    response = client.get("/api/sql-queries")
    assert response.status_code == 200
    queries = response.json()
    cases = {
        "product_pnl_and_inventory": ("revenue_kopeks", 450_000),
        "marketplace_pnl": ("revenue_kopeks", 540_000),
        "expense_breakdown_by_channel_product": ("total_expenses", 55_000),
        "inventory_lots_as_of": ("remaining_qty", 0),
    }
    for name, (key, expected) in cases.items():
        row = session.execute(text(queries[name]), {"date_from": None, "date_to": None, "as_of_date": None})
        assert row.mappings().first()[key] == expected


def test_server_rendered_root(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "EXPIM" in response.text
