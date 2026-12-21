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

## Free deployment (Render + Neon)

The `render.yaml` Blueprint creates separate free web services for the API and Streamlit UI. Use Neon for PostgreSQL so the database does not expire with Render's free Postgres plan.

1. Create a Neon free project and copy its PostgreSQL connection string.
2. Create a Gemini API key in Google AI Studio.
3. In Render, create a Blueprint from this repository and select `render.yaml`. Enter the Neon connection string as `DATABASE_URL` and the Gemini key as `GOOGLE_API_KEY` when prompted. Do not add a payment method if you want to avoid charges.
4. After both services deploy, copy the API service's public `onrender.com` URL. In the UI service's Environment settings, replace `API_URL` (initially `http://localhost:8000`) with that URL, then save and redeploy.
5. Open the UI service URL and test signup, upload, and chat.

Free Render web services sleep after 15 minutes without traffic and can take about a minute to wake. They have 512 MB RAM, so loading the embedding and reranking models may exceed the free service's memory. Neon Free has usage and storage limits; monitor both services' dashboards.
