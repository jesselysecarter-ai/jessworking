import json
import os
import sqlite3

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.db import get_connection, init_db
from app import companies as companies_module
from app import alumni as alumni_module
from app import screenshots as screenshots_module
from app import extraction
from app import duplicates as duplicates_module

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


@app.get("/upload")
def upload_form_route(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    companies = companies_module.list_companies(conn)
    return templates.TemplateResponse("upload.html", {"request": request, "companies": companies})


@app.post("/screenshots/upload")
async def upload_screenshot_route(
    target_type: str = Form(...),
    company_id: int = Form(...),
    file: UploadFile = File(...),
    conn: sqlite3.Connection = Depends(get_db),
):
    file_bytes = await file.read()
    safe_filename = os.path.basename(file.filename)
    file_path = screenshots_module.save_screenshot_file(file_bytes, safe_filename)

    if target_type == "company":
        screenshot_id = screenshots_module.create_screenshot_record(conn, file_path, company_id=company_id)
    else:
        screenshot_id = screenshots_module.create_screenshot_record(conn, file_path, alum_id=None, company_id=company_id)

    media_type = file.content_type or "image/png"
    try:
        if target_type == "company":
            extracted = extraction.extract_company_fields(file_bytes, media_type)
        else:
            extracted = extraction.extract_alum_fields(file_bytes, media_type)
        screenshots_module.update_screenshot_extraction(
            conn, screenshot_id, json.dumps(extracted), status="parsed"
        )
    except extraction.ExtractionError as e:
        screenshots_module.update_screenshot_extraction(
            conn, screenshot_id, None, status="error", error_message=str(e)
        )

    return RedirectResponse(
        url=f"/screenshots/{screenshot_id}/review?target_type={target_type}", status_code=303
    )


@app.get("/screenshots/{screenshot_id}/review")
def review_screenshot_route(
    screenshot_id: int,
    request: Request,
    target_type: str = "alum",
    conn: sqlite3.Connection = Depends(get_db),
):
    screenshot = screenshots_module.get_screenshot(conn, screenshot_id)
    extracted = json.loads(screenshot["raw_extracted_json"]) if screenshot["raw_extracted_json"] else {}
    return templates.TemplateResponse(
        "review.html",
        {
            "request": request,
            "screenshot": screenshot,
            "extracted": extracted,
            "target_type": target_type,
        },
    )


@app.post("/screenshots/{screenshot_id}/confirm")
def confirm_screenshot_route(
    screenshot_id: int,
    target_type: str = Form(...),
    full_name: str = Form(None),
    linkedin_url: str = Form(None),
    current_title: str = Form(None),
    connection_context: str = Form(None),
    name: str = Form(None),
    industry: str = Form(None),
    notes: str = Form(None),
    conn: sqlite3.Connection = Depends(get_db),
):
    screenshot = screenshots_module.get_screenshot(conn, screenshot_id)
    company_id = screenshot["company_id"]

    if target_type == "company":
        companies_module.update_company_details(
            conn, company_id, industry=industry or None, notes=notes or None
        )
        screenshots_module.update_screenshot_extraction(
            conn, screenshot_id, screenshot["raw_extracted_json"], status="reviewed"
        )
        return RedirectResponse(url=f"/companies/{company_id}", status_code=303)

    duplicate = duplicates_module.find_duplicate_alum(
        conn, full_name, company_id, linkedin_url=linkedin_url or None
    )
    if duplicate:
        alum_id = duplicate["id"]
    else:
        alum_id = alumni_module.create_alum(
            conn,
            company_id,
            full_name,
            linkedin_url=linkedin_url or None,
            current_title=current_title or None,
            connection_context=connection_context or None,
        )
        extracted = (
            json.loads(screenshot["raw_extracted_json"]) if screenshot["raw_extracted_json"] else {}
        )
        for edu in extracted.get("education") or []:
            alumni_module.add_education(
                conn,
                alum_id,
                edu.get("school"),
                degree=edu.get("degree"),
                grad_year=edu.get("grad_year"),
            )
        for exp in extracted.get("experience") or []:
            alumni_module.add_experience(
                conn,
                alum_id,
                exp.get("company_name"),
                title=exp.get("title"),
                start_date=exp.get("start_date"),
                end_date=exp.get("end_date"),
            )

    screenshots_module.update_screenshot_extraction(
        conn, screenshot_id, screenshot["raw_extracted_json"], status="reviewed"
    )
    return RedirectResponse(url=f"/alumni/{alum_id}", status_code=303)


@app.get("/alumni/{alum_id}")
def alum_detail_route(alum_id: int, request: Request, conn: sqlite3.Connection = Depends(get_db)):
    alum = alumni_module.get_alum(conn, alum_id)
    return templates.TemplateResponse("alum_detail.html", {"request": request, "alum": alum})
