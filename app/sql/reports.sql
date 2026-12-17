-- name: product_pnl_and_inventory
WITH period_sales AS (
    SELECT * FROM sales
    WHERE (:date_from IS NULL OR sale_date >= :date_from)
      AND (:date_to IS NULL OR sale_date <= :date_to)
), sale_costs AS (
    SELECT a.sale_id, SUM(a.total_cost_kopeks) AS cogs_kopeks
    FROM sale_fifo_allocations a JOIN period_sales s ON s.id = a.sale_id
    GROUP BY a.sale_id
), sale_expense_totals AS (
    SELECT e.sale_id,
           SUM(CASE WHEN e.expense_type = 'commission' THEN e.amount_kopeks ELSE 0 END) AS commission_kopeks,
           SUM(CASE WHEN e.expense_type = 'logistics' THEN e.amount_kopeks ELSE 0 END) AS logistics_kopeks,
           SUM(CASE WHEN e.expense_type = 'ads' THEN e.amount_kopeks ELSE 0 END) AS ads_kopeks
    FROM sale_expenses e JOIN period_sales s ON s.id = e.sale_id
    GROUP BY e.sale_id
), sale_totals AS (
    SELECT s.*,
           s.quantity * s.unit_price_kopeks AS revenue_kopeks,
           COALESCE(c.cogs_kopeks, 0) AS cogs_kopeks,
           COALESCE(e.commission_kopeks, 0) AS commission_kopeks,
           COALESCE(e.logistics_kopeks, 0) AS logistics_kopeks,
           COALESCE(e.ads_kopeks, 0) AS ads_kopeks
    FROM period_sales s
    LEFT JOIN sale_costs c ON c.sale_id = s.id
    LEFT JOIN sale_expense_totals e ON e.sale_id = s.id
), sale_pnl AS (
    SELECT *, commission_kopeks + logistics_kopeks + ads_kopeks AS total_expenses,
           revenue_kopeks - cogs_kopeks - commission_kopeks - logistics_kopeks - ads_kopeks AS profit_kopeks
    FROM sale_totals
),
lot_consumption AS (
    SELECT a.receipt_id, SUM(a.quantity) AS consumed_qty
    FROM sale_fifo_allocations a JOIN sales s ON s.id = a.sale_id
    WHERE :as_of_date IS NULL OR s.sale_date <= :as_of_date
    GROUP BY a.receipt_id
), lots AS (
    SELECT r.*, COALESCE(c.consumed_qty, 0) AS consumed_qty,
           r.quantity - COALESCE(c.consumed_qty, 0) AS remaining_qty
    FROM receipts r LEFT JOIN lot_consumption c ON c.receipt_id = r.id
    WHERE :as_of_date IS NULL OR r.receipt_date <= :as_of_date
), inventory AS (
    SELECT product_id, SUM(remaining_qty) AS remaining_qty,
           SUM(remaining_qty * unit_cost_kopeks) AS remaining_value_kopeks
    FROM lots GROUP BY product_id
)
SELECT p.id AS product_id, p.sku, p.name,
       COALESCE(SUM(s.revenue_kopeks), 0) AS revenue_kopeks,
       COALESCE(SUM(s.cogs_kopeks), 0) AS cogs_kopeks,
       COALESCE(SUM(s.commission_kopeks), 0) AS commission_kopeks,
       COALESCE(SUM(s.logistics_kopeks), 0) AS logistics_kopeks,
       COALESCE(SUM(s.ads_kopeks), 0) AS ads_kopeks,
       COALESCE(SUM(s.total_expenses), 0) AS total_expenses,
       COALESCE(SUM(s.profit_kopeks), 0) AS profit_kopeks,
       COALESCE(SUM(s.quantity), 0) AS units_sold,
       COALESCE(i.remaining_qty, 0) AS remaining_qty,
       COALESCE(i.remaining_value_kopeks, 0) AS remaining_value_kopeks
FROM products p
LEFT JOIN sale_pnl s ON s.product_id = p.id
LEFT JOIN inventory i ON i.product_id = p.id
GROUP BY p.id
ORDER BY p.id;

