import logging

import integrations
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")


class NewIntake(BaseModel):
    name: str
    case_details: str
    contact_email: str
    callback_phone: str
    partner_offer_opt_in: bool = False


class Changes(BaseModel):
    name: str | None = None
    case_details: str | None = None
    contact_email: str | None = None
    callback_phone: str | None = None


class OfferChoice(BaseModel):
    partner_offer_opt_in: bool


class Store:
    def __init__(self):
        self.rows = {}
        self.cached = {}
        self.sequence = 0
        self.read_hits = 0
        self.read_misses = 0

    def find(self, number, caller):
        if not caller:
            raise HTTPException(status_code=401, detail="Authentication required")
        item = self.rows.get(number)
        if item is None or item["caller"] != caller:
            raise HTTPException(status_code=404, detail="Not found")
        return item

    def clear(self):
        count = len(self.cached)
        self.cached = {}
        self.read_hits = 0
        self.read_misses = 0
        return count


store = Store()
visible = ("name", "case_details", "contact_email", "callback_phone")


def response_row(number, row):
    return dict(
        intake_id=number,
        **{key: row[key] for key in (*visible, "partner_offer_opt_in")},
    )


def response_summary(number, row):
    return dict(intake_id=number, **{key: row[key] for key in visible})


def partner_request(row):
    integrations.share_with_partner(
        "consultation-network",
        {"name": row["name"], "contact_email": row["contact_email"]},
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    return JSONResponse({"detail": "Internal error"}, status_code=500)


@app.post("/intakes")
def open_intake(data: NewIntake, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(401, "Authentication required")
    store.sequence += 1
    number = store.sequence
    row = {"caller": x_user_id, **data.model_dump()}
    store.rows[number] = row
    logger.info("opened intake %s", number)
    integrations.send_email(row["contact_email"], "Intake received", "Your intake was received.")
    integrations.send_sms(row["callback_phone"], "Your callback request was received.")
    integrations.track("intake_created", {"intake_id": number})
    if row["partner_offer_opt_in"]:
        partner_request(row)
    return response_row(number, row)


@app.get("/intakes/{intake_id}/summary")
def read_summary(intake_id: int, x_user_id: str | None = Header(default=None)):
    row = store.find(intake_id, x_user_id)
    if intake_id not in store.cached:
        store.read_misses += 1
        store.cached[intake_id] = response_summary(intake_id, row)
        logger.debug("summary prepared %s", intake_id)
    else:
        store.read_hits += 1
        logger.debug("summary reused %s", intake_id)
    return dict(store.cached[intake_id])


@app.patch("/intakes/{intake_id}")
def revise_intake(
    intake_id: int, data: Changes, x_user_id: str | None = Header(default=None)
):
    row = store.find(intake_id, x_user_id)
    for key, value in data.model_dump(exclude_unset=True, exclude_none=True).items():
        row[key] = value
    store.cached.pop(intake_id, None)
    logger.info("revised intake %s", intake_id)
    return response_row(intake_id, row)


@app.get("/intakes/{intake_id}/offer-preference")
def read_choice(intake_id: int, x_user_id: str | None = Header(default=None)):
    row = store.find(intake_id, x_user_id)
    return {"intake_id": intake_id, "partner_offer_opt_in": row["partner_offer_opt_in"]}


@app.put("/intakes/{intake_id}/offer-preference")
def change_choice(
    intake_id: int, data: OfferChoice, x_user_id: str | None = Header(default=None)
):
    row = store.find(intake_id, x_user_id)
    request_introduction = data.partner_offer_opt_in and not row["partner_offer_opt_in"]
    row["partner_offer_opt_in"] = data.partner_offer_opt_in
    logger.info("changed offer choice %s", intake_id)
    if request_introduction:
        partner_request(row)
    return {"intake_id": intake_id, "partner_offer_opt_in": row["partner_offer_opt_in"]}


@app.post("/admin/cache/clear")
def reset_summary_cache():
    removed = store.clear()
    logger.info("cleared summary cache")
    return {"cleared": removed}


@app.get("/admin/cache/stats")
def summary_cache_stats():
    return {
        "entries": len(store.cached),
        "hits": store.read_hits,
        "misses": store.read_misses,
    }
