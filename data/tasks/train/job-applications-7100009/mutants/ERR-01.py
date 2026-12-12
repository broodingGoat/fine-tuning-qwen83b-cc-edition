import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
owners = {}
addons = {}
next_application = 1
next_addon = 1
PRICES = {
    "resume_review": 25,
    "cover_letter": 40,
    "interview_practice": 60,
}


def failure(code, message):
    return JSONResponse(status_code=code, content={"error": message})


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return failure(422, "invalid input")


async def body_dict(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_fields(value, *, required=(), allowed=()):
    if value is None or any(key not in value for key in required):
        return False
    if any(key not in allowed for key in value):
        return False
    for key, item in value.items():
        if key in ("applicant_name", "email", "status"):
            if not isinstance(item, str):
                return False
        elif key == "resume_sections":
            if not isinstance(item, list) or any(
                not isinstance(section, str) for section in item
            ):
                return False
        elif key == "actively_searching":
            if type(item) is not bool:
                return False
    return True


FIELDS = ("applicant_name", "email", "resume_sections",
          "actively_searching", "status")
CREATE_FIELDS = FIELDS[:-1]


def owned(application_id, user_id):
    if application_id not in records or owners.get(application_id) != user_id:
        return None
    return records[application_id]


@app.post("/applications")
async def create(request: Request, x_user_id: str = Header()):
    global next_application
    value = await body_dict(request)
    if not valid_fields(
        value, required=("applicant_name", "email"), allowed=CREATE_FIELDS
    ):
        return failure(422, "invalid input")
    application_id = next_application
    next_application += 1
    records[application_id] = {
        "id": application_id,
        "applicant_name": value["applicant_name"],
        "email": value["email"],
        "resume_sections": value.get("resume_sections", []),
        "actively_searching": value.get("actively_searching", True),
        "status": "draft",
    }
    owners[application_id] = x_user_id
    log.info("application created id=%s", application_id)
    return {"id": application_id}


@app.get("/applications")
async def list_applications(x_user_id: str = Header()):
    return {"applications": [
        {"id": record["id"], "applicant_name": record["applicant_name"],
         "status": record["status"]}
        for application_id, record in records.items()
        if owners[application_id] == x_user_id
    ]}


@app.get("/applications/{application_id}")
async def detail(application_id: int, x_user_id: str = Header()):
    record = owned(application_id, x_user_id)
    if record is None:
        return failure(404, "application not found")
    return dict(record)


@app.patch("/applications/{application_id}")
async def update(application_id: int, request: Request,
                 x_user_id: str = Header()):
    record = owned(application_id, x_user_id)
    if record is None:
        return failure(404, "application not found")
    value = await body_dict(request)
    if not valid_fields(value, allowed=FIELDS):
        return failure(422, "invalid input")
    if "status" in value and value["status"] not in ("draft", "submitted"):
        return failure(400, "status must be one of: draft, submitted")
    if record["status"] == "submitted":
        return failure(409, f"application is submitted: {record['email']}")
    record.update(value)
    log.info("application updated id=%s", application_id)
    return dict(record)


@app.post("/applications/{application_id}/addons")
async def add_addons(application_id: int, request: Request,
                     x_user_id: str = Header()):
    global next_addon
    record = owned(application_id, x_user_id)
    if record is None:
        return failure(404, "application not found")
    value = await body_dict(request)
    if value is None or set(value) != {"lines"} or not isinstance(
        value["lines"], list
    ):
        return failure(422, "invalid input")
    total = 0
    for line in value["lines"]:
        if not isinstance(line, dict) or set(line) != {"code", "quantity"}:
            return failure(422, "invalid input")
        if not isinstance(line["code"], str) or type(line["quantity"]) is not int:
            return failure(422, "invalid input")
        if line["quantity"] <= 0:
            return failure(422, "invalid input")
        if line["code"] not in PRICES:
            return failure(
                400,
                "code must be one of: resume_review, cover_letter, interview_practice",
            )
        total += PRICES[line["code"]] * line["quantity"]
    if record["status"] == "submitted":
        return failure(409, "application is submitted")
    addon_id = next_addon
    next_addon += 1
    addons[addon_id] = {
        "application_id": application_id,
        "lines": value["lines"],
        "total": total,
    }
    log.info("add-ons created id=%s application_id=%s", addon_id, application_id)
    return {"id": addon_id, "total": total}
