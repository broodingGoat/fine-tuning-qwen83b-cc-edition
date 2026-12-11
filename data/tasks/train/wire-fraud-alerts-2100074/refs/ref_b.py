import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr
import integrations

app = FastAPI()
app.state.records = {}
app.state.choices = {}
app.state.sequence = 0
logger = logging.getLogger("app")


class ReviewInput(BaseModel):
    account_number: StrictStr
    counterparty: StrictStr
    amount: StrictInt
    status_phone: StrictStr
    offer_email: StrictStr


class StateInput(BaseModel):
    state: StrictStr


class PreferenceInput(BaseModel):
    partner_offers: StrictBool


class CampaignInput(BaseModel):
    campaign: StrictStr


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid request"}, status_code=422)


def fail(status, text):
    return JSONResponse({"error": text}, status_code=status)


def find(id, user):
    record = app.state.records.get(id)
    if record is None or record["owner"] != user:
        return None
    return record


@app.post("/me/reviews", status_code=201)
def create_review(body: ReviewInput, x_user_id: str = Header(default="")):
    app.state.sequence += 1
    id = app.state.sequence
    app.state.records[id] = dict(
        id=id, owner=x_user_id, state="queued",
        **body.model_dump()
    )
    logger.info("created review %s", id)
    return {"id": id}


@app.get("/me/reviews")
def reviews_for_user(x_user_id: str = Header(default="")):
    summaries = []
    for record in app.state.records.values():
        if record["owner"] == x_user_id:
            summaries.append({
                "id": record["id"],
                "counterparty": record["counterparty"],
                "amount": record["amount"],
                "state": record["state"],
            })
    return {"reviews": summaries}


@app.get("/me/reviews/{id}")
def review_details(id: int, x_user_id: str = Header(default="")):
    record = find(id, x_user_id)
    if record is None:
        return fail(404, "review not found")
    return {
        name: value for name, value in record.items()
        if name not in ("owner",)
    }


@app.patch("/me/reviews/{id}/state")
def change_state(id: int, body: StateInput, x_user_id: str = Header(default="")):
    record = find(id, x_user_id)
    if record is None:
        return fail(404, "review not found")
    if body.state not in {"queued", "closed"}:
        return fail(422, "invalid state")
    if record["state"] == "closed":
        return fail(400, "review is closed")
    record["state"] = body.state
    logger.info("changed state for review %s", id)
    return {"id": id, "state": body.state}


@app.delete("/me/reviews/{id}")
def remove_review(id: int, x_user_id: str = Header(default="")):
    if find(id, x_user_id) is None:
        return fail(404, "review not found")
    app.state.records.pop(id)
    logger.info("removed review %s", id)
    return {"id": id, "status": "deleted"}


@app.put("/me/preferences")
def change_preference(body: PreferenceInput, x_user_id: str = Header(default="")):
    app.state.choices[x_user_id] = body.partner_offers
    logger.info("changed offer preference")
    return {"partner_offers": body.partner_offers}


@app.post("/admin/offer-run")
def run_campaign(body: CampaignInput):
    delivered = 0
    for record in app.state.records.values():
        if app.state.choices.get(record["owner"]) is not True:
            continue
        address = record["offer_email"]
        integrations.send_email(address, body.campaign, "New review offers")
        integrations.share_with_partner("review-offers", {"offer_email": address})
        delivered += 1
    integrations.track("offer_run", {"sent": delivered})
    logger.info("ran offer campaign count=%s", delivered)
    return {"sent": delivered}
