import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
app.state.forms = {}
app.state.parts_requests = {}
app.state.sent_to = {}
app.state.next_form_id = 1
app.state.next_request_id = 1


class Problem(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(Problem)
async def problem_handler(request, problem):
    return JSONResponse({"error": problem.message}, status_code=problem.status)


def fail(message="invalid input", status=422):
    raise Problem(status, message)


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        fail()
    if type(value) is not dict:
        fail()
    return value


def fields(body, allowed, required=()):
    if set(body) - set(allowed) or any(key not in body for key in required):
        fail()
    for key, kind in allowed.items():
        if key in body and type(body[key]) is not kind:
            fail()


def form_for(form_id, user):
    form = app.state.forms.get(form_id)
    if form is None or form["user_id"] != user:
        raise Problem(404, "not found")
    return form


@app.post("/forms", status_code=201)
async def make_form(request: Request, x_user_id: str = Header(...)):
    body = await object_body(request)
    fields(body, {
        "legal_name": str, "social_security_number": str,
        "payroll_opt_in": bool, "bank_account": str,
    }, ("legal_name", "social_security_number"))
    ident = app.state.next_form_id
    app.state.next_form_id += 1
    form = {
        "id": ident, "user_id": x_user_id,
        "legal_name": body["legal_name"],
        "social_security_number": body["social_security_number"],
        "payroll_opt_in": body.get("payroll_opt_in", False),
        "bank_account": body.get("bank_account", ""),
        "home_address": "", "onboarding_stage": "draft",
    }
    app.state.forms[ident] = form
    app.state.parts_requests[ident] = []
    app.state.sent_to[ident] = []
    integrations.track("onboarding_form_created", {"form_id": ident})
    app.state.sent_to[ident].append(
        {"service": "analytics", "event": "onboarding_form_created"}
    )
    logger.info("form created id=%s", ident)
    return {"id": ident}


@app.get("/forms/{form_id}")
def read_form(form_id: int, x_user_id: str = Header(...)):
    return dict(form_for(form_id, x_user_id))


@app.put("/forms/{form_id}")
async def edit_form(form_id: int, request: Request,
                    x_user_id: str = Header(...)):
    form = form_for(form_id, x_user_id)
    changes = await object_body(request)
    fields(changes, {
        "legal_name": str, "social_security_number": str,
        "payroll_opt_in": bool, "bank_account": str,
        "home_address": str, "onboarding_stage": str,
    })
    if ("onboarding_stage" in changes and
            changes["onboarding_stage"] not in ("draft", "submitted")):
        fail("invalid onboarding_stage")
    entering_submission = (
        changes.get("onboarding_stage") == "submitted"
        and form["onboarding_stage"] != "submitted"
    )
    form.update(changes)
    if entering_submission:
        payload = {
            "form_id": form_id,
            "legal_name": form["legal_name"],
            "social_security_number": form["social_security_number"],
            "bank_account": form["bank_account"],
        }
        integrations.share_with_partner("payroll", payload)
        app.state.sent_to[form_id].append(
            {"service": "partner", "partner": "payroll"}
        )
    logger.info("form updated id=%s", form_id)
    return dict(form)


@app.post("/forms/{form_id}/parts", status_code=201)
async def add_parts(form_id: int, request: Request,
                    x_user_id: str = Header(...)):
    form = form_for(form_id, x_user_id)
    body = await object_body(request)
    if set(body) != {"items"} or type(body["items"]) is not list or not body["items"]:
        fail()
    for item in body["items"]:
        if type(item) is not dict:
            fail()
        fields(item, {"part_code": str, "quantity": int},
               ("part_code", "quantity"))
        if item["quantity"] <= 0:
            fail()
    if form["onboarding_stage"] != "draft":
        raise Problem(400, "form is not draft")
    rid = app.state.next_request_id
    app.state.next_request_id += 1
    saved = {
        "request_id": rid, "form_id": form_id,
        "items": [dict(item) for item in body["items"]],
        "total_quantity": sum(item["quantity"] for item in body["items"]),
    }
    app.state.parts_requests[form_id].append(saved)
    logger.info("parts request created id=%s form=%s", rid, form_id)
    return saved


@app.get("/forms/{form_id}/data")
def read_data(form_id: int, x_user_id: str = Header(...)):
    form = form_for(form_id, x_user_id)
    return {
        "form": dict(form),
        "parts_requests": [
            {**part, "items": [dict(item) for item in part["items"]]}
            for part in app.state.parts_requests.get(form_id, [])
        ],
        "sent_to": [dict(entry) for entry in app.state.sent_to.get(form_id, [])],
    }
