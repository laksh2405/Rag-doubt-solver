# Rag-doubt-solver

Course Doubt Solver (backend)

    docker compose up -d
    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env     # set LLM_MODEL and the matching API key
    uvicorn app.main:app --reload

API docs: http://localhost:8000/docs

Flow: request -> login session -> retrieve (vector + keyword, rerank) -> generate with citations, or escalate to a mentor ticket.

## Frontend and Gemini
Put your key in `.env` as GOOGLE_API_KEY. With the API running, start the UI in a second terminal:

    streamlit run ui.py

Upload notes (PDF, DOCX, TXT, MD) in the sidebar, then ask questions.
Sign up or log in first. Each user sees only their own files and chat history. Sessions last 7 days.
