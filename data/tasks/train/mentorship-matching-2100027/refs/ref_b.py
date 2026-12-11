import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class Store:
    def __init__(self):
        self.people = {}
        self.requests = []
        self.sent = []
        self.person_sequence = 0

    def add_person(self, owner, values):
        self.person_sequence += 1
        person = dict(
            values,
            id=self.person_sequence,
            owner=owner,
            status="active",
            offer_updates=False,
        )
        self.people[person["id"]] = person
        return person

    def visible(self, number, owner):
        person = self.people.get(number)
        if person is None or person["owner"] != owner:
            return None
        return person

    def add_request(self, person, focus):
        item = {
            "id": len(self.requests) + 1,
            "profile_id": person["id"],
            "focus": focus,
            "status": "requested",
        }
        self.requests.append(item)
        return item


db = Store()
profile_keys = (
    "id", "name", "career_goals", "email", "status", "offer_updates"
)


def fail(status, message):
    return JSONResponse({"error": message}, status_code=status)


def identity(req):
    value = req.headers.get("x-user-id")
    return value if value else None


async def input_of(req, expected):
    try:
        value = await req.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    for name, required_type in expected.items():
        if name not in value or type(value[name]) is not required_type:
            return None
    return value


def profile_output(person):
    return {field: person[field] for field in profile_keys}


def authorized(req, number):
    owner = identity(req)
    if owner is None:
        return None, fail(400, "invalid request")
    person = db.visible(number, owner)
    if person is None:
        return None, fail(404, "not found")
    return person, None


@app.post("/profiles")
async def add_profile(req: Request):
    owner = identity(req)
    if owner is None:
        return fail(400, "invalid request")
    values = await input_of(
        req, {"name": str, "career_goals": str, "email": str}
    )
    if values is None:
        return fail(400, "invalid request")
    person = db.add_person(
        owner,
        {field: values[field] for field in ("name", "career_goals", "email")},
    )
    logger.info("created profile %d", person["id"])
    return {"id": person["id"]}


@app.get("/profiles/{id}")
async def get_profile(id: int, req: Request):
    person, problem = authorized(req, id)
    if problem is not None:
        return problem
    logger.info("read profile %d", id)
    return profile_output(person)


@app.patch("/profiles/{id}/status")
async def set_status(id: int, req: Request):
    person, problem = authorized(req, id)
    if problem is not None:
        return problem
    values = await input_of(req, {"status": str})
    if values is None:
        return fail(400, "invalid request")
    if values["status"] not in {"active", "paused"}:
        return fail(422, "invalid status")
    person["status"] = values["status"]
    logger.info("changed status for profile %d", id)
    return {"id": id, "status": person["status"]}


@app.get("/profiles/{id}/offers")
async def get_offers(id: int, req: Request):
    person, problem = authorized(req, id)
    if problem is not None:
        return problem
    logger.info("read offer preference for profile %d", id)
    return {"id": id, "offer_updates": person["offer_updates"]}


@app.patch("/profiles/{id}/offers")
async def set_offers(id: int, req: Request):
    person, problem = authorized(req, id)
    if problem is not None:
        return problem
    values = await input_of(req, {"offer_updates": bool})
    if values is None:
        return fail(400, "invalid request")
    person["offer_updates"] = values["offer_updates"]
    logger.info("changed offer preference for profile %d", id)
    return {"id": id, "offer_updates": person["offer_updates"]}


@app.post("/profiles/{id}/matches")
async def add_match(id: int, req: Request):
    person, problem = authorized(req, id)
    if problem is not None:
        return problem
    values = await input_of(req, {"focus": str})
    if values is None:
        return fail(400, "invalid request")
    if values["focus"] not in {"design", "engineering"}:
        return fail(422, "invalid focus")
    if person["status"] == "paused":
        return fail(409, "profile paused")
    item = db.add_request(person, values["focus"])
    if person["offer_updates"] is True:
        inquiry = {
            field: person[field]
            for field in ("name", "career_goals", "email")
        }
        inquiry["focus"] = values["focus"]
        integrations.share_with_partner("mentor-network", inquiry)
        db.sent.append({
            "profile_id": id,
            "match_id": item["id"],
            "service": "partner",
            "partner": "mentor-network",
        })
    logger.info("requested match %d", item["id"])
    return dict(item)


@app.get("/me/data")
async def data_inventory(req: Request):
    owner = identity(req)
    if owner is None:
        return fail(400, "invalid request")
    people = [
        person for person in db.people.values()
        if person["owner"] == owner
    ]
    numbers = {person["id"] for person in people}
    logger.info("read data inventory")
    return {
        "profiles": [profile_output(person) for person in people],
        "matches": [
            dict(item) for item in db.requests
            if item["profile_id"] in numbers
        ],
        "disclosures": [
            dict(item) for item in db.sent
            if item["profile_id"] in numbers
        ],
    }
