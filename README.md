# CivicRelay

> **Turn civic complaints into accountability.**  
> Residents report local issues with a photo. AI routes each one to the right agency. The community can see — in real time — whether problems are actually being fixed.

---

## Why CivicRelay exists

Every city has a gap between what residents report and what actually gets done. A pothole stays unfilled for months. A broken streetlight is ignored. A pile of illegal dumping spreads. The existing tools — council phone lines, email inboxes, legacy 311 portals — have no transparency layer. Residents file a complaint and hear nothing. Agencies receive tickets with no photo, no location context, and no urgency signal. Problems get lost.

CivicRelay closes that gap in three directions:

**For residents** — submit a photo-verified report in under 60 seconds, see it appear on a live map, and get notified when something changes near you.

**For agencies** — receive only the reports relevant to them, pre-triaged by AI with category, urgency, and routing confidence. Work through a structured inbox with before/after photo verification.

**For the community** — a public accountability dashboard showing resolution rates, average response times, overdue backlogs, and neighbourhood heat maps. Not "I submitted a complaint" — "the community can see whether problems are being addressed."

---

## Who benefits

| Stakeholder | How CivicRelay helps |
|---|---|
| **Ordinary residents** | One-tap reporting, no form-filling, no account required. Photo captures evidence. AI explains the routing. |
| **Elderly & less mobile citizens** | Hyperlocal alerts mean they learn about issues near them without having to patrol in person. |
| **Parents & carers** | Safety alerts, playground hazards, and school-zone issues surface immediately and are held for human review before public display. |
| **Local journalists & watchdogs** | Public accountability dashboard provides data-backed evidence of agency performance trends and problem neighbourhoods. |
| **City councillors & ward representatives** | Constituency-level visibility into backlogs and resolution rates — without waiting for quarterly council reports. |
| **Municipal agencies** | Structured, photo-verified, AI-triaged inbox replaces raw email. After-photo verification closes the loop. Audit trail for every decision. |
| **Disability and accessibility advocates** | Broken kerbs, missing tactile paving, and inaccessible ramps are captured and routed to Public Works with photo evidence. |
| **Environmental groups** | Illegal dumping and waste reports are geospatially clustered, making pattern detection and escalation straightforward. |
| **Researchers & urban planners** | Anonymised, categorised report data with timestamps and coordinates enables evidence-based infrastructure planning. |
| **Utility providers** | Power outages and downed lines reach the Electric Utility queue with auto-emergency flagging and bypass routine review. |

---

## Societal impact

### Closing the accountability gap
Municipal accountability has historically required insider access — council reports, FOI requests, or knowing the right officer to call. CivicRelay makes performance data public, real-time, and geographic. Any resident can open the Accountability Dashboard and see which agency is responding fastest, which neighbourhood has the most unresolved issues, and how resolution rates have changed over the past 12 weeks.

### Reducing inequality in service delivery
Research consistently shows that affluent neighbourhoods receive faster responses to civic complaints than lower-income areas — partly because wealthier residents know the right channels, and partly because complaints without photo evidence are easier to dismiss. CivicRelay's photo-first, AI-routed approach creates a uniform, evidence-backed record for every issue regardless of who filed it or where they live.

### Building trust in local government
When residents can see that their report moved from "New" to "In Progress" to "Resolved" — and can verify the resolution with an after-photo — trust in local government increases. Conversely, when reports sit overdue, the accountability dashboard makes that visible and creates legitimate public pressure to act.

### Protecting vulnerable people
Safety reports are held for human review before appearing publicly, preventing the accidental exposure of sensitive locations. Face and licence plate blurring removes identifying information from photos automatically. Emergency keywords trigger an immediate call-911 prompt before the form is even submitted.

### Evidence over anecdote
Councils currently debate civic issues based on anecdote. CivicRelay produces a structured, categorised, timestamped, geolocated dataset. Over months this becomes an objective record of infrastructure decay, service responsiveness, and neighbourhood-level need — the kind of data that justifies budget allocations, planning decisions, and policy interventions.

