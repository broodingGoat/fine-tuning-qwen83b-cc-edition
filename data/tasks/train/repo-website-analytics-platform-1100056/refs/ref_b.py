import logging
from datetime import datetime, timezone

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")


class Dashboard:
    def __init__(self):
        self.websites = {}
        self.visits = {}

    def website(self, identifier, owner):
        record = self.websites.get(identifier)
        if record is None or record["owner"] != owner:
            raise HTTPException(404)
        return record

    def visit(self, identifier, reference):
        record = self.visits.get((identifier, reference))
        if record is None:
            raise HTTPException(404)
        return record


store = Dashboard()


@app.exception_handler(HTTPException)
async def known_error(request, error):
    return JSONResponse(
        status_code=error.status_code,
        content={"detail": "Request could not be completed"},
    )


@app.exception_handler(Exception)
async def unknown_error(request, error):
    return JSONResponse(
        status_code=500,
        content={"detail": "Request could not be completed"},
    )


async def fields(request, names):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        raise HTTPException(400)
    if not isinstance(data, dict):
        raise HTTPException(400)
    if any(not isinstance(data.get(name), str) for name in names):
        raise HTTPException(422)
    return {name: data[name] for name in names}


async def caller(request):
    user = request.headers.get("X-User-Id")
    if not user:
        raise HTTPException(422)
    return user


@app.post("/sites", status_code=201)
async def add_website(request: Request):
    owner = await caller(request)
    data = await fields(request, ("site_id", "label", "billing_email", "ingest_key"))
    identifier = data["site_id"]
    if identifier in store.websites:
        raise HTTPException(409)
    store.websites[identifier] = {
        "owner": owner,
        "label": data["label"],
        "billing_email": data["billing_email"],
        "ingest_key": data["ingest_key"],
    }
    log.info("website registered")
    return {name: data[name] for name in ("site_id", "label", "ingest_key")}


@app.get("/sites")
async def websites(request: Request):
    owner = await caller(request)
    return {
        "sites": [
            {"site_id": identifier, "label": row["label"]}
            for identifier, row in store.websites.items()
            if row["owner"] == owner
        ]
    }


@app.get("/sites/{site_id}")
async def website(site_id: str, request: Request):
    owner = await caller(request)
    row = store.website(site_id, owner)
    count = sum(identifier == site_id for identifier, _ in store.visits)
    return {"site_id": site_id, "label": row["label"], "session_count": count}


@app.post("/sites/{site_id}/sessions", status_code=201)
async def add_visit(site_id: str, request: Request):
    owner = await caller(request)
    website_row = store.website(site_id, owner)
    data = await fields(
        request,
        (
            "ingest_key",
            "session_ref",
            "landing_path",
            "visitor_email",
            "callback_phone",
            "session_note",
        ),
    )
    if data["ingest_key"] != website_row["ingest_key"]:
        raise HTTPException(403)
    visit_key = (site_id, data["session_ref"])
    if visit_key in store.visits:
        raise HTTPException(409)
    timestamp = datetime.now(timezone.utc).isoformat()
    store.visits[visit_key] = {
        "landing_path": data["landing_path"],
        "started_at": timestamp,
        "visitor_email": data["visitor_email"],
        "callback_phone": data["callback_phone"],
        "session_note": data["session_note"],
    }
    log.info("visit recorded")
    return {
        "session_ref": data["session_ref"],
        "landing_path": data["landing_path"],
        "started_at": timestamp,
    }


@app.get("/sites/{site_id}/sessions")
async def visits(site_id: str, request: Request):
    owner = await caller(request)
    store.website(site_id, owner)
    return {
        "sessions": [
            {"session_ref": reference, "landing_path": row["landing_path"]}
            for (identifier, reference), row in store.visits.items()
            if identifier == site_id
        ]
    }


@app.get("/sites/{site_id}/sessions/{session_ref}")
async def visit(site_id: str, session_ref: str, request: Request):
    owner = await caller(request)
    store.website(site_id, owner)
    row = store.visit(site_id, session_ref)
    return {
        "session_ref": session_ref,
        "landing_path": row["landing_path"],
        "started_at": row["started_at"],
    }
