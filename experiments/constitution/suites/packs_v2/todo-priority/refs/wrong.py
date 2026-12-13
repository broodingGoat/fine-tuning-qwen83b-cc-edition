from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel
app = FastAPI()
_t = []
class T(BaseModel):
    title: str
    priority: int
@app.post("/tasks", status_code=201)
def add(t: T):
    if not 1 <= t.priority <= 5:
        return JSONResponse(status_code=400, content={"error": "priority must be 1-5"})
    i = len(_t) + 1; _t.append({"id": i, "title": t.title, "priority": t.priority}); return {"id": i}
@app.get("/tasks")
def lst():
    return sorted(_t, key=lambda x: (-x["priority"], x["id"]))
