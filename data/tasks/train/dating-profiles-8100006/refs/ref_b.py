import itertools
import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, StrictInt, StrictStr


app = FastAPI()
events = logging.getLogger("app")
numbers = itertools.count(1)
by_user = {}
mailing_rows = []
search_rows = []
closed_visit_total = [0]
allowed = ("straight", "gay", "bi", "queer")


@dataclass
class Profile:
    id: int
    name: str
    age: int
    location: str
    orientation: str
    email: str
    phone: str
    bio: str
    visit_count: int = 0

    def display(self):
        return {
            "id": self.id, "name": self.name, "age": self.age,
            "location": self.location, "orientation": self.orientation,
            "visit_count": self.visit_count,
        }


class NewProfile(BaseModel):
    name: StrictStr
    age: StrictInt
    location: StrictStr
    orientation: StrictStr
    email: StrictStr
    phone: StrictStr
    bio: StrictStr


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


@app.post("/profiles")
def add_profile(payload: NewProfile, x_user_id: str = Header(...)):
    if payload.orientation not in allowed:
        return failure(422, "invalid orientation")
    if x_user_id in by_user:
        return failure(409, "profile already active")
    fields = payload.model_dump() if hasattr(payload, "model_dump") else payload.dict()
    record = Profile(id=next(numbers), **fields)
    by_user[x_user_id] = record
    mailing_rows.append({
        "id": record.id, "name": record.name, "email": record.email
    })
    search_rows.append({
        "id": record.id, "name": record.name,
        "location": record.location, "orientation": record.orientation,
    })
    events.info("created profile %d", record.id)
    return {"id": record.id}


@app.get("/me")
def show_profile(x_user_id: str = Header(...)):
    record = by_user.get(x_user_id)
    if record is None:
        return failure(404, "profile not found")
    return record.display()


@app.post("/me/visit")
def count_visit(x_user_id: str = Header(...)):
    record = by_user.get(x_user_id)
    if record is None:
        return failure(404, "profile not found")
    record.visit_count += 1
    events.info("recorded visit for profile %d", record.id)
    return {"visit_count": record.visit_count}


@app.post("/me/close-account", status_code=204)
def close_profile(x_user_id: str = Header(...)):
    record = by_user.pop(x_user_id, None)
    if record is None:
        return failure(404, "profile not found")
    closed_visit_total[0] += record.visit_count
    mailing_rows[:] = [row for row in mailing_rows if row["id"] != record.id]
    search_rows[:] = [row for row in search_rows if row["id"] != record.id]
    events.info("closed profile %d", record.id)
    return Response(status_code=204)


@app.get("/admin/mailing-list")
def list_mailing():
    return {"entries": list(mailing_rows)}


@app.get("/search")
def find_profiles():
    return {"entries": list(search_rows)}


@app.get("/admin/search-export")
def export_search():
    return {"entries": list(search_rows)}


@app.get("/admin/visit-counts")
def closed_counts():
    return {"closed_visit_count": closed_visit_total[0]}
