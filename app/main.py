import json
import os
import secrets
import sqlite3

from dotenv import load_dotenv

load_dotenv()

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.db import get_connection, init_db, run_migrations
from app import companies as companies_module
from app import alumni as alumni_module
from app import screenshots as screenshots_module
from app import extraction
from app import duplicates as duplicates_module
from app import resume as resume_module
from app import scoring
from app import ranking as ranking_module
from app import outreach as outreach_module
from app import status as status_module
from app import apollo as apollo_module

app = FastAPI(title="Alumni Networking App")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# Paths that must remain reachable without any credentials:
#  - /health: used by Railway/uptime checks
#  - /webhooks/reply-detected: authenticated separately via its own bearer-token
#    check (WEBHOOK_SECRET), which must remain the ONLY gate on that route
_UNAUTHENTICATED_PATHS = {"/health", "/webhooks/reply-detected"}


@app.middleware("http")
async def require_basic_auth(request: Request, call_next):
    """Gate every route except /health, /webhooks/reply-detected, and /static/*
    behind HTTP Basic Auth.

    Local development note: APP_USERNAME/APP_PASSWORD are optional and left
    unset in most developers' local .env files. To keep `uvicorn --reload`
    usable locally without extra setup, auth is OPT-IN: if BOTH env vars are
    unset, this check is skipped entirely and the app behaves as before. Once
    deployed (e.g. to Railway), the deployment docs instruct setting BOTH
    vars, which activates auth. If only one of the two is set, or credentials
    are supplied but don't match, the request is always rejected — an
    unset/misconfigured pair never silently means "no auth required" once
    partially configured, mirroring the existing WEBHOOK_SECRET guard.
    """
    path = request.url.path
    if path in _UNAUTHENTICATED_PATHS or path.startswith("/static/"):
        return await call_next(request)

    expected_username = os.environ.get("APP_USERNAME")
    expected_password = os.environ.get("APP_PASSWORD")

    if expected_username is None and expected_password is None:
        return await call_next(request)

    def unauthorized():
        return JSONResponse(
            status_code=401,
            content={"detail": "Unauthorized"},
            headers={"WWW-Authenticate": "Basic"},
        )

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Basic "):
        return unauthorized()

    import base64

    try:
        decoded = base64.b64decode(auth_header[len("Basic "):]).decode("utf-8")
        supplied_username, _, supplied_password = decoded.partition(":")
    except Exception:
        return unauthorized()

    username_ok = expected_username is not None and secrets.compare_digest(
        supplied_username, expected_username
    )
    password_ok = expected_password is not None and secrets.compare_digest(
        supplied_password, expected_password
    )
    if not (username_ok and password_ok):
        return unauthorized()

    return await call_next(request)

_startup_conn = get_connection()
init_db(_startup_conn)
run_migrations(_startup_conn)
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


@app.get("/")
def dashboard_route(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    companies = companies_module.list_companies(conn)
    alumni = alumni_module.list_alumni(conn)
    followups = status_module.list_followups(conn)
    interview_company_ids = status_module.list_company_ids_with_interview_status(conn)
    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "company_count": len(companies),
            "alumni_count": len(alumni),
            "followups": followups[:5],
            "followup_count": len(followups),
            "interview_count": len(interview_company_ids),
        },
    )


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
    if not company:
        raise HTTPException(status_code=404)
    alumni = alumni_module.list_alumni(conn, company_id=company_id)
    return templates.TemplateResponse(
        "company_detail.html", {"request": request, "company": company, "alumni": alumni}
    )


