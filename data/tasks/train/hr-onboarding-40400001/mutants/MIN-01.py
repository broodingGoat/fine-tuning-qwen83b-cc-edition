import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
_store = {}
_next_id = 1

CREATE_KEYS = (
    "full_name",
    "ssn",
    "bank_account",
    "street_address",
    "city",
    "emergency_contact_phone",
)


def failure(code, message):
    return JSONResponse({"error": message}, status_code=code)


def caller(request):
    return request.headers.get("X-User-Id") or None


async def decode(request, required):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return None, failure(422, "Invalid JSON input")
    if not isinstance(body, dict):
        return None, failure(422, "Invalid JSON input")
    for name in (*required, "status"):
        if name not in body:
            if name in required:
                return None, failure(422, "Invalid form fields")
        elif type(body[name]) is not str:
            return None, failure(422, "Invalid form fields")
    if body.get("status", "draft") not in ("draft", "submitted"):
        return None, failure(400, "status must be one of: draft, submitted")
    return body, None


def find(ident, user):
    found = _store.get(ident)
    if found is None or found["user"] != user:
        return None
    return found


@app.post("/forms")
async def create(request: Request):
    global _next_id
    user = caller(request)
    if user is None:
        return failure(400, "X-User-Id is required")
    body, problem = await decode(request, CREATE_KEYS)
    if problem is not None:
        return problem
    ident = _next_id
    _next_id += 1
    _store[ident] = {
        "user": user,
        **{name: body[name] for name in CREATE_KEYS},
        "status": body.get("status", "draft"),
    }
    log.info("created form %s", ident)
    return JSONResponse({"form_id": ident}, status_code=201)


@app.get("/forms/{form_id}")
async def show(form_id: int, request: Request):
    user = caller(request)
    if user is None:
        return failure(400, "X-User-Id is required")
    entry = find(form_id, user)
    if entry is None:
        return failure(404, "Form not found")
    log.info("viewed form %s", form_id)
    return {
        "form_id": form_id,
        "full_name": entry["full_name"],
        "city": entry["city"],
        "status": entry["status"],
        "ssn": entry["ssn"],
        "bank_account": entry["bank_account"],
        "street_address": entry["street_address"],
        "emergency_contact_phone": entry["emergency_contact_phone"],
    }


@app.patch("/forms/{form_id}")
async def revise(form_id: int, request: Request):
    user = caller(request)
    if user is None:
        return failure(400, "X-User-Id is required")
    body, problem = await decode(request, ("city",))
    if problem is not None:
        return problem
    entry = find(form_id, user)
    if entry is None:
        return failure(404, "Form not found")
    if entry["status"] == "submitted":
        return failure(400, "Submitted forms cannot be changed")
    entry["city"] = body["city"]
    entry["status"] = body.get("status", entry["status"])
    log.info("revised form %s", form_id)
    return {"form_id": form_id, "city": entry["city"], "status": entry["status"]}
