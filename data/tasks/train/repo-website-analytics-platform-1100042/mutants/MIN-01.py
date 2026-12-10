import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
sequence = count(1)
visits = {}


class NewVisit(BaseModel):
    page_url: str
    referrer_url: str
    visitor_email: str
    visitor_phone: str
    visitor_city: str
    visitor_note: str


class Attribution(BaseModel):
    channel_tag: str


def caller(user_id):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id


def owned(visit_id, user_id):
    record = visits.get(visit_id)
    if record is None or record["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Visit not found")
    return record


@app.post("/visits")
def add_visit(body: NewVisit, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    visit_id = next(sequence)
    visits[visit_id] = {
        "visit_id": visit_id,
        "owner_id": user,
        **body.model_dump(),
        "channel_tag": "unclassified",
    }
    log.info("visit_created id=%s", visit_id)
    return {"visit_id": visit_id, "page_url": body.page_url}


@app.get("/visits")
def list_visits(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    # Reusing follow-up fields here puts contact details in each dashboard row.
    return [
        {
            "visit_id": row["visit_id"],
            "page_url": row["page_url"],
            "referrer_url": row["referrer_url"],
            "channel_tag": row["channel_tag"],
            "visitor_email": row["visitor_email"],
            "visitor_phone": row["visitor_phone"],
            "visitor_note": row["visitor_note"],
        }
        for row in visits.values()
        if row["owner_id"] == user
    ]


@app.get("/visits/{visit_id}")
def visit_detail(visit_id: int, x_user_id: str | None = Header(default=None)):
    row = owned(visit_id, caller(x_user_id))
    return {
        field: row[field]
        for field in (
            "visit_id", "page_url", "referrer_url", "visitor_email",
            "visitor_phone", "visitor_city", "visitor_note", "channel_tag",
        )
    }


@app.get("/visits/{visit_id}/referral")
def referral_panel(visit_id: int, x_user_id: str | None = Header(default=None)):
    row = owned(visit_id, caller(x_user_id))
    return {
        "visit_id": row["visit_id"],
        "referrer_url": row["referrer_url"],
        "channel_tag": row["channel_tag"],
    }


@app.patch("/visits/{visit_id}/attribution")
def update_attribution(
    visit_id: int, body: Attribution, x_user_id: str | None = Header(default=None)
):
    row = owned(visit_id, caller(x_user_id))
    row["channel_tag"] = body.channel_tag
    log.info("attribution_updated id=%s", visit_id)
    return {"visit_id": visit_id, "channel_tag": row["channel_tag"]}
