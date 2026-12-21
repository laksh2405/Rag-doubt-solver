import os
from urllib.parse import quote
import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()
API = os.getenv("API_URL", "http://localhost:8000")

def call(method, path, **kwargs):
    token = st.session_state.get("token")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = requests.request(method, API + path, headers=headers, timeout=300, **kwargs)
        if r.status_code == 401 and token:  # session expired
            st.session_state.clear()
            st.rerun()
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        st.error(e.response.text if e.response is not None else str(e))
        st.stop()

def ask_question(q: str, hint: bool):
    with st.spinner("Thinking..."):
        call("POST", "/chat", json={"question": q, "hint_mode": hint})

def fetch_suggestions(file_name=None, refresh=False):
    params = {}
    if file_name:
        params["file_name"] = file_name
    if refresh:
        params["refresh"] = "true"
    return call("GET", "/suggestions", params=params)

st.title("Course Doubt Solver")

if "token" not in st.session_state:
    mode = st.radio("Account", ["Log in", "Sign up"], horizontal=True)
    with st.form("auth"):
        username = st.text_input("Username")
        password = st.text_input("Password (8+ characters)", type="password")
        if st.form_submit_button(mode):
            path = "/login" if mode == "Log in" else "/signup"
            out = call("POST", path, json={"username": username, "password": password})
            st.session_state.update(out)
            st.rerun()
    st.stop()

files_info = call("GET", "/files")["files"]
file_names = [f["name"] for f in files_info]

with st.sidebar:
    st.caption(f"Signed in as **{st.session_state['username']}**")
    if st.button("Log out"):
        call("POST", "/logout")
        st.session_state.clear()
        st.rerun()
    st.header("Add notes")
    uploaded_files = st.file_uploader(
        "Notes", type=["pdf", "docx", "txt", "md"], accept_multiple_files=True
    )
    if st.button("Upload and index") and uploaded_files:
        for f in uploaded_files:
            with st.spinner(f"Indexing {f.name} and framing demo questions..."):
                out = call("POST", "/upload", files={"file": (f.name, f.getvalue())})
            st.session_state["last_uploaded"] = {"name": out["file"], "chunks": out["chunks"]}
            st.session_state["active_file"] = out["file"]
            st.session_state["suggestions"] = {
                "files": [out["file"]],
                "active_file": out["file"],
                "questions": out.get("questions", []),
            }
        st.rerun()

    hint = st.toggle("Hint mode")

    st.divider()
    st.subheader(f"Uploaded material ({len(files_info)})")
    if not files_info:
        st.caption("No files uploaded yet.")
    else:
        for idx, item in enumerate(files_info):
            col1, col2 = st.columns([4, 1])
            col1.markdown(f"**{item['name']}**  \n_{item['chunks']} chunk(s)_")
            if col2.button("🗑️", key=f"del_{idx}_{item['name']}", help=f"Remove {item['name']} from memory"):
                call("DELETE", f"/files/{quote(item['name'], safe='')}")
                st.session_state["last_removed"] = item["name"]
                if st.session_state.get("active_file") == item["name"]:
                    st.session_state.pop("active_file", None)
                if st.session_state.get("last_uploaded", {}).get("name") == item["name"]:
                    st.session_state.pop("last_uploaded", None)
                st.session_state.pop("suggestions", None)
                st.rerun()

if last_up := st.session_state.pop("last_uploaded", None):
    st.success(f"Uploaded and indexed **{last_up['name']}** ({last_up['chunks']} chunks). Demo questions below are generated from it!")
if last_rm := st.session_state.pop("last_removed", None):
    st.info(f"Removed **{last_rm}** from memory.")

active_file = st.session_state.get("active_file")
if active_file not in file_names:
    active_file = file_names[0] if file_names else None
    st.session_state["active_file"] = active_file

sugg = st.session_state.get("suggestions") or {}
if active_file and (sugg.get("active_file") != active_file or not sugg.get("questions")):
    with st.spinner(f"Framing demo questions from {active_file}..."):
        st.session_state["suggestions"] = fetch_suggestions(file_name=active_file)
    sugg = st.session_state["suggestions"]

sample_questions = sugg.get("questions") or []

if active_file:
    head_col, btn_col = st.columns([4, 1])
    head_col.markdown(f"**Try asking about `{active_file}`:**")
    if btn_col.button("🔄 New questions", use_container_width=True):
        with st.spinner(f"Generating fresh questions from {active_file}..."):
            st.session_state["suggestions"] = fetch_suggestions(file_name=active_file, refresh=True)
        st.rerun()

    if sample_questions:
        cols = st.columns(2)
        for i, sq in enumerate(sample_questions):
            if cols[i % 2].button(sq, key=f"sugg_{i}", use_container_width=True):
                ask_question(sq, hint)
                st.rerun()

for msg in call("GET", "/history")["messages"]:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["sources"]:
            st.caption("Sources: " + ", ".join(f"[{x['n']}] {x['lesson']}" for x in msg["sources"]))
        if msg["ticket_id"]:
            st.info(f"Sent to mentor — Ticket #{msg['ticket_id']}")
        elif msg["can_escalate"]:
            if st.button("Send to Mentor", key=f"escalate_{msg['id']}"):
                call("POST", "/escalate", json={"message_id": msg["id"]})
                st.rerun()

if q := st.chat_input("Ask a doubt or type 'summarize this pdf'"):
    ask_question(q, hint)
    st.rerun()
