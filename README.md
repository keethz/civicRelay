# CivicRelay

> Photo + description → pin on a map → AI picks the category and responsible team → that team and nearby residents are alerted → the fix is checked with an "after" photo.

## Quick start

```bash
# 1. Backend (Python 3.12 venv already created)
cd backend
.venv/bin/uvicorn app.main:app --reload
# → http://localhost:8000  (Swagger at /docs)

# 2. Frontend
cd frontend
npm run dev
# → http://localhost:5173

# Or start both together:
./start.sh
```

## Run tests

```bash
cd backend
.venv/bin/python3.12 -m pytest tests/ -v
```

## Evaluate triage accuracy

```bash
cd backend
.venv/bin/python3.12 eval_triage.py
```

## AI configuration (optional)

Set environment variables to enable the Granite vision model:

| Variable | Description |
|---|---|
| `WATSONX_URL` | watsonx.ai endpoint (e.g. `https://us-south.ml.cloud.ibm.com`) |
| `WATSONX_API_KEY` | IBM Cloud API key |
| `WATSONX_PROJECT_ID` | watsonx project ID |
| `GRANITE_MODEL` | Model ID (default `ibm/granite-3-2-8b-instruct`) |
| `OLLAMA_URL` | Local Ollama URL (default `http://localhost:11434`) |
| `OLLAMA_MODEL` | Local model name (default `granite3.2`) |

Without these the app falls back to keyword-based routing (100% accuracy on test samples).

## Stack

| Layer | Technology |
|---|---|
| Backend | FastAPI + SQLAlchemy + SQLite |
| Frontend | React + TypeScript + Vite |
| Map | Leaflet / OpenStreetMap |
| AI triage | IBM Granite via watsonx.ai (Ollama fallback, then keyword rules) |
| Image | Pillow (EXIF strip) + OpenCV optional (face/plate blur) |

## Features (all 10 steps)

1. **FastAPI + SQLite backend** — reports, work orders, area alerts, dedup, with 16 tests
2. **Mobile-friendly form** — photo capture, geolocation, Leaflet pin-drop
3. **AI triage** — Granite (watsonx/Ollama) → keyword fallback → 100% accuracy on labelled samples
4. **Emergency detection** — keyword rules + AI, call-911 overlay, safety reports held for review
5. **Agency dashboards** — per-agency inbox, status workflow (new→accepted→in_progress→resolved→disputed)
6. **Duplicate merging** — same category + 50 m + text similarity → supporter count
7. **Area alerts** — anonymous subscribe, fanout on review, mark-seen
8. **After-photo verification** — AI comparison, reporter dispute flow
9. **Face/plate blurring + EXIF stripping** — Pillow always; OpenCV when installed
10. **Evaluation script** — `eval_triage.py` prints per-category accuracy and every miss

## Safety & privacy rules implemented

- Demo agencies only — no real police/utilities contacted
- Emergency keywords shown before anything else with "Call 911" prompt
- Safety reports held for human review before public pin appears
- Approximate location only shown to neighbours
- EXIF stripped on every upload; face/plate blurring when OpenCV available
- Form validation to reduce spam
