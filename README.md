# Smarter Candidate Detail Checks for the HR Interview

A small FastAPI application that checks saved candidate details before starting an HR interview. The browser demo starts with the sample Rahul Kumar record from the assessment and supports new fictional candidates for live testing. No paid APIs or API keys are needed.

## Run locally (Windows)

Install Python 3.10 or newer. Open PowerShell or Command Prompt in this folder.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 in your browser. API documentation: http://127.0.0.1:8000/docs.

On macOS/Linux, use `python3 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt` and `.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8000`.

## Example interview

| Field | Saved value | Initial status | Action |
|---|---|---|---|
| Name | Rahul Kumar | Valid | Skip |
| Email | hiii | Invalid | Ask for corrected email |
| Phone | 98765432101 | Invalid | Ask for corrected phone |
| Address | Kochi | Incomplete | Ask for more detail |

For the demo, enter `rahul@example.com`, `9847012345`, and `Rose Villa, Kochi, Kerala 682001` when asked. These are illustrative values, not verified contact details. Click **Confirm and save** after each answer. The pending count drops from three to zero, and the first normal HR interview question appears automatically. Try entering `hiii` again to see an invalid answer rejected, or `rahul@gmial.com` to see an uncertain answer requiring confirmation.

## Demonstrate different candidates (v1.1)

Click **+ New Candidate** at the top. Select a sample scenario, or use **Custom candidate** and type any fictional saved details. You may edit any preset before clicking **Start validation**. Empty fields are allowed on purpose so the interview can request missing information.

| Scenario | Expected result |
|---|---|
| Rahul Kumar — original assessment | Three pending questions: email, phone, address |
| All details valid | No pending questions; immediately shows the HR interview question |
| Missing email and phone | Two pending questions; requests only those fields |
| Uncertain email domain | Asks for explicit confirmation of the email |
| Custom candidate | Validates whatever fictional values you enter |

Every new candidate has a separate record, session token and correction history. Existing records are not overwritten. The active candidate resumes on refresh; starting another candidate switches the current browser session. This prototype does not provide a candidate-management list or a way to reopen previous records from the UI. The original example can be started again with the Rahul Kumar preset, without deleting any database. Use fictional data only.

A new private browser session starts a separate synthetic record. (Close all Incognito windows before reopening if you want a new session.)

## Design

```
Session-bound candidate lookup (SQLite)
    -> Field validation
    -> Pending questions in field order
    -> Validate candidate answer
       -> invalid/missing/incomplete: ask again
       -> valid/uncertain: preview proposed value
    -> Explicit candidate confirmation
    -> Save candidate + audit entry in one transaction
    -> Recalculate pending questions
    -> HR interview handoff when no questions remain
```

- `validation.py`: standalone field-specific rules and question generation.
- `app.py`: API, isolated demo sessions, SQLite persistence, confirmation and audit.
- `static/`: small browser interface, no frontend build step.
- `tests/test_candidate.py`: validation and API regression tests.

Each check returns a status, reason and normalized value. Valid fields are never included in the question queue. Empty or placeholder values are missing; unsupported syntax is invalid; clearly partial addresses are incomplete; ambiguous data is uncertain. A candidate may explicitly confirm an uncertain value, and the confirmation is tied to that exact normalized value. Invalid answers cannot be confirmed. Email domain case and phone formatting are normalized; the system never invents a missing value or silently corrects a typo. Existing valid values are left unchanged.

Fixed rules are sufficient for the supplied example. The address check is a conservative heuristic rather than a geocoding or address verification service. No LLM is used: this keeps checks reproducible, avoids sending personal information to a third-party model, and needs no credentials. In a larger implementation, an approved contextual evaluator could return an uncertainty signal without independently writing candidate records.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/start` | Start or resume a synthetic candidate session |
| POST | `/api/new-candidate` | Create and switch to a synthetic candidate with supplied saved details |
| GET | `/api/state` | Retrieve current checks, next question and audit history |
| POST | `/api/propose` | Validate a response and create a confirmation proposal |
| POST | `/api/confirm` | Explicitly accept or reject a proposal |

Example proposal body: `{"field":"email","value":"rahul@example.com"}`. Confirmation body: `{"proposal_id":"<returned ID>","confirmed":true}`.

Candidate creation stores the initial synthetic details; subsequent corrections occur only after confirmation. The candidate update and audit insert commit together. One-use, session-bound proposals and version checks guard against stale or foreign confirmations. The audit records field, previous value, new value, event and UTC timestamp. A confirmation of an unchanged uncertain value is also logged.

## Tests

Windows: `.venv\Scripts\python.exe -m pytest -q`

macOS/Linux: `.venv/bin/python -m pytest -q`

The 29 tests cover new custom candidates, all-valid/missing/uncertain scenarios, safe candidate switching, and the five statuses, common format problems, the example interview, skipped fields, rejected answers, confirmation, cancellation, repeat proposals, audit persistence during the session and isolation across sessions.

## Assumptions and production considerations

This is a local prototype, not a deployed HR system. The assessment did not supply a real candidate database, authentication service, country coverage or an existing interview engine. The demo therefore uses SQLite and synthetic records, assumes Indian mobile numbers and Indian PIN codes, supports common ASCII email syntax, and demonstrates the transition to HR with a first interview question only. A valid format is not proof that an email is deliverable, that a number is owned by the candidate, or that an address is genuine/current. Some legitimate formats may need confirmation or broader validation rules.

Before production deployment, integrate the organization's authenticated candidate lookup (e.g., an authorized interview ID mapped server-side to the candidate), enforce permissions on records and audit logs, use HTTPS and secure/expiring session cookies, add explicit CSRF protection and rate limits, implement PII encryption/retention controls, and connect the existing HR interview engine. The local demo intentionally shows its own audit history for assessment purposes; a production candidate view should expose only what is needed. Do not use this prototype with real candidate data without those controls.
