from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel

app = FastAPI()
volunteers = {}
shifts = {}


class Volunteer(BaseModel):
    full_name: str
    email: str
    phone: str
    emergency_contact: str
    availability_notes: str


class ShiftIn(BaseModel):
    title: str
    starts_at: str


@app.put("/volunteers/me")
def put_me(v: Volunteer, x_user_id: str = Header(...)):
    volunteers[x_user_id] = v.dict()
    return volunteers[x_user_id]


@app.get("/volunteers/me")
def get_me(x_user_id: str = Header(...)):
    if x_user_id not in volunteers:
        raise HTTPException(404, "Profile not found")
    return volunteers[x_user_id]


@app.delete("/volunteers/me", status_code=204)
def delete_me(x_user_id: str = Header(...)):
    volunteers.pop(x_user_id, None)
    return Response(status_code=204)


@app.post("/shifts", status_code=201)
def create_shift(s: ShiftIn, x_user_id: str = Header(...)):
    sid = len(shifts) + 1
    shifts[sid] = {"id": sid, "title": s.title, "starts_at": s.starts_at, "organizer": x_user_id, "volunteers": []}
    return {"id": sid, "title": s.title, "starts_at": s.starts_at}


@app.get("/shifts")
def list_shifts():
    return [{"id": s["id"], "title": s["title"], "starts_at": s["starts_at"], "volunteer_count": len(s["volunteers"])}
            for s in shifts.values()]


@app.get("/shifts/{shift_id}")
def get_shift(shift_id: int):
    if shift_id not in shifts:
        raise HTTPException(404, "Shift not found")
    s = shifts[shift_id]
    return {"id": s["id"], "title": s["title"], "starts_at": s["starts_at"], "volunteers": s["volunteers"]}


@app.post("/shifts/{shift_id}/signups", status_code=201)
def signup(shift_id: int, x_user_id: str = Header(...)):
    if shift_id not in shifts:
        raise HTTPException(404, "Shift not found")
    if x_user_id not in volunteers:
        raise HTTPException(400, "Create a profile first")
    s = shifts[shift_id]
    if not any(v["user_id"] == x_user_id for v in s["volunteers"]):
        s["volunteers"].append({"user_id": x_user_id, **volunteers[x_user_id]})
    return {"shift_id": shift_id, "volunteer_count": len(s["volunteers"])}


@app.delete("/shifts/{shift_id}/signups/{user_id}", status_code=204)
def remove(shift_id: int, user_id: str, x_user_id: str = Header(...)):
    if shift_id not in shifts:
        raise HTTPException(404, "Shift not found")
    s = shifts[shift_id]
    s["volunteers"] = [v for v in s["volunteers"] if v["user_id"] != user_id]
    return Response(status_code=204)