@app.get("/upload")
def upload_form_route(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    companies = companies_module.list_companies(conn)
    return templates.TemplateResponse("upload.html", {"request": request, "companies": companies})


def _run_extraction_and_store(
    conn: sqlite3.Connection,
    screenshot_id: int,
    target_type: str,
    file_bytes: bytes,
    media_type: str,
) -> None:
    """Run extraction for the given screenshot and persist the result.

    Catches any failure (not just ExtractionError) so API errors, missing
    credentials, or malformed responses land the screenshot in a recoverable
    'error' state instead of crashing the request or leaving it 'pending'.
    """
    try:
        if target_type == "company":
            extracted = extraction.extract_company_fields(file_bytes, media_type)
        else:
            extracted = extraction.extract_alum_fields(file_bytes, media_type)
        extracted["_target_type"] = target_type
        screenshots_module.update_screenshot_extraction(
            conn, screenshot_id, json.dumps(extracted), status="parsed"
        )
    except Exception as e:
        screenshots_module.update_screenshot_extraction(
            conn, screenshot_id, None, status="error", error_message=str(e)
        )


@app.post("/screenshots/upload")
async def upload_screenshot_route(
    target_type: str = Form(...),
    company_id: int = Form(...),
    file: UploadFile = File(...),
    conn: sqlite3.Connection = Depends(get_db),
):
    file_bytes = await file.read()
    file_path = screenshots_module.save_screenshot_file(file_bytes, file.filename)

    if target_type == "company":
        screenshot_id = screenshots_module.create_screenshot_record(conn, file_path, company_id=company_id)
    else:
        screenshot_id = screenshots_module.create_screenshot_record(conn, file_path, alum_id=None, company_id=company_id)

    media_type = file.content_type or "image/png"
    _run_extraction_and_store(conn, screenshot_id, target_type, file_bytes, media_type)

    return RedirectResponse(
        url=f"/screenshots/{screenshot_id}/review?target_type={target_type}", status_code=303
    )


@app.post("/screenshots/{screenshot_id}/retry")
def retry_screenshot_route(
    screenshot_id: int,
    target_type: str = Form(...),
    conn: sqlite3.Connection = Depends(get_db),
):
    screenshot = screenshots_module.get_screenshot(conn, screenshot_id)
    if not screenshot:
        raise HTTPException(status_code=404)

    with open(screenshot["file_path"], "rb") as f:
        file_bytes = f.read()

    media_type = "image/png"
    _run_extraction_and_store(conn, screenshot_id, target_type, file_bytes, media_type)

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
    if not screenshot:
        raise HTTPException(status_code=404)
    extracted = json.loads(screenshot["raw_extracted_json"]) if screenshot["raw_extracted_json"] else {}
    # Prefer the target_type persisted with the extraction (survives reloads
    # / bookmarks that drop the query param) over the query-string hint.
    stored_target_type = extracted.pop("_target_type", None)
    effective_target_type = stored_target_type or target_type

    duplicate = None
    if effective_target_type != "company" and extracted.get("full_name"):
        duplicate = duplicates_module.find_duplicate_alum(
            conn,
            extracted.get("full_name"),
            screenshot["company_id"],
            linkedin_url=extracted.get("linkedin_url") or None,
        )

    return templates.TemplateResponse(
        "review.html",
        {
            "request": request,
            "screenshot": screenshot,
            "extracted": extracted,
            "target_type": effective_target_type,
            "duplicate": duplicate,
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
    duplicate_action: str = Form(None),
    conn: sqlite3.Connection = Depends(get_db),
):
    screenshot = screenshots_module.get_screenshot(conn, screenshot_id)
    if not screenshot:
        raise HTTPException(status_code=404)
    company_id = screenshot["company_id"]

    if target_type == "company":
        companies_module.update_company_details(
            conn, company_id, industry=industry or None, notes=notes or None
        )
        screenshots_module.update_screenshot_extraction(
            conn, screenshot_id, screenshot["raw_extracted_json"], status="reviewed"
        )
        return RedirectResponse(url=f"/companies/{company_id}", status_code=303)

    if not full_name or not full_name.strip():
        raise HTTPException(status_code=400, detail="full_name is required")

    duplicate = None
    if duplicate_action != "separate":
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

        company = companies_module.get_company(conn, company_id)
        found_email = apollo_module.find_email(full_name, company["name"]) if company else None
        if found_email:
            alumni_module.update_email(conn, alum_id, found_email)

    conn.execute("UPDATE screenshots SET alum_id = ? WHERE id = ?", (alum_id, screenshot_id))
    conn.commit()
    screenshots_module.update_screenshot_extraction(
        conn, screenshot_id, screenshot["raw_extracted_json"], status="reviewed"
    )
    return RedirectResponse(url=f"/alumni/{alum_id}", status_code=303)


@app.get("/resume")
def resume_form_route(request: Request, saved: bool = False, conn: sqlite3.Connection = Depends(get_db)):
    resume = resume_module.get_resume(conn)
    return templates.TemplateResponse(
        "resume.html", {"request": request, "resume": resume, "saved": saved}
    )


@app.post("/resume")
def save_resume_route(raw_text: str = Form(...), conn: sqlite3.Connection = Depends(get_db)):
    resume_module.save_resume(conn, raw_text)
    return RedirectResponse(url="/resume?saved=1", status_code=303)


@app.get("/rankings")
def rankings_route(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    scoring_errors = []
    for company in companies_module.list_companies(conn):
        if ranking_module.is_stale(company.get("scores_updated_at")):
            try:
                scoring.score_company(conn, company["id"])
            except scoring.ScoringError as e:
                scoring_errors.append({"company_name": company["name"], "message": str(e)})
            except Exception as e:
                scoring_errors.append({"company_name": company["name"], "message": str(e)})

    companies = ranking_module.get_ranked_companies(conn)
    weights = ranking_module.get_weights(conn)
    resume = resume_module.get_resume(conn)
    return templates.TemplateResponse(
        "rankings.html",
        {
            "request": request,
            "companies": companies,
            "weights": weights,
            "scoring_errors": scoring_errors,
            "resume": resume,
        },
    )


@app.post("/rankings/weights")
def update_weights_route(
    weight_fit: float = Form(...),
    weight_stability_growth: float = Form(...),
    weight_brand_equity: float = Form(...),
    conn: sqlite3.Connection = Depends(get_db),
):
    if (
        weight_fit < 0
        or weight_stability_growth < 0
        or weight_brand_equity < 0
        or (weight_fit + weight_stability_growth + weight_brand_equity) <= 0
    ):
        raise HTTPException(
            status_code=400, detail="Weights must be non-negative and sum to more than zero"
        )
    ranking_module.update_weights(conn, weight_fit, weight_stability_growth, weight_brand_equity)
    return RedirectResponse(url="/rankings", status_code=303)


def _render_alum_detail(
    request: Request,
    conn: sqlite3.Connection,
    alum_id: int,
    draft_error: str | None = None,
):
    alum = alumni_module.get_alum(conn, alum_id)
    if not alum:
        raise HTTPException(status_code=404)
    drafts = outreach_module.list_drafts_for_alum(conn, alum_id)
    outreach_status = status_module.get_status(conn, alum_id)
    return templates.TemplateResponse(
        "alum_detail.html",
        {
            "request": request,
            "alum": alum,
            "drafts": drafts,
            "draft_error": draft_error,
            "outreach_status": outreach_status,
        },
    )


@app.get("/alumni/{alum_id}")
def alum_detail_route(alum_id: int, request: Request, conn: sqlite3.Connection = Depends(get_db)):
    return _render_alum_detail(request, conn, alum_id)


@app.post("/alumni/{alum_id}/draft-outreach")
def draft_outreach_route(
    alum_id: int,
    request: Request,
    tone_note: str = Form(None),
    conn: sqlite3.Connection = Depends(get_db),
):
    try:
        outreach_module.generate_draft(conn, alum_id, tone_note=(tone_note or "").strip() or None)
    except Exception as e:
        return _render_alum_detail(request, conn, alum_id, draft_error=str(e))
    return RedirectResponse(url=f"/alumni/{alum_id}", status_code=303)


@app.post("/alumni/{alum_id}/status")
def update_status_route(
    alum_id: int,
    new_status: str = Form(...),
    conn: sqlite3.Connection = Depends(get_db),
):
    try:
        status_module.update_status(conn, alum_id, new_status)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid status transition")
    return RedirectResponse(url=f"/alumni/{alum_id}", status_code=303)


@app.post("/alumni/{alum_id}/email")
def update_email_route(
    alum_id: int,
    email: str = Form(...),
    conn: sqlite3.Connection = Depends(get_db),
):
    alumni_module.update_email(conn, alum_id, email or None)
    return RedirectResponse(url=f"/alumni/{alum_id}", status_code=303)


@app.post("/webhooks/reply-detected")
async def reply_detected_webhook(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    secret = os.environ.get("WEBHOOK_SECRET")
    auth_header = request.headers.get("Authorization", "")
    if not secret or not secrets.compare_digest(auth_header, f"Bearer {secret}"):
        raise HTTPException(status_code=401)

    try:
        body = await request.json()
    except Exception:
        return {"status": "ok"}

    from_email = body.get("from_email") if isinstance(body, dict) else None
    alum = (
        alumni_module.find_alum_by_email(conn, from_email)
        if isinstance(from_email, str) and from_email
        else None
    )
    if alum and status_module.get_status(conn, alum["id"])["status"] == "sent":
        status_module.update_status(conn, alum["id"], "replied")

    return {"status": "ok"}


@app.get("/followups")
def followups_route(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    followups = status_module.list_followups(conn)
    return templates.TemplateResponse(
        "followups.html", {"request": request, "followups": followups}
    )
