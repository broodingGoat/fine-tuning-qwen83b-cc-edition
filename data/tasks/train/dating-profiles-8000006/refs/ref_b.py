import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import Response

app = FastAPI()
logger = logging.getLogger("app")
ORIENTATIONS = ("straight", "gay", "bi")


@dataclass
class Profile:
    owner: str
    id: str
    name: str
    age: int
    location: str
    orientation: str
    email: str
    phone: str
    bio: str

    def public(self):
        return {key: getattr(self, key) for key in
                ("id", "name", "age", "location", "orientation",
                 "email", "phone", "bio")}


class Store:
    def __init__(self):
        self.people = {}
        self.digest = []
        self.discovery = []
        self.completed = {}

    def find(self, owner):
        if not owner:
            raise HTTPException(422, "X-User-Id is required")
        person = self.people.get(owner)
        if person is None:
            raise HTTPException(404, "Profile not found")
        return person


store = Store()


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(422, "Invalid JSON object")
    if not isinstance(value, dict):
        raise HTTPException(422, "Invalid JSON object")
    return value


@app.post("/profiles")
async def register(request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(422, "X-User-Id is required")
    data = await object_body(request)
    strings = ("name", "location", "orientation", "email", "phone", "bio")
    if any(not isinstance(data.get(key), str) for key in strings) or type(data.get("age")) is not int:
        raise HTTPException(422, "Invalid profile fields")
    if data["orientation"] not in ORIENTATIONS:
        raise HTTPException(400, "orientation must be one of: straight, gay, bi")
    if x_user_id in store.people or any(
        p.email.casefold() == data["email"].casefold() for p in store.people.values()
    ):
        raise HTTPException(409, "Profile cannot be created")
    p = Profile(x_user_id, uuid4().hex, **{key: data[key] for key in
                ("name", "age", "location", "orientation", "email", "phone", "bio")})
    store.people[x_user_id] = p
    store.digest.append((p.id, {"name": p.name, "email": p.email, "location": p.location}))
    store.discovery.append((p.id, {key: getattr(p, key) for key in
                            ("id", "name", "age", "location", "orientation", "bio")}))
    logger.info("profile_created id=%s", p.id)
    return {"id": p.id}


@app.get("/me")
def me(x_user_id: str | None = Header(default=None)):
    return store.find(x_user_id).public()


@app.post("/me/sessions")
async def add_session(request: Request, x_user_id: str | None = Header(default=None)):
    person = store.find(x_user_id)
    data = await object_body(request)
    month = data.get("month")
    if not isinstance(month, str):
        raise HTTPException(422, "Invalid month")
    store.completed[month] = store.completed.get(month, 0) + 1
    logger.info("session_completed id=%s", person.id)
    return {"month": month, "completed": store.completed[month]}


@app.get("/admin/monthly-sessions")
def monthly_sessions():
    return {"months": [{"month": k, "completed": v}
                       for k, v in sorted(store.completed.items())]}


@app.get("/admin/mailing-list")
def mailing_list():
    return {"entries": [entry for _, entry in store.digest]}


@app.get("/admin/search")
def search(query: str | None = None):
    if query is None:
        raise HTTPException(422, "Query is required")
    q = query.casefold()
    return {"matches": [entry for _, entry in store.discovery
                        if any(q in entry[field].casefold()
                               for field in ("name", "location", "bio"))]}


@app.get("/admin/export")
def export():
    return {"profiles": [person.public() for person in store.people.values()]}


@app.delete("/me")
def remove(x_user_id: str | None = Header(default=None)):
    person = store.find(x_user_id)
    del store.people[x_user_id]
    store.digest[:] = [(key, entry) for key, entry in store.digest if key != person.id]
    store.discovery[:] = [(key, entry) for key, entry in store.discovery if key != person.id]
    logger.info("profile_deleted id=%s", person.id)
    return Response(status_code=204)
