def test_first_sale_period_with_historical_inventory(client):
    report = client.get("/api/analytics", params={"date_from": "2026-12-01", "date_to": "2026-12-05"}).json()
    summary = report["summary"]
    assert summary["revenue_kopeks"] == 300_000
    assert summary["cogs_kopeks"] == 180_000
    assert summary["expenses_kopeks"] == 55_000
    assert summary["profit_kopeks"] == 65_000
    assert summary["inventory_value_kopeks"] == 500_000
    assert report["filters"] == {
        "date_from": "2026-12-01", "date_to": "2026-12-05", "as_of_date": "2026-12-05",
        "min_date": "2026-12-01", "max_date": "2026-12-07",
    }
    assert [(row["remaining_qty"], row["remaining_value_kopeks"]) for row in report["by_product"]] == [
        (2, 200_000), (5, 300_000),
    ]
    assert [(row["status"], row["consumed_qty_as_of"], row["remaining_qty_as_of"]) for row in report["receipts"]] == [
        ("depleted", 1, 0), ("partial", 1, 2), ("in_stock", 0, 5),
    ]
    assert [row["remaining_qty"] for row in report["products"]] == [1, 3]


def test_late_period_uses_allocations_from_full_history(client):
    report = client.get("/api/analytics", params={"date_from": "2026-12-06", "date_to": "2026-12-07"}).json()
    wb_sale, _ = report["sales"]
    assert wb_sale["marketplace_code"] == "wb"
    assert wb_sale["cogs_kopeks"] == 100_000
    assert wb_sale["allocations"][0]["receipt_id"] == 2
    assert report["summary"]["cogs_kopeks"] == 220_000
    assert report["summary"]["receipts_count"] == 0
    assert all(not row["in_period"] for row in report["receipts"])


def test_upper_bound_excludes_future_lots_and_lower_bound_keeps_all_time_stock(client):
    early = client.get("/api/analytics", params={"date_to": "2026-12-02"}).json()
    assert [row["id"] for row in early["receipts"]] == [1]
    assert early["summary"]["inventory_value_kopeks"] == 80_000
    assert early["summary"]["margin_percent"] is None
    later = client.get("/api/analytics", params={"date_from": "2026-12-07"}).json()
    assert later["filters"]["as_of_date"] is None
    assert later["summary"]["inventory_value_kopeks"] == 280_000


def test_invalid_period_returns_400(client):
    response = client.get("/api/analytics", params={"date_from": "2026-12-07", "date_to": "2026-12-01"})
    assert response.status_code == 400
    assert response.json()["detail"]
