import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
forms = {}
form_owners = {}
kit_batches = {}
form_numbers = itertools.count(1)
batch_numbers = itertools.count(1)

TEXT_FIELDS = {"full_name", "social_security_number", "direct_deposit_account"}
FORM_FIELDS = TEXT_FIELDS | {"mailing_address", "orientation_sessions"}


def reject(code, reason):
    return JSONResponse({"error": reason}, status_code=code)


async def object_from(request):
    try:
        result = await request.json()
        return result if type(result) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def validate_form(data, creating):
    if data is None or not set(data).issubset(FORM_FIELDS):
        return False
    if creating and not TEXT_FIELDS.issubset(data):
        return False
    for field in TEXT_FIELDS & set(data):
        if type(data[field]) is not str or not data[field].strip():
            return False
    if "mailing_address" in data:
        address = data["mailing_address"]
        if address is not None and type(address) is not str:
            return False
    if "orientation_sessions" in data:
        sessions = data["orientation_sessions"]
        if type(sessions) is not int or sessions < 0:
            return False
    return True


def validate_batch(data):
    if data is None:
        return "invalid batch"
    kind = data.get("kit_type")
    if type(kind) is not str:
        return "invalid batch"
    if kind not in ("desk", "field"):
        return "kit_type must be one of: desk, field"
    if set(data) != {"kit_type", "items"}:
        return "invalid batch"
    lines = data["items"]
    if type(lines) is not list or len(lines) == 0:
        return "invalid batch"
    for line in lines:
        if type(line) is not dict or set(line) != {"kit_code", "quantity"}:
            return "invalid batch item"
        code, count = line["kit_code"], line["quantity"]
        if type(code) is not str or not code.strip():
            return "invalid batch item"
        if type(count) is not int or count <= 0:
            return "invalid batch item"
    return None


def find_form(number, caller):
    if number in forms and form_owners.get(number) == caller:
        return forms[number]
    return None


@app.post("/onboarding", status_code=201)
async def new_form(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return reject(400, "missing user")
    values = await object_from(request)
    if not validate_form(values, creating=True):
        return reject(400, "invalid form")
    number = next(form_numbers)
    saved = dict(values)
    saved.setdefault("mailing_address", None)
    saved.setdefault("orientation_sessions", 0)
    saved["id"] = number
    forms[number] = saved
    form_owners[number] = x_user_id
    logger.info("created onboarding form %d", number)
    return {"id": number}


@app.get("/onboarding/{id}")
async def get_form(id: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return reject(400, "missing user")
    saved = find_form(id, x_user_id)
    if saved is None:
        return reject(404, "form not found")
    logger.info("read onboarding form %d", id)
    return saved.copy()


@app.put("/onboarding/{id}")
async def edit_form(id: int, request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return reject(400, "missing user")
    saved = find_form(id, x_user_id)
    if saved is None:
        return reject(404, "form not found")
    changes = await object_from(request)
    if not validate_form(changes, creating=False):
        return reject(400, "invalid form")
    saved.update(changes)
    logger.info("edited onboarding form %d", id)
    return saved.copy()


@app.post("/onboarding/{id}/sample-kits", status_code=201)
async def new_kits(id: int, request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return reject(400, "missing user")
    saved = find_form(id, x_user_id)
    if saved is None:
        return reject(404, "form not found")
    data = await object_from(request)
    problem = validate_batch(data)
    if problem is not None:
        return reject(400, problem)
    if saved["orientation_sessions"]:
        return reject(409, "orientation already started")
    number = next(batch_numbers)
    total = sum(line["quantity"] for line in data["items"])
    kit_batches[number] = {
        "form_id": id,
        "kit_type": data["kit_type"],
        "items": [line.copy() for line in data["items"]],
        "total": total,
    }
    logger.info("created kit batch %d for form %d", number, id)
    return {"batch_id": number, "kit_type": data["kit_type"], "total": total}


@app.delete("/onboarding/{id}")
async def remove_form(id: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return reject(400, "missing user")
    if find_form(id, x_user_id) is None:
        return reject(404, "form not found")
    forms.pop(id)
    form_owners.pop(id)
    for number in tuple(kit_batches):
        if kit_batches[number]["form_id"] == id:
            kit_batches.pop(number)
    logger.info("deleted onboarding form %d", id)
    return {"deleted": True}