-- name: marketplace_pnl
WITH period_sales AS (
    SELECT * FROM sales
    WHERE (:date_from IS NULL OR sale_date >= :date_from)
      AND (:date_to IS NULL OR sale_date <= :date_to)
), sale_costs AS (
    SELECT a.sale_id, SUM(a.total_cost_kopeks) AS cogs_kopeks
    FROM sale_fifo_allocations a JOIN period_sales s ON s.id = a.sale_id
    GROUP BY a.sale_id
), sale_expense_totals AS (
    SELECT e.sale_id,
           SUM(CASE WHEN e.expense_type = 'commission' THEN e.amount_kopeks ELSE 0 END) AS commission_kopeks,
           SUM(CASE WHEN e.expense_type = 'logistics' THEN e.amount_kopeks ELSE 0 END) AS logistics_kopeks,
           SUM(CASE WHEN e.expense_type = 'ads' THEN e.amount_kopeks ELSE 0 END) AS ads_kopeks
    FROM sale_expenses e JOIN period_sales s ON s.id = e.sale_id
    GROUP BY e.sale_id
), sale_totals AS (
    SELECT s.*,
           s.quantity * s.unit_price_kopeks AS revenue_kopeks,
           COALESCE(c.cogs_kopeks, 0) AS cogs_kopeks,
           COALESCE(e.commission_kopeks, 0) AS commission_kopeks,
           COALESCE(e.logistics_kopeks, 0) AS logistics_kopeks,
           COALESCE(e.ads_kopeks, 0) AS ads_kopeks
    FROM period_sales s
    LEFT JOIN sale_costs c ON c.sale_id = s.id
    LEFT JOIN sale_expense_totals e ON e.sale_id = s.id
), sale_pnl AS (
    SELECT *, commission_kopeks + logistics_kopeks + ads_kopeks AS total_expenses,
           revenue_kopeks - cogs_kopeks - commission_kopeks - logistics_kopeks - ads_kopeks AS profit_kopeks
    FROM sale_totals
)
SELECT m.id AS marketplace_id, m.code, m.name,
       COALESCE(SUM(s.revenue_kopeks), 0) AS revenue_kopeks,
       COALESCE(SUM(s.cogs_kopeks), 0) AS cogs_kopeks,
       COALESCE(SUM(s.commission_kopeks), 0) AS commission_kopeks,
       COALESCE(SUM(s.logistics_kopeks), 0) AS logistics_kopeks,
       COALESCE(SUM(s.ads_kopeks), 0) AS ads_kopeks,
       COALESCE(SUM(s.total_expenses), 0) AS total_expenses,
       COALESCE(SUM(s.profit_kopeks), 0) AS profit_kopeks,
       COUNT(s.id) AS sales_count, COALESCE(SUM(s.quantity), 0) AS units_sold
FROM marketplaces m LEFT JOIN sale_pnl s ON s.marketplace_id = m.id
GROUP BY m.id
ORDER BY m.id;

-- name: expense_breakdown_by_channel_product
WITH period_sales AS (
    SELECT * FROM sales
    WHERE (:date_from IS NULL OR sale_date >= :date_from)
      AND (:date_to IS NULL OR sale_date <= :date_to)
), sale_expense_totals AS (
    SELECT e.sale_id,
           SUM(CASE WHEN e.expense_type = 'commission' THEN e.amount_kopeks ELSE 0 END) AS commission_kopeks,
           SUM(CASE WHEN e.expense_type = 'logistics' THEN e.amount_kopeks ELSE 0 END) AS logistics_kopeks,
           SUM(CASE WHEN e.expense_type = 'ads' THEN e.amount_kopeks ELSE 0 END) AS ads_kopeks,
           SUM(e.amount_kopeks) AS total_expenses
    FROM sale_expenses e JOIN period_sales s ON s.id = e.sale_id
    GROUP BY e.sale_id
)
SELECT m.id AS marketplace_id, m.code AS marketplace_code, m.name AS marketplace_name,
       p.id AS product_id, p.sku, p.name AS product_name,
       COALESCE(SUM(e.commission_kopeks), 0) AS commission_kopeks,
       COALESCE(SUM(e.logistics_kopeks), 0) AS logistics_kopeks,
       COALESCE(SUM(e.ads_kopeks), 0) AS ads_kopeks,
       COALESCE(SUM(e.total_expenses), 0) AS total_expenses,
       SUM(s.quantity * s.unit_price_kopeks) AS revenue_kopeks
