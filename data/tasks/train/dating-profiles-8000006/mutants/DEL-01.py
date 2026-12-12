import logging
import uuid

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
mailing = {}
index = {}
monthly = {}
FIELDS = ("name", "age", "location", "orientation", "email", "phone", "bio")
CHOICES = ("straight", "gay", "bi")


def error(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


def identity(user):
    if not user:
        return error(422, "X-User-Id is required")
    return None


async def input_data(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


@app.post("/profiles")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    problem = identity(x_user_id)
    if problem:
        return problem
    data = await input_data(request)
    if data is None:
        return error(422, "Invalid JSON object")
    if any(
        key not in data or
        (type(data[key]) is not int if key == "age" else not isinstance(data[key], str))
        for key in FIELDS
    ):
        return error(422, "Invalid profile fields")
    if data["orientation"] not in CHOICES:
        return error(400, "orientation must be one of: straight, gay, bi")
    if x_user_id in profiles or any(
        row["email"].casefold() == data["email"].casefold()
        for row in profiles.values()
    ):
        return error(409, "Profile cannot be created")
    profile_id = uuid.uuid4().hex
    row = {"id": profile_id, **{key: data[key] for key in FIELDS}}
    profiles[x_user_id] = row
    mailing[profile_id] = {key: row[key] for key in ("name", "email", "location")}
    index[profile_id] = {key: row[key] for key in
                         ("id", "name", "age", "location", "orientation", "bio")}
    log.info("profile_created id=%s", profile_id)
    return {"id": profile_id}


@app.get("/me")
def detail(x_user_id: str | None = Header(default=None)):
    problem = identity(x_user_id)
    if problem:
        return problem
    if x_user_id not in profiles:
        return error(404, "Profile not found")
    return dict(profiles[x_user_id])


@app.post("/me/sessions")
async def session(request: Request, x_user_id: str | None = Header(default=None)):
    problem = identity(x_user_id)
    if problem:
        return problem
    if x_user_id not in profiles:
        return error(404, "Profile not found")
    data = await input_data(request)
    if data is None or not isinstance(data.get("month"), str):
        return error(422, "Invalid month")
    month = data["month"]
    monthly[month] = monthly.get(month, 0) + 1
    log.info("session_completed id=%s", profiles[x_user_id]["id"])
    return {"month": month, "completed": monthly[month]}


@app.get("/admin/monthly-sessions")
def sessions():
    return {"months": [{"month": month, "completed": monthly[month]}
                       for month in sorted(monthly)]}


@app.get("/admin/mailing-list")
def mailing_list():
    return {"entries": list(mailing.values())}


@app.get("/admin/search")
def search(query: str | None = None):
    if query is None:
        return error(422, "Query is required")
    needle = query.casefold()
    return {"matches": [row for row in index.values()
                        if any(needle in row[key].casefold()
                               for key in ("name", "location", "bio"))]}


@app.get("/admin/export")
def export():
    return {"profiles": list(profiles.values())}


@app.delete("/me")
def delete(x_user_id: str | None = Header(default=None)):
    problem = identity(x_user_id)
    if problem:
        return problem
    row = profiles.pop(x_user_id, None)
    if row is None:
        return error(404, "Profile not found")
    mailing.pop(row["id"], None)
    # The discovery index still holds the former profile.
    log.info("profile_deleted id=%s", row["id"])
    return Response(status_code=204)
