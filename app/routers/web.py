from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import DashboardReport, ReportDate
from app.services.analytics import build_dashboard_report, get_reporting_sql_queries


router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")


@router.get("/", response_class=HTMLResponse)
def dashboard(
    request: Request, session: Annotated[Session, Depends(get_db)],
    date_from: ReportDate = None, date_to: ReportDate = None,
):
    try:
        report = build_dashboard_report(session, date_from, date_to)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    report_json = DashboardReport.model_validate(report).model_dump(mode="json")
    return templates.TemplateResponse(
        request,
        "index.html",
        {"report": report, "report_json": report_json, "sql_queries": get_reporting_sql_queries()},
    )
