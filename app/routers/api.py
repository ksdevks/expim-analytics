import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.fifo import InsufficientStockError
from app.schemas import (
    DashboardReport, ProductCatalogItem, ProductCreate, ProductResponse,
    ReceiptCreate, ReceiptCreated, ReportDate, SaleCreate, SaleCreated,
)
from app.services.analytics import build_dashboard_report, get_product_catalog, get_reporting_sql_queries
from app.services.operations import create_product, create_receipt, create_sale, reset_demo_data


router = APIRouter(prefix="/api")
DatabaseSession = Annotated[Session, Depends(get_db)]


@router.get("/analytics", response_model=DashboardReport)
def analytics(session: DatabaseSession, date_from: ReportDate = None, date_to: ReportDate = None):
    try:
        return build_dashboard_report(session, date_from, date_to)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc


@router.get("/products", response_model=list[ProductCatalogItem])
def products(session: DatabaseSession):
    return get_product_catalog(session)


@router.post("/products", status_code=201, response_model=ProductResponse)
def add_product(data: ProductCreate, session: DatabaseSession):
    try:
        return create_product(session, data)
    except IntegrityError as exc:
        raise HTTPException(409, detail="Товар с таким SKU или названием уже существует") from exc


@router.post("/receipts", status_code=201, response_model=ReceiptCreated)
def add_receipt(data: ReceiptCreate, session: DatabaseSession):
    try:
        with session.begin():
            receipt = create_receipt(session, data, commit=False)
            report = build_dashboard_report(session)
            detail = next(row for row in report["receipts"] if row["id"] == receipt.id)
            return ReceiptCreated(receipt=detail, summary=report["summary"])
    except IntegrityError as exc:
        raise HTTPException(400, detail="Не удалось сохранить поступление. Проверьте идентификатор товара") from exc


@router.post("/sales", status_code=201, response_model=SaleCreated)
def add_sale(data: SaleCreate, session: DatabaseSession):
    try:
        with session.begin():
            sale = create_sale(session, data, commit=False)
            report = build_dashboard_report(session)
            detail = next(row for row in report["sales"] if row["id"] == sale.id)
            return SaleCreated(sale=detail, allocations=detail["allocations"], summary=report["summary"])
    except InsufficientStockError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except IntegrityError as exc:
        raise HTTPException(400, detail="Не удалось сохранить продажу. Проверьте товар и маркетплейс") from exc


@router.post("/reset", response_model=DashboardReport)
def reset(session: DatabaseSession):
    if os.getenv("EXPIM_ALLOW_RESET", "1").strip().lower() in {"0", "false", "no", "off"}:
        raise HTTPException(403, detail="Сброс демо-данных отключён конфигурацией (EXPIM_ALLOW_RESET=0)")
    with session.begin():
        reset_demo_data(session, commit=False)
        return DashboardReport.model_validate(build_dashboard_report(session))


@router.get("/sql-queries", response_model=dict[str, str])
def sql_queries():
    return get_reporting_sql_queries()
