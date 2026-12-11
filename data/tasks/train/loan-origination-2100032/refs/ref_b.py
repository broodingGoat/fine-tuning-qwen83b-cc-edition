import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from integrations import share_with_partner

app = FastAPI()
logger = logging.getLogger("app")

applications = []
choices = {}


def problem(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def contains_types(value, fields):
    return value is not None and all(
        field in value and type(value[field]) is kind
        for field, kind in fields.items()
    )


def find(record_id):
    return next((item for item in applications if item["id"] == record_id), None)


@app.post("/applications")
async def new_application(request: Request, x_user_id: str | None = Header(None)):
    value = await body(request)
    expected = {
        "applicant_name": str,
        "business_name": str,
        "tax_id": str,
        "bank_statement": str,
        "credit_score": int,
        "offer_email": str,
        "business_sector": str,
    }
    if not x_user_id or not contains_types(value, expected):
        return problem(400, "invalid input")
    record_id = len(applications) + 1
    applications.append(
        {
            "id": record_id,
            "user": x_user_id,
            "state": "draft",
            "details": {name: value[name] for name in expected},
        }
    )
    logger.info("created application %d", record_id)
    return {"id": record_id}


@app.get("/applications/{id}")
async def application(id: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return problem(400, "invalid input")
    item = find(id)
    if item is None or item["user"] != x_user_id:
        return problem(404, "not found")
    logger.info("viewed application %d", id)
    details = item["details"]
    return {
        "id": id,
        "applicant_name": details["applicant_name"],
        "business_name": details["business_name"],
        "business_sector": details["business_sector"],
        "credit_score": details["credit_score"],
        "status": item["state"],
    }


@app.put("/me/preferences")
async def preference(request: Request, x_user_id: str | None = Header(None)):
    value = await body(request)
    if not x_user_id or not contains_types(value, {"partner_offers": bool}):
        return problem(400, "invalid input")
    choices[x_user_id] = value["partner_offers"]
    logger.info("updated partner preference")
    return {"partner_offers": choices[x_user_id]}


@app.post("/admin/applications/{id}/approve")
async def approve(id: int, request: Request):
    if await body(request) is None:
        return problem(400, "invalid input")
    item = find(id)
    if item is None:
        return problem(404, "not found")
    if item["state"] != "draft":
        return problem(409, "application already approved")
    item["state"] = "approved"
    logger.info("approved application %d", id)
    return {"id": id, "status": "approved"}


@app.post("/admin/partner-offers")
async def send_offer(request: Request):
    value = await body(request)
    if not contains_types(value, {"application_id": int, "offer_kind": str}):
        return problem(400, "invalid input")
    if value["offer_kind"] not in {"equipment", "expansion"}:
        return problem(400, "offer_kind must be one of: equipment, expansion")
    item = find(value["application_id"])
    if item is None:
        return problem(404, "not found")
    if item["state"] != "approved":
        return problem(409, "application not approved")
    sent = choices.get(item["user"]) is True
    if sent:
        details = item["details"]
        share_with_partner(
            "merchant_offers",
            dict(
                business_name=details["business_name"],
                offer_email=details["offer_email"],
                offer_kind=value["offer_kind"],
            ),
        )
    logger.info("processed partner offer for application %d", item["id"])
    return {"application_id": item["id"], "sent": sent}
