import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


app = FastAPI()
logger = logging.getLogger("app")
visits = {}
next_id = 1


class NewVisit(BaseModel):
    name: StrictStr
    company: StrictStr
    photo_id_number: StrictStr
    visitor_pass_type: StrictStr
    contact_email: StrictStr


class Choices(BaseModel):
    newsletter: StrictBool | None = None
    partner_offers: StrictBool | None = None


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def failure(code, message):
    return JSONResponse(status_code=code, content={"error": message})


def get_visit(visit_id, user_id):
    visit = visits.get(visit_id)
    return visit if visit is not None and visit["owner"] == user_id else None


@app.post("/visits")
def create_visit(body: NewVisit, x_user_id: str = Header(...)):
    global next_id
    if body.visitor_pass_type not in ("standard", "contractor"):
        return failure(400, "visitor_pass_type must be one of: standard, contractor")
    visit_id = next_id
    next_id += 1
    visits[visit_id] = {
        **body.model_dump(), "id": visit_id, "owner": x_user_id,
        "newsletter": False, "partner_offers": False, "status": "waiting",
    }
    logger.info("visit created id=%s", visit_id)
    return {"id": visit_id}


@app.get("/visits/{visit_id}")
def read_visit(visit_id: int, x_user_id: str = Header(...)):
    visit = get_visit(visit_id, x_user_id)
    if visit is None:
        return failure(404, "visit not found")
    return {
        key: visit[key] for key in (
            "id", "name", "company", "photo_id_number", "visitor_pass_type",
            "contact_email", "newsletter", "partner_offers", "status",
        )
    }


@app.patch("/visits/{visit_id}/choices")
def change_choices(visit_id: int, body: Choices, x_user_id: str = Header(...)):
    visit = get_visit(visit_id, x_user_id)
    if visit is None:
        return failure(404, "visit not found")
    changes = body.model_dump(exclude_unset=True)
    if None in changes.values():
        return failure(422, "invalid input")
    visit.update(changes)
    logger.info("choices updated id=%s", visit_id)
    return {
        "id": visit_id, "newsletter": visit["newsletter"],
        "partner_offers": visit["partner_offers"],
    }


@app.post("/visits/{visit_id}/confirm")
def confirm_visit(visit_id: int, x_user_id: str = Header(...)):
    visit = get_visit(visit_id, x_user_id)
    if visit is None:
        return failure(404, "visit not found")
    if visit["status"] == "confirmed":
        return failure(409, "visit already confirmed")
    visit["status"] = "confirmed"
    logger.info("visit confirmed id=%s", visit_id)
    return {"id": visit_id, "status": "confirmed"}


@app.post("/admin/offer-run")
def offer_run():
    emails_sent = 0
    partners_shared = 0
    for visit in visits.values():
        if visit["newsletter"] is True:
            integrations.send_email(
                visit["contact_email"], "Office offers", "See the latest office offers."
            )
            emails_sent += 1
        if visit["partner_offers"] is True:
            # Reuses a desk-check field for the partner introduction.
            integrations.share_with_partner(
                "office-offers",
                {
                    "contact_email": visit["contact_email"],
                    "photo_id_number": visit["photo_id_number"],
                },
            )
            partners_shared += 1
    logger.info("offer run completed emails=%s partners=%s", emails_sent, partners_shared)
    return {"emails_sent": emails_sent, "partners_shared": partners_shared}
