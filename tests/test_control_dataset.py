def test_seed_summary_and_groups(client):
    response = client.get("/api/analytics")
    assert response.status_code == 200
    report = response.json()
    summary = report["summary"]
    expected = {
        "revenue_kopeks": 690_000, "cogs_kopeks": 400_000, "expenses_kopeks": 129_000,
        "commission_kopeks": 69_000, "logistics_kopeks": 27_000, "ads_kopeks": 33_000,
        "profit_kopeks": 161_000, "margin_percent": "23.33", "inventory_value_kopeks": 280_000,
        "inventory_units": 4, "sales_count": 3, "receipts_count": 3,
        "revenue_fmt": "6 900 ₽", "margin_fmt": "23,33%",
    }
    assert {key: summary[key] for key in expected} == expected
    assert {
        row["name"]: (row["remaining_qty"], row["remaining_value_kopeks"], row["profit_kopeks"])
        for row in report["by_product"]
    } == {"Товар А": (1, 100_000, 85_000), "Товар Б": (3, 180_000, 76_000)}
    assert {row["code"]: row["profit_kopeks"] for row in report["by_marketplace"]} == {
        "ozon": 141_000, "wb": 20_000,
    }
    expense_structure = report["expense_structure"]
    assert expense_structure["commission"]["share_percent"] == "53.49"
    assert [
        (row["marketplace_code"], row["sku"], row["expenses_kopeks"], row["revenue_kopeks"])
        for row in expense_structure["by_channel_product"]
    ] == [("ozon", "SKU-A", 55_000, 300_000), ("ozon", "SKU-B", 44_000, 240_000),
          ("wb", "SKU-A", 30_000, 150_000)]
    assert report["by_product"][0]["external_skus"] == {"ozon": "OZ-1001", "wb": "WB-2001"}


def test_seed_allocations(client):
    sales = client.get("/api/analytics").json()["sales"]
    assert [
        [(a["receipt_id"], a["receipt_date"], a["quantity"], a["unit_cost_kopeks"], a["total_cost_kopeks"])
         for a in sale["allocations"]]
        for sale in sales
    ] == [
        [(1, "2026-12-01", 1, 80_000, 80_000), (2, "2026-12-03", 1, 100_000, 100_000)],
        [(2, "2026-12-03", 1, 100_000, 100_000)],
        [(3, "2026-12-04", 2, 60_000, 120_000)],
    ]