FROM period_sales s
JOIN marketplaces m ON m.id = s.marketplace_id
JOIN products p ON p.id = s.product_id
LEFT JOIN sale_expense_totals e ON e.sale_id = s.id
GROUP BY m.id, p.id
ORDER BY total_expenses DESC, m.id, p.id;

-- name: inventory_lots_as_of
WITH lot_consumption AS (
    SELECT a.receipt_id, SUM(a.quantity) AS consumed_qty
    FROM sale_fifo_allocations a JOIN sales s ON s.id = a.sale_id
    WHERE :as_of_date IS NULL OR s.sale_date <= :as_of_date
    GROUP BY a.receipt_id
), lots AS (
    SELECT r.*, COALESCE(c.consumed_qty, 0) AS consumed_qty,
           r.quantity - COALESCE(c.consumed_qty, 0) AS remaining_qty
    FROM receipts r LEFT JOIN lot_consumption c ON c.receipt_id = r.id
    WHERE :as_of_date IS NULL OR r.receipt_date <= :as_of_date
)
SELECT lots.*, lots.quantity AS initial_qty, p.name AS product_name, p.sku,
       lots.remaining_qty * lots.unit_cost_kopeks AS remaining_value_kopeks
FROM lots JOIN products p ON p.id = lots.product_id
ORDER BY lots.receipt_date, lots.id;

-- name: sales_in_period
WITH period_sales AS (
    SELECT * FROM sales
    WHERE (:date_from IS NULL OR sale_date >= :date_from)
      AND (:date_to IS NULL OR sale_date <= :date_to)
), sale_costs AS (
    SELECT a.sale_id, SUM(a.total_cost_kopeks) AS cogs_kopeks
    FROM sale_fifo_allocations a JOIN period_sales s ON s.id = a.sale_id
    GROUP BY a.sale_id
), sale_expense_totals AS (
    SELECT e.sale_id,
           SUM(CASE WHEN e.expense_type = 'commission' THEN e.amount_kopeks ELSE 0 END) AS commission_kopeks,
           SUM(CASE WHEN e.expense_type = 'logistics' THEN e.amount_kopeks ELSE 0 END) AS logistics_kopeks,
           SUM(CASE WHEN e.expense_type = 'ads' THEN e.amount_kopeks ELSE 0 END) AS ads_kopeks
    FROM sale_expenses e JOIN period_sales s ON s.id = e.sale_id
    GROUP BY e.sale_id
), sale_totals AS (
    SELECT s.*,
           s.quantity * s.unit_price_kopeks AS revenue_kopeks,
           COALESCE(c.cogs_kopeks, 0) AS cogs_kopeks,
           COALESCE(e.commission_kopeks, 0) AS commission_kopeks,
           COALESCE(e.logistics_kopeks, 0) AS logistics_kopeks,
           COALESCE(e.ads_kopeks, 0) AS ads_kopeks
    FROM period_sales s
    LEFT JOIN sale_costs c ON c.sale_id = s.id
    LEFT JOIN sale_expense_totals e ON e.sale_id = s.id
), sale_pnl AS (
    SELECT *, commission_kopeks + logistics_kopeks + ads_kopeks AS total_expenses,
           revenue_kopeks - cogs_kopeks - commission_kopeks - logistics_kopeks - ads_kopeks AS profit_kopeks
    FROM sale_totals
)
SELECT s.*, p.name AS product_name, p.sku, m.name AS marketplace_name, m.code AS marketplace_code
FROM sale_pnl s
JOIN products p ON p.id = s.product_id
JOIN marketplaces m ON m.id = s.marketplace_id
ORDER BY s.sale_date, s.id;
