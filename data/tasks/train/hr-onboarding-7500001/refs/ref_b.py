import logging

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
forms = {}
requests = []
REQUIRED = ("legal_name", "taxpayer_id", "mailing_address")
OPTIONAL = ("bank_account", "orientation_days")
PATCHABLE = set(REQUIRED + OPTIONAL + ("onboarding_status",))


def fail(code, message):
    return JSONResponse({"detail": message}, status_code=code)


def check_form(payload, creating):
    if not isinstance(payload, dict):
        return "invalid JSON object"
    allowed = set(REQUIRED + OPTIONAL) if creating else PATCHABLE
    if set(payload) - allowed:
        return "unknown field"
    if creating and any(field not in payload for field in REQUIRED):
        return "missing required field"
    for field in REQUIRED:
        if field in payload and type(payload[field]) is not str:
            return "invalid field type"
    if "bank_account" in payload:
        bank = payload["bank_account"]
        if bank is not None and type(bank) is not str:
            return "invalid field type"
    if "orientation_days" in payload:
        days = payload["orientation_days"]
        if type(days) is not int or days < 0:
            return "invalid field type"
    if "onboarding_status" in payload:
        status = payload["onboarding_status"]
        if type(status) is not str:
            return "invalid field type"
        if status not in ("draft", "submitted"):
            return "onboarding_status must be one of: draft, submitted"
    return None


def find(form_id, actor):
    entry = forms.get(form_id)
    if entry is None or entry[0] != actor:
        return None
    return entry[1]


def check_items(payload):
    if type(payload) is not dict or set(payload) != {"items"}:
        return False
    items = payload["items"]
    if type(items) is not list or len(items) == 0:
        return False
    return all(
        type(item) is dict
        and set(item) == {"part_code", "quantity"}
        and type(item["part_code"]) is str
        and type(item["quantity"]) is int
        and item["quantity"] > 0
        for item in items
    )


@app.post("/onboardings")
def register(body: dict, x_user_id: str = Header(...)):
    issue = check_form(body, True)
    if issue:
        return fail(400, issue)
    form_id = len(forms) + 1
    saved = dict(body)
    saved.setdefault("bank_account", None)
    saved.setdefault("orientation_days", 0)
    saved["onboarding_status"] = "draft"
    saved["id"] = form_id
    forms[form_id] = (x_user_id, saved)
    log.info("registered onboarding id=%s", form_id)
    return {"id": form_id}


@app.get("/onboardings/{id}")
def read(id: int, x_user_id: str = Header(...)):
    saved = find(id, x_user_id)
    if saved is None:
        return fail(404, "onboarding not found")
    log.info("read onboarding id=%s", id)
    return dict(saved)


@app.patch("/onboardings/{id}")
def change(id: int, body: dict, x_user_id: str = Header(...)):
    saved = find(id, x_user_id)
    if saved is None:
        return fail(404, "onboarding not found")
    issue = check_form(body, False)
    if issue:
        return fail(400, issue)
    saved.update(body)
    log.info("changed onboarding id=%s", id)
    return dict(saved)


@app.post("/onboardings/{id}/parts-requests")
def request_parts(id: int, body: dict, x_user_id: str = Header(...)):
    saved = find(id, x_user_id)
    if saved is None:
        return fail(404, "onboarding not found")
    if saved["onboarding_status"] == "submitted":
        return fail(400, "onboarding is submitted")
    if not check_items(body):
        return fail(400, "invalid items")
    result = {
        "id": len(requests) + 1,
        "onboarding_id": id,
        "total_units": sum(line["quantity"] for line in body["items"]),
    }
    requests.append((x_user_id, list(body["items"]), result))
    log.info("requested parts id=%s", result["id"])
    return result
