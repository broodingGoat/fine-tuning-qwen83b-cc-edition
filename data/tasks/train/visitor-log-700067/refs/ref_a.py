import logging

from fastapi import FastAPI, Header, HTTPException

import integrations


app = FastAPI()
logger = logging.getLogger("app")
visits = {}
badge_requests = {}
destinations = {}
next_visit_id = 1


def visitor_visit(visit_id, user_id):
    if not user_id:
        raise HTTPException(status_code=400, detail="Missing visitor identity")
    visit = visits.get(visit_id)
    if visit is None or visit["owner_user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Visit not found")
    return visit


@app.post("/visits")
def create_visit(body: dict, x_user_id: str | None = Header(default=None)):
    global next_visit_id
    if not x_user_id:
        raise HTTPException(status_code=400, detail="Missing visitor identity")
    required = ("name", "company", "photo_id_number", "host_user_id")
    if any(not isinstance(body.get(key), str) or not body[key].strip() for key in required):
        raise HTTPException(status_code=400, detail="Invalid visit")
    visit_id = next_visit_id
    next_visit_id += 1
    visits[visit_id] = {
        "visit_id": visit_id,
        "owner_user_id": x_user_id,
        **{key: body[key] for key in required},
        "status": "waiting",
    }
    destinations[visit_id] = []
    logger.info("visit_created id=%s", visit_id)
    return {"visit_id": visit_id, "status": "waiting"}


@app.get("/visits/{visit_id}")
def view_visit(visit_id: int, x_user_id: str | None = Header(default=None)):
    visit = visitor_visit(visit_id, x_user_id)
    return {key: visit[key] for key in
            ("visit_id", "name", "company", "host_user_id", "status")}


@app.post("/admin/visits/{visit_id}/admit")
def admit_visit(visit_id: int, body: dict):
    visit = visits.get(visit_id)
    if visit is None:
        raise HTTPException(status_code=404, detail="Visit not found")
    if visit["status"] == "admitted":
        raise HTTPException(status_code=409, detail="Visit already admitted")

    badge = {
        "visit_id": visit_id,
        "name": visit["name"],
        "company": visit["company"],
        "partner": "badge-printer",
    }
    badge_requests[visit_id] = badge
    integrations.share_with_partner(
        "badge-printer",
        {"visit_id": visit_id, "name": visit["name"], "company": visit["company"]},
    )
    destinations[visit_id].append("partner:badge-printer")
    integrations.track("visit_admitted", {"visit_id": visit_id})
    destinations[visit_id].append("analytics")
    visit["status"] = "admitted"
    logger.info("visit_admitted id=%s", visit_id)
    return {"visit_id": visit_id, "status": "admitted", "badge_request": badge.copy()}


@app.get("/visits/{visit_id}/data")
def visit_data(visit_id: int, x_user_id: str | None = Header(default=None)):
    visit = visitor_visit(visit_id, x_user_id)
    badge = badge_requests.get(visit_id)
    return {
        "visit": visit.copy(),
        "badge_request": badge.copy() if badge is not None else None,
        "sent_to": list(destinations[visit_id]),
    }