---

## Quick start

```bash
# Backend
cd backend
.venv/bin/uvicorn app.main:app --reload
# → http://localhost:8000  (Swagger at /docs)

# Frontend
cd frontend
npm run dev
# → http://localhost:5173

# Both together
./start.sh
```

### Environment variables

| Variable | Default | Description |
|---|---|---|
| `ALLOWED_ORIGINS` | `http://localhost:5173` | Comma-separated CORS origins for production |
| `JWT_SECRET_KEY` | `CHANGE_ME_IN_PRODUCTION` | HS256 signing key — **must change** |
| `JWT_EXPIRE_MINUTES` | `480` | Token lifetime (8 hours) |
| `WATSONX_URL` | `https://us-south.ml.cloud.ibm.com` | watsonx.ai regional endpoint |
| `WATSONX_API_KEY` | — | IBM Cloud API key (enables Granite AI triage) |
| `WATSONX_PROJECT_ID` | — | watsonx project ID |
| `GRANITE_MODEL` | `ibm/granite-3-3-8b-instruct` | Text triage model |
| `GRANITE_VISION_MODEL` | `ibm/granite-vision-3-2-2b` | Photo triage + before/after check |
| `GRANITE_GUARDIAN_ENABLED` | `true` | Screen report text with Granite Guardian; flagged reports are held for review |

Put these in `backend/.env` (copy `backend/.env.example`); real environment variables take precedence.
| `OLLAMA_URL` | `http://localhost:11434` | Local Ollama fallback |
| `RATE_LIMIT_MAX` | `10` | Max reports per IP per hour |
| `UPLOAD_DIR` | `uploads/` | Photo storage directory |

---

## City policy grounding (Docling)

Routing and response targets come from the city's own service-standards document.
[Docling](https://www.docling.ai/) converts the document into structured rules (section, issue, agency,
response target, keywords); every triaged report then cites its rule, e.g.
*§3.1 Potholes and carriageway defects — respond within 120 h*. The same targets drive the
overdue/SLA figures on the Accountability and Impact dashboards, and the matching rules are given to
Granite as context when it classifies a report.

```bash
cd backend
.venv/bin/pip install docling reportlab                 # ingestion only; the API doesn't need them
.venv/bin/python policies/make_demo_policy_pdf.py       # regenerate the sample PDF (optional)
.venv/bin/python policies/ingest_policies.py            # PDF/DOCX/HTML in policies/ → policy_index.json
```

`policies/demo_city_service_standards.pdf` is a **fictional** sample. Drop a real city's published
standards into `backend/policies/` and re-run the ingest script to use them.

## Seed demo data

```bash
cd backend
.venv/bin/python3.12 seed_data.py --reset   # 54 reports + demo agency logins (password: civic-demo)
```

## Run tests

```bash
cd backend
.venv/bin/python3.12 -m pytest tests/ -v     # 16 tests
```

## Evaluate triage accuracy

```bash
cd backend
.venv/bin/python3.12 eval_triage.py                # 60-sample keyword baseline
.venv/bin/python3.12 eval_triage.py --confusion    # confusion matrix + macro F1
.venv/bin/python3.12 eval_triage.py --compare      # keyword vs AI model
.venv/bin/python3.12 eval_triage.py --model-only   # AI model only
```

---

## Architecture

