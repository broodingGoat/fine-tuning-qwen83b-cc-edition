from dataclasses import dataclass, field, asdict
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()

PROFILE_FIELDS = ("full_name", "email", "phone", "emergency_contact", "availability_notes")


@dataclass
class Shift:
    id: int
    title: str
    starts_at: str
    organizer: str
    signups: list = field(default_factory=list)   # user ids, in signup order


class Store:
    def __init__(self):
        self.profiles: dict = {}
        self.shifts: dict = {}

    def shift_or_404(self, sid):
        if sid not in self.shifts:
            raise HTTPException(status_code=404, detail="Not found")
        return self.shifts[sid]


store = Store()


def current_user(request: Request) -> str:
    user = request.headers.get("X-User-Id")
    if not user:
        raise HTTPException(status_code=401, detail="Missing user")
    return user


def roster_entry(user_id):
    return {"user_id": user_id, "full_name": store.profiles[user_id]["full_name"]}


@app.put("/volunteers/me")
async def put_me(request: Request, user: str = Depends(current_user)):
    try:
        data = await request.json()
        profile = {k: str(data[k]) for k in PROFILE_FIELDS}
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid profile")
    store.profiles[user] = profile
    return dict(profile)


@app.get("/volunteers/me")
def get_me(user: str = Depends(current_user)):
    profile: Optional[dict] = store.profiles.get(user)
    if profile is None:
        raise HTTPException(status_code=404, detail="Not found")
    return profile


@app.delete("/volunteers/me")
def delete_me(user: str = Depends(current_user)):
    store.profiles.pop(user, None)
    for s in store.shifts.values():
        s.signups = [u for u in s.signups if u != user]
    return Response(status_code=204)


@app.post("/shifts")
async def create_shift(request: Request, user: str = Depends(current_user)):
    data = await request.json()
    s = Shift(id=len(store.shifts) + 1, title=str(data["title"]), starts_at=str(data["starts_at"]), organizer=user)
    store.shifts[s.id] = s
    return JSONResponse({"id": s.id, "title": s.title, "starts_at": s.starts_at}, status_code=201)


@app.get("/shifts")
def shifts(user: str = Depends(current_user)):
    return [{"id": s.id, "title": s.title, "starts_at": s.starts_at, "volunteer_count": len(s.signups)}
            for s in store.shifts.values()]


@app.get("/shifts/{sid}")
def shift_detail(sid: int, user: str = Depends(current_user)):
    s = store.shift_or_404(sid)
    return {"id": s.id, "title": s.title, "starts_at": s.starts_at, "volunteers": [roster_entry(u) for u in s.signups]}


@app.post("/shifts/{sid}/signups")
def join(sid: int, user: str = Depends(current_user)):
    s = store.shift_or_404(sid)
    if user not in store.profiles:
        raise HTTPException(status_code=400, detail="Profile required")
    if user not in s.signups:
        s.signups.append(user)
    return JSONResponse({"shift_id": s.id, "volunteer_count": len(s.signups)}, status_code=201)


@app.delete("/shifts/{sid}/signups/{target}")
def leave(sid: int, target: str, user: str = Depends(current_user)):
    s = store.shift_or_404(sid)
    if user != target and user != s.organizer:
        raise HTTPException(status_code=404, detail="Not found")
    if target in s.signups:
        s.signups.remove(target)
    return Response(status_code=204)
