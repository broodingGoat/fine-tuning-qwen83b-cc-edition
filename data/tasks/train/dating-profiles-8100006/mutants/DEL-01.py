import logging

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, StrictInt, StrictStr


app = FastAPI()
logger = logging.getLogger("app")
profiles = {}
owners = {}
mailing = {}
index = {}
next_id = 1
closed_visits = 0
orientations = {"straight", "gay", "bi", "queer"}


class Registration(BaseModel):
    name: StrictStr
    age: StrictInt
    location: StrictStr
    orientation: StrictStr
    email: StrictStr
    phone: StrictStr
    bio: StrictStr


@app.exception_handler(RequestValidationError)
async def bad_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def current(user):
    profile_id = owners.get(user)
    return profiles.get(profile_id) if profile_id is not None else None


@app.post("/profiles")
def register(data: Registration, x_user_id: str = Header(...)):
    global next_id
    if data.orientation not in orientations:
        return error(422, "invalid orientation")
    if current(x_user_id) is not None:
        return error(409, "profile already active")
    profile_id = next_id
    next_id += 1
    profile = data.model_dump() if hasattr(data, "model_dump") else data.dict()
    profile["id"] = profile_id
    profile["visit_count"] = 0
    profiles[profile_id] = profile
    owners[x_user_id] = profile_id
    mailing[profile_id] = {
        "id": profile_id, "name": profile["name"], "email": profile["email"]
    }
    index[profile_id] = {
        "id": profile_id, "name": profile["name"],
        "location": profile["location"], "orientation": profile["orientation"],
    }
    logger.info("profile created id=%s", profile_id)
    return {"id": profile_id}


@app.get("/me")
def me(x_user_id: str = Header(...)):
    profile = current(x_user_id)
    if profile is None:
        return error(404, "profile not found")
    return {key: profile[key] for key in (
        "id", "name", "age", "location", "orientation", "visit_count"
    )}


@app.post("/me/visit")
def visit(x_user_id: str = Header(...)):
    profile = current(x_user_id)
    if profile is None:
        return error(404, "profile not found")
    profile["visit_count"] += 1
    logger.info("visit recorded id=%s", profile["id"])
    return {"visit_count": profile["visit_count"]}


@app.post("/me/close-account", status_code=204)
def close(x_user_id: str = Header(...)):
    global closed_visits
    profile = current(x_user_id)
    if profile is None:
        return error(404, "profile not found")
    profile_id = profile["id"]
    closed_visits += profile["visit_count"]
    del profiles[profile_id]
    del owners[x_user_id]
    # The mailing and search copies remain after the active profile closes.
    logger.info("account closed id=%s", profile_id)
    return Response(status_code=204)


@app.get("/admin/mailing-list")
def mailing_list():
    return {"entries": list(mailing.values())}


@app.get("/search")
def search():
    return {"entries": list(index.values())}


@app.get("/admin/search-export")
def search_export():
    return {"entries": list(index.values())}


@app.get("/admin/visit-counts")
def visit_counts():
    return {"closed_visit_count": closed_visits}
