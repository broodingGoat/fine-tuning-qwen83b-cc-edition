import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
applications = []
add_on_orders = []
rates = (
    ("resume_review", 25),
    ("cover_letter", 40),
    ("interview_practice", 60),
)
types = {
    "applicant_name": str,
    "email": str,
    "resume_sections": list,
    "actively_searching": bool,
    "status": str,
}


def problem(status, text):
    return JSONResponse({"error": text}, status_code=status)


@app.exception_handler(RequestValidationError)
async def handle_validation(request, exc):
    return problem(422, "invalid input")


async def payload(request):
    try:
        data = await request.json()
        return data if type(data) is dict else None
    except (ValueError, UnicodeError):
        return None


def checked(data, permitted, required=()):
    if data is None or not set(required).issubset(data) or set(data) - set(permitted):
        return False
    for field, value in data.items():
        expected = types[field]
        if type(value) is not expected:
            return False
        if field == "resume_sections" and any(type(s) is not str for s in value):
            return False
    return True


def find(number, caller):
    return next(
        (entry for entry in applications
         if entry["record"]["id"] == number and entry["caller"] == caller),
        None,
    )


@app.post("/applications")
async def register(request: Request, x_user_id: str = Header()):
    data = await payload(request)
    if not checked(
        data,
        ("applicant_name", "email", "resume_sections", "actively_searching"),
        ("applicant_name", "email"),
    ):
        return problem(422, "invalid input")
    number = len(applications) + 1
    saved = {
        "id": number,
        "applicant_name": data["applicant_name"],
        "email": data["email"],
        "resume_sections": data.get("resume_sections", []),
        "actively_searching": data.get("actively_searching", True),
        "status": "draft",
    }
    applications.append({"caller": x_user_id, "record": saved})
    logger.info("created application %d", number)
    return {"id": number}


@app.get("/applications")
async def browse(x_user_id: str = Header()):
    items = []
    for entry in applications:
        if entry["caller"] == x_user_id:
            saved = entry["record"]
            items.append({
                "id": saved["id"],
                "applicant_name": saved["applicant_name"],
                "status": saved["status"],
            })
    return {"applications": items}


@app.get("/applications/{application_id}")
async def show(application_id: int, x_user_id: str = Header()):
    entry = find(application_id, x_user_id)
    if entry is None:
        return problem(404, "application not found")
    return entry["record"].copy()


@app.patch("/applications/{application_id}")
async def edit(application_id: int, request: Request,
               x_user_id: str = Header()):
    entry = find(application_id, x_user_id)
    if entry is None:
        return problem(404, "application not found")
    data = await payload(request)
    if not checked(data, types):
        return problem(422, "invalid input")
    if data.get("status", "draft") not in ("draft", "submitted"):
        return problem(400, "status must be one of: draft, submitted")
    saved = entry["record"]
    if saved["status"] == "submitted":
        return problem(409, "application is submitted")
    saved.update(data)
    logger.info("edited application %d", application_id)
    return saved.copy()


@app.post("/applications/{application_id}/addons")
async def order(application_id: int, request: Request,
                x_user_id: str = Header()):
    entry = find(application_id, x_user_id)
    if entry is None:
        return problem(404, "application not found")
    data = await payload(request)
    if data is None or set(data) != {"lines"} or type(data["lines"]) is not list:
        return problem(422, "invalid input")
    price_by_code = dict(rates)
    total = 0
    for item in data["lines"]:
        if type(item) is not dict or set(item) != {"code", "quantity"}:
            return problem(422, "invalid input")
        code = item["code"]
        quantity = item["quantity"]
        if type(code) is not str or type(quantity) is not int or quantity < 1:
            return problem(422, "invalid input")
        if code not in price_by_code:
            return problem(
                400,
                "code must be one of: resume_review, cover_letter, interview_practice",
            )
        total += price_by_code[code] * quantity
    if entry["record"]["status"] == "submitted":
        return problem(409, "application is submitted")
    number = len(add_on_orders) + 1
    add_on_orders.append({
        "id": number,
        "application_id": application_id,
        "lines": data["lines"],
        "total": total,
    })
    logger.info("created add-on order %d", number)
    return {"id": number, "total": total}
