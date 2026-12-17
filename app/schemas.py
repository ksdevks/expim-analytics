from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

from app.money import MAX_QUANTITY, parse_rubles_to_kopeks


def validate_rubles(value):
    parse_rubles_to_kopeks(value)
    return value


Rubles = Annotated[str | int | Decimal, BeforeValidator(validate_rubles)]
ReportDate = Annotated[date | None, BeforeValidator(lambda value: None if value == "" else value)]
NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Quantity = Annotated[int, Field(strict=True, gt=0, le=MAX_QUANTITY)]


class ProductCreate(BaseModel):
    sku: NonEmptyString
    name: NonEmptyString


class ReceiptCreate(BaseModel):
    product_id: Annotated[int, Field(strict=True, gt=0)]
    receipt_date: date
    quantity: Quantity
    unit_cost: Rubles
    supplier_note: str | None = None


class SaleCreate(BaseModel):
    product_id: Annotated[int, Field(strict=True, gt=0)]
    marketplace_id: Annotated[int, Field(strict=True, gt=0)]
    sale_date: date
    quantity: Quantity
    unit_price: Rubles
    external_order_id: str | None = None
    comment: str | None = None
    commission: Rubles = "0"
    logistics: Rubles = "0"
    ads: Rubles = "0"


class ProductResponse(ProductCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime


class ProductCatalogItem(ProductResponse):
    remaining_qty: int
    remaining_value_kopeks: int
    remaining_value_fmt: str
    external_skus: dict[str, str]


class MarketplaceResponse(BaseModel):
    id: int
    code: str
    name: str


class Filters(BaseModel):
    date_from: date | None
    date_to: date | None
    as_of_date: date | None
    min_date: date | None
    max_date: date | None


class ExpenseTotals(BaseModel):
    revenue_kopeks: int
    expenses_kopeks: int
    commission_kopeks: int
    logistics_kopeks: int
    ads_kopeks: int
    revenue_fmt: str
    expenses_fmt: str
    commission_fmt: str
    logistics_fmt: str
    ads_fmt: str


class ProfitAndLoss(ExpenseTotals):
    cogs_kopeks: int
    profit_kopeks: int
    cogs_fmt: str
    profit_fmt: str
    margin_percent: str | None
    margin_fmt: str


class Summary(ProfitAndLoss):
    inventory_value_kopeks: int
    inventory_value_fmt: str
    inventory_units: int
    sales_count: int
    receipts_count: int


class ProductPnL(ProfitAndLoss):
    product_id: int
    sku: str
    name: str
    units_sold: int
    remaining_qty: int
    remaining_value_kopeks: int
    remaining_value_fmt: str
    external_skus: dict[str, str]


class MarketplacePnL(ProfitAndLoss):
    marketplace_id: int
    code: str
    name: str
    sales_count: int
    units_sold: int


class ChannelProductExpenses(ExpenseTotals):
    marketplace_id: int
    marketplace_code: str
    marketplace_name: str
    product_id: int
    product_name: str
    sku: str


class ExpenseShare(BaseModel):
    amount_kopeks: int
    amount_fmt: str
    share_percent: str | None
    share_fmt: str


class ExpenseStructure(BaseModel):
    total_expenses_kopeks: int
    total_expenses_fmt: str
    commission: ExpenseShare
    logistics: ExpenseShare
    ads: ExpenseShare
    by_channel_product: list[ChannelProductExpenses]


class AllocationResponse(BaseModel):
    receipt_id: int
    receipt_date: date
    quantity: int
    unit_cost_kopeks: int
    total_cost_kopeks: int
    unit_cost_fmt: str
    total_cost_fmt: str


class SaleResponse(ProfitAndLoss):
    id: int
    product_id: int
    product_name: str
    sku: str
    marketplace_id: int
    marketplace_code: str
    marketplace_name: str
    sale_date: date
    quantity: int
    unit_price_kopeks: int
    unit_price_fmt: str
    external_order_id: str | None
    comment: str | None
    created_at: datetime
    allocations: list[AllocationResponse]


class ReceiptResponse(BaseModel):
    id: int
    product_id: int
    product_name: str
    sku: str
    receipt_date: date
    quantity: int
    unit_cost_kopeks: int
    unit_cost_fmt: str
    supplier_note: str | None
    created_at: datetime
    status: Literal["depleted", "partial", "in_stock"]
    consumed_qty_as_of: int
    remaining_qty_as_of: int
    remaining_value_kopeks_as_of: int
    remaining_value_fmt_as_of: str
    in_period: bool


class DashboardReport(BaseModel):
    filters: Filters
    summary: Summary
    by_product: list[ProductPnL]
    by_marketplace: list[MarketplacePnL]
    expense_structure: ExpenseStructure
    sales: list[SaleResponse]
    receipts: list[ReceiptResponse]
    products: list[ProductCatalogItem]
    marketplaces: list[MarketplaceResponse]


class ReceiptCreated(BaseModel):
    receipt: ReceiptResponse
    summary: Summary


class SaleCreated(BaseModel):
    sale: SaleResponse
    allocations: list[AllocationResponse]
    summary: Summary