```
┌──────────────────────┐   HTTP/JSON   ┌──────────────────────────────────────────┐
│ React + TypeScript   │ ◄───────────► │ FastAPI + SQLAlchemy · SQLite (→ Postgres)│
│ Vite · Leaflet       │               │                                          │
│ react-leaflet-cluster│               │  Triage pipeline                         │
└──────────────────────┘               │   1. Keyword emergency rules (911 first) │
                                       │   2. IBM Granite on watsonx.ai           │
                                       │      · granite-3-3-8b-instruct (text)    │
                                       │      · granite-vision-3-2-2b (photos)    │
                                       │      · Ollama local → keyword fallback   │
                                       │   3. Granite Guardian screens text       │
                                       │   4. Policy rule match → citation + SLA  │
                                       └───────────────────▲──────────────────────┘
                                                           │ policy_index.json
                                       ┌───────────────────┴──────────────────────┐
                                       │ Docling (offline ingest)                 │
                                       │ city service-standards PDF/DOCX/HTML     │
                                       │ → section, issue, agency, target hours   │
                                       └──────────────────────────────────────────┘
```

## Feature map

| # | Feature |
|---|---|
| 1 | FastAPI + SQLite backend · React + TypeScript frontend |
| 2 | Mobile-first report form: camera capture, geolocation, pin-drop map |
| 3 | AI triage: IBM Granite on watsonx.ai (Ollama local option) with keyword-rule fallback; keyword baseline scores 100% on the 60-sample labelled set — run `eval_triage.py --compare` for model results |
| 4 | **Granite Vision**: photo-aware triage and before/after repair check |
| 5 | **Granite Guardian**: screens report text for harmful or identifying content; flagged reports are held for human review |
| 6 | **Policy-grounded routing (Docling)**: city service standards → structured rules; every report cites its policy section and gets that section's response target |
| 7 | Emergency detection: keyword rules + AI, call-911 overlay, safety reports held for review |
| 8 | Agency dashboard with sign-in: per-agency inbox, status workflow, held-for-review queue, before/after photos |
| 9 | Duplicate merging: same category + 50 m + text similarity → supporter count |
| 10 | Area alerts: anonymous subscribe, fanout on review, mark-seen |
| 11 | After-photo verification: AI comparison, reporter dispute flow, community verification |
| 12 | Privacy: EXIF stripping, face/plate blurring (OpenCV optional) |
| 13 | Evaluation script: 60 samples, confusion matrix, macro F1, `--compare` / `--model-only` |
| 14 | JWT authentication: `agency_staff` / `dispatcher` / `admin` RBAC |
| 15 | CORS allowlist (env-driven), location fuzzing ±100 m for public callers |
| 16 | Pagination + geospatial bbox filter on `GET /reports` |
| 17 | Magic-byte file validation · rate limiting (10 reports/hour/IP) |
| 18 | Audit log: every triage, review, status change, dispute, support — with actor username |
| 19 | AI priority scoring: urgency, community support, overdue pressure against the policy target, accessibility, recurrence |
| 20 | **Public Accountability Dashboard**: resolution rate, response time, SLA compliance, overdue backlog, agency trends, neighbourhood heat map |
| 21 | **Civic Impact Dashboard**: open vs resolved, priority distribution, per-agency performance, trends, community verification |

## Demo accounts

Created by `seed_data.py` for local demos (password `civic-demo` for all). Sign in on the Agency Dashboard.

| Username | Role | Sees |
|---|---|---|
| `dispatcher` | dispatcher | All inboxes + Held for Review queue |
| `admin` | admin | Everything |
| `waste_staff` | agency_staff | Waste Disposal inbox |
| `works_staff` | agency_staff | Public Works inbox |
| `utility_staff` | agency_staff | Electric Utility inbox |
| `police_staff` | agency_staff | Police inbox |

## Built with

- **IBM Bob** — primary development tool
- **IBM Granite** on watsonx.ai — triage (Granite 3.3 Instruct), photos (Granite Vision), content screening (Granite Guardian)
- **Docling** — turns city policy documents into structured routing rules
- Claude Code — demo seed data and bug fixes
- FastAPI, SQLAlchemy, React, Vite, Leaflet / OpenStreetMap

---

*Built for the IBM AI Builders Challenge — North America (AI for Good).*
