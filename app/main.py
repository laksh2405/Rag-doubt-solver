from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from .auth import authenticate_user, create_session, create_user, delete_session, get_user_by_token
from .db import connect, init_db
from .graph import agent, create_ticket, generate_suggestions
from .loaders import load
from .rag import get_course_chunk_count, ingest, list_course_files, list_course_files_detailed, remove_file

_SUGGESTION_CACHE: dict[tuple[tuple[str, ...], str, int], list[str]] = {}

def bearer(authorization: str = Header(default="")) -> str:
    return authorization.removeprefix("Bearer ").strip()

def current_user(token: str = Depends(bearer)):
    user = get_user_by_token(token)
    if not user:
        raise HTTPException(401, "Please log in")
    return user

@asynccontextmanager
async def lifespan(app):
    init_db()
    yield

app = FastAPI(title="Course Doubt Solver", lifespan=lifespan)

class IngestIn(BaseModel):
    lesson: str
    text: str = Field(min_length=1)

class SignupIn(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,30}$")
    password: str = Field(min_length=8, max_length=128)

class LoginIn(BaseModel):
    username: str
    password: str = Field(max_length=128)

class ChatIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    hint_mode: bool = False

class EscalateIn(BaseModel):
    message_id: int

def session_for(user):
    return {"token": create_session(user["user_pk"]), "username": user["username"]}

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/signup")
def signup(body: SignupIn):
    try:
        user = create_user(body.username, body.password)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return session_for(user)

@app.post("/login")
def login(body: LoginIn):
    user = authenticate_user(body.username, body.password)
    if not user:
        raise HTTPException(401, "Wrong username or password")
    return session_for(user)

@app.post("/logout")
def logout(token: str = Depends(bearer)):
    delete_session(token)
    return {"ok": True}

@app.get("/history")
def history(user=Depends(current_user)):
    with connect() as conn:
        rows = conn.execute(
            """SELECT id, role, content, sources, can_escalate, ticket_id
               FROM chat_messages WHERE user_id=%s ORDER BY id""", (user["id"],)).fetchall()
    keys = ("id", "role", "content", "sources", "can_escalate", "ticket_id")
    return {"messages": [dict(zip(keys, r)) for r in rows]}

@app.post("/ingest")
def ingest_route(body: IngestIn, user=Depends(current_user)):
    _SUGGESTION_CACHE.clear()
    return {"chunks": ingest(user["courses"][0], body.lesson, body.text)}

@app.get("/files")
def list_files(user=Depends(current_user)):
    return {"files": list_course_files_detailed(user["courses"])}

@app.delete("/files/{filename:path}")
def delete_file(filename: str, user=Depends(current_user)):
    course = user["courses"][0]
    deleted = remove_file(course, filename)
    if deleted == 0:
        raise HTTPException(404, f"File '{filename}' not found")
    _SUGGESTION_CACHE.clear()
    return {
        "removed": filename,
        "deleted_chunks": deleted,
        "remaining_files": list_course_files_detailed(user["courses"]),
    }

@app.get("/suggestions")
def suggestions(file_name: str | None = None, refresh: bool = False, user=Depends(current_user)):
    courses = user["courses"]
    files = list_course_files(courses)
    if not files:
        return {"files": [], "active_file": None, "questions": []}
    active_file = file_name if file_name in files else files[0]
    key = (tuple(courses), active_file, get_course_chunk_count(courses))
    if not refresh and key in _SUGGESTION_CACHE:
        return {"files": files, "active_file": active_file, "questions": _SUGGESTION_CACHE[key]}
    questions = generate_suggestions(courses, n=4, file_name=active_file)
    if questions:
        _SUGGESTION_CACHE[key] = questions
    return {"files": files, "active_file": active_file, "questions": questions}

@app.post("/chat")
def chat(body: ChatIn, user=Depends(current_user)):
    out = agent.invoke({"user_id": user["id"], "courses": user["courses"],
                        "question": body.question, "hint_mode": body.hint_mode})
    sources = [{"n": i, "lesson": d["lesson"]} for i, d in enumerate(out.get("docs", []), 1)]
    add = """INSERT INTO chat_messages (user_id, role, content, sources, question, can_escalate)
             VALUES (%s,%s,%s,%s,%s,%s) RETURNING id"""
    with connect() as conn, conn.transaction():
        conn.execute(add, (user["id"], "user", body.question, Jsonb([]), None, False))
        conn.execute(add, (user["id"], "assistant", out["answer"], Jsonb(sources),
                           body.question, bool(out.get("can_escalate"))))
    return {"answer": out["answer"], "sources": sources}

@app.post("/escalate")
def escalate(body: EscalateIn, user=Depends(current_user)):
    with connect() as conn:
        row = conn.execute(
            """SELECT question FROM chat_messages
               WHERE id=%s AND user_id=%s AND can_escalate""", (body.message_id, user["id"])).fetchone()
    if not row:
        raise HTTPException(404, "Nothing to send for this message")
    tid = create_ticket(user["id"], row[0])
    with connect() as conn:
        conn.execute("UPDATE chat_messages SET ticket_id=%s, can_escalate=FALSE WHERE id=%s",
                     (tid, body.message_id))
    return {"ticket_id": tid}

@app.post("/upload")
def upload(file: UploadFile = File(), user=Depends(current_user)):
    try:
        sections = load(file.filename, file.file.read())
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not sections:
        raise HTTPException(400, "No text found. Scanned pages need OCR.")
    course = user["courses"][0]
    remove_file(course, file.filename)
    chunks = sum(ingest(course, n, t) for n, t in sections)
    _SUGGESTION_CACHE.clear()
    questions = generate_suggestions(user["courses"], n=4, file_name=file.filename)
    if questions:
        key = (tuple(user["courses"]), file.filename, get_course_chunk_count(user["courses"]))
        _SUGGESTION_CACHE[key] = questions
    return {"file": file.filename, "chunks": chunks, "active_file": file.filename, "questions": questions}
