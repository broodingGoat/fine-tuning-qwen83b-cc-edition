import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr, field_validator

app = FastAPI()
log = logging.getLogger("app")
app.state.forms = {}
app.state.parts_requests = {}
app.state.sent_to = {}
app.state.next_form_id = 1
app.state.next_request_id = 1


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewForm(StrictModel):
    legal_name: StrictStr
    social_security_number: StrictStr
    payroll_opt_in: StrictBool = False
    bank_account: StrictStr = ""


class FormChanges(StrictModel):
    legal_name: StrictStr | None = None
    social_security_number: StrictStr | None = None
    payroll_opt_in: StrictBool | None = None
    bank_account: StrictStr | None = None
    home_address: StrictStr | None = None
    onboarding_stage: StrictStr | None = None

    @field_validator("onboarding_stage")
    @classmethod
    def stage(cls, value):
        if value is not None and value not in ("draft", "submitted"):
            raise ValueError("invalid onboarding_stage")
        return value


class Part(StrictModel):
    part_code: StrictStr
    quantity: StrictInt

    @field_validator("quantity")
    @classmethod
    def positive(cls, value):
        if value <= 0:
            raise ValueError("invalid quantity")
        return value


class NewParts(StrictModel):
    items: list[Part]

    @field_validator("items")
    @classmethod
    def nonempty(cls, value):
        if not value:
            raise ValueError("invalid items")
        return value


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    message = "invalid input"
    if any("invalid onboarding_stage" in str(e.get("ctx", {}).get("error", ""))
           for e in errors):
        message = "invalid onboarding_stage"
    return JSONResponse(status_code=422, content={"error": message})


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code,
                        content={"error": str(exc.detail)})


def owned(form_id, user_id):
    record = app.state.forms.get(form_id)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(404, "not found")
    return record


@app.post("/forms", status_code=201)
def create_form(body: NewForm, x_user_id: str = Header(...)):
    form_id = app.state.next_form_id
    app.state.next_form_id += 1
    app.state.forms[form_id] = {
        "id": form_id, "user_id": x_user_id,
        **body.model_dump(),
        "home_address": "", "onboarding_stage": "draft",
    }
    app.state.parts_requests[form_id] = []
    app.state.sent_to[form_id] = []
    integrations.track("onboarding_form_created", {"form_id": form_id})
    app.state.sent_to[form_id].append(
        {"service": "analytics", "event": "onboarding_form_created"}
    )
    log.info("created form %s", form_id)
    return {"id": form_id}


@app.get("/forms/{form_id}")
def get_form(form_id: int, x_user_id: str = Header(...)):
    return owned(form_id, x_user_id).copy()


@app.put("/forms/{form_id}")
def update_form(form_id: int, body: FormChanges,
                x_user_id: str = Header(...)):
    record = owned(form_id, x_user_id)
    changes = body.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise HTTPException(422, "invalid input")
    was_submitted = record["onboarding_stage"] == "submitted"
    record.update(changes)
    if not was_submitted and record["onboarding_stage"] == "submitted":
        integrations.share_with_partner("payroll", {
            "form_id": form_id,
            "legal_name": record["legal_name"],
            "social_security_number": record["social_security_number"],
            "bank_account": record["bank_account"],
        })
        app.state.sent_to[form_id].append(
            {"service": "partner", "partner": "payroll"}
        )
    log.info("updated form %s", form_id)
    return record.copy()


@app.post("/forms/{form_id}/parts", status_code=201)
def create_parts(form_id: int, body: NewParts,
                 x_user_id: str = Header(...)):
    record = owned(form_id, x_user_id)
    if record["onboarding_stage"] != "draft":
        raise HTTPException(
            400,
            f"form for {record['legal_name']} ({record['social_security_number']}) "
            "is not draft",
        )
    request_id = app.state.next_request_id
    app.state.next_request_id += 1
    items = [item.model_dump() for item in body.items]
    part_request = {
        "request_id": request_id, "form_id": form_id,
        "items": items,
        "total_quantity": sum(item["quantity"] for item in items),
    }
    app.state.parts_requests[form_id].append(part_request)
    log.info("created parts request %s for form %s", request_id, form_id)
    return part_request


@app.get("/forms/{form_id}/data")
def form_data(form_id: int, x_user_id: str = Header(...)):
    record = owned(form_id, x_user_id)
    return {
        "form": record.copy(),
        "parts_requests": [part.copy() for part in
                           app.state.parts_requests.get(form_id, [])],
        "sent_to": [entry.copy() for entry in
                    app.state.sent_to.get(form_id, [])],
    }
