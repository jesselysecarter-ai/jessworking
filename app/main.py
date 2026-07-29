import sqlite3

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.db import get_connection, init_db
from app import companies as companies_module
from app import alumni as alumni_module

app = FastAPI(title="Alumni Networking App")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

_startup_conn = get_connection()
init_db(_startup_conn)
_startup_conn.close()


def get_db():
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/companies")
def list_companies_route(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    companies = companies_module.list_companies(conn)
    return templates.TemplateResponse("companies.html", {"request": request, "companies": companies})


@app.post("/companies")
def create_company_route(
    name: str = Form(...),
    status: str = Form(...),
    industry: str = Form(None),
    conn: sqlite3.Connection = Depends(get_db),
):
    companies_module.create_company(conn, name, status, industry=industry or None)
    return RedirectResponse(url="/companies", status_code=303)


@app.get("/companies/{company_id}")
def company_detail_route(company_id: int, request: Request, conn: sqlite3.Connection = Depends(get_db)):
    company = companies_module.get_company(conn, company_id)
    alumni = alumni_module.list_alumni(conn, company_id=company_id)
    return templates.TemplateResponse(
        "company_detail.html", {"request": request, "company": company, "alumni": alumni}
    )
