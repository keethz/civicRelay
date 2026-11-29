# CivicRelay: build plan for IBM Bob

Photo + description -> pin on a map -> AI picks the category and responsible team -> that team and nearby residents are alerted -> the fix is checked with an "after" photo.

## What makes it different from a basic 311 app
1. AI routes the report from the photo and text; the user does not pick a department.
2. Duplicate reports of one problem merge into one ticket with a supporter count.
3. A ticket closes only after an "after" photo is checked and the reporter can dispute it.
4. Every AI decision shows its reason and confidence. Low confidence goes to a human.

## Routing
| Category | Goes to |
|---|---|
| Waste not collected, dumping | Waste disposal agency |
| Roads, sidewalks, public buildings | Community center / public works |
| Power lines, outages | Electric utility |
| Safety concern | Police (non-emergency) |
| Unsure | Human dispatcher |

## Safety and privacy rules
- Demo agencies are simulated inboxes. Never send to real police or utilities.
- Danger to life or a downed power line: show "Call 911 now" before anything else. Use keyword rules as well as AI.
- Safety reports: no public pin or neighbor alert until a human reviews them. No identifying or accusing people.
- Blur faces and licence plates before publishing, or hold photos for review. Strip EXIF data after reading location.
- Ask before using location. Neighbors see an approximate pin.
- Rate limit reports to reduce spam and false reports.

## Suggested stack
React + Leaflet (OpenStreetMap), FastAPI, SQLite, a vision-capable model (check which Granite vision model your access includes).

## Prompts for Bob, one at a time
Run and test each before the next. Save screenshots of Bob sessions for the submission.

1. "Create a FastAPI + SQLite backend and React frontend for CivicRelay. Reports have photo, description, latitude, longitude, category, agency, status, created time. Add create and list endpoints with tests."
2. "Add a mobile-friendly report form: take or upload a photo, describe the problem, use my location or drop a pin. Show reports on a Leaflet map."
3. "Add a triage service: send photo and description to the model and return JSON with category, urgency, reason, confidence. Validate it. Route by a fixed table in code. Confidence below 0.7 goes to a dispatcher."
4. "Add emergency detection with keyword rules plus the model, showing a call-911 screen. Hold safety reports for human review."
5. "Add a simulated agency dashboard with one inbox per agency and statuses: new, accepted, in progress, resolved, disputed. Create a work order for each routed report."
6. "Merge likely duplicates: same category, within 50 m, similar description. Show a supporter count."
7. "Let users follow an area and get in-app alerts for reviewed reports within a chosen radius."
8. "Require an after photo to resolve. Have the model compare before and after, and let the reporter dispute."
9. "Add face and licence plate blurring and EXIF stripping, with tests."
10. "Write an evaluation script that runs labelled sample reports through triage and prints accuracy per category and every miss."


