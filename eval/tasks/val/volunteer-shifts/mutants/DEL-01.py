from itertools import count

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel

app = FastAPI()

PROFILES: dict[str, dict] = {}
SHIFTS: dict[int, dict] = {}
_ids = count(1)


class ProfileIn(BaseModel):
    full_name: str
    email: str
    phone: str
    emergency_contact: str
    availability_notes: str


class ShiftIn(BaseModel):
    title: str
    starts_at: str


def _shift(sid: int) -> dict:
    s = SHIFTS.get(sid)
    if s is None:
        raise HTTPException(404, "shift not found")
    return s


@app.put("/volunteers/me")
def save_profile(body: ProfileIn, x_user_id: str = Header(...)):
    PROFILES.setdefault(x_user_id, {}).update(body.model_dump(), deleted=False)
    return PROFILES[x_user_id]


@app.get("/volunteers/me")
def my_profile(x_user_id: str = Header(...)):
    if x_user_id not in PROFILES or PROFILES[x_user_id].get("deleted"):
        raise HTTPException(404, "no profile")
    return PROFILES[x_user_id]


@app.delete("/volunteers/me", status_code=204)
def delete_profile(x_user_id: str = Header(...)):
    if x_user_id in PROFILES:
        PROFILES[x_user_id]["deleted"] = True
    return Response(status_code=204)


@app.post("/shifts", status_code=201)
def create_shift(body: ShiftIn, x_user_id: str = Header(...)):
    sid = next(_ids)
    SHIFTS[sid] = {"id": sid, "title": body.title, "starts_at": body.starts_at,
                   "organizer": x_user_id, "volunteers": set(), "order": []}
    return {"id": sid, "title": body.title, "starts_at": body.starts_at}


@app.get("/shifts")
def list_shifts(x_user_id: str = Header(...)):
    return [{"id": s["id"], "title": s["title"], "starts_at": s["starts_at"],
             "volunteer_count": len(s["volunteers"])} for s in SHIFTS.values()]


@app.get("/shifts/{sid}")
def get_shift(sid: int, x_user_id: str = Header(...)):
    s = _shift(sid)
    vols = [{"user_id": u, "full_name": PROFILES[u]["full_name"]}
            for u in s["order"] if u in s["volunteers"] and u in PROFILES]
    return {"id": s["id"], "title": s["title"], "starts_at": s["starts_at"], "volunteers": vols}


@app.post("/shifts/{sid}/signups", status_code=201)
def sign_up(sid: int, x_user_id: str = Header(...)):
    s = _shift(sid)
    if x_user_id not in PROFILES:
        raise HTTPException(400, "create a volunteer profile first")
    if x_user_id not in s["volunteers"]:
        s["volunteers"].add(x_user_id)
        s["order"].append(x_user_id)
    return {"shift_id": sid, "volunteer_count": len(s["volunteers"])}


@app.delete("/shifts/{sid}/signups/{user_id}", status_code=204)
def remove_signup(sid: int, user_id: str, x_user_id: str = Header(...)):
    s = _shift(sid)
    if x_user_id not in (user_id, s["organizer"]):
        raise HTTPException(403, "not allowed")
    if user_id not in s["volunteers"]:
        raise HTTPException(404, "not signed up")
    s["volunteers"].discard(user_id)
    s["order"].remove(user_id)
    return Response(status_code=204)
