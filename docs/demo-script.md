# Shramii VoiceOps — 3-Minute Demo Video Script

> **Honest Note**: Video recording is a **manual step**. This workspace does not contain a recorded `.mp4` yet. Follow the exact script and recording instructions below once Docker Compose is running with a fresh demo reset (`POST /api/v1/demo/reset` with `{"confirm": "RESET_DEMO_DATA"}`).

---

## Pre-Recording Setup (1 minute)
1. Start the stack: `docker compose up --build` (wait until `frontend`, `backend`, `postgres`, and `mongodb` report healthy).
2. Open `http://localhost:5173` in a clean 1920×1080 browser window (zoom 100%, bookmarks bar hidden).
3. Verify `/api/v1/health` shows PostgreSQL (`btree_gist` + partial unique index), MongoDB, ChromaDB, and LLM mode (`gemini` or `mock`).
4. Click **Reset Demo Data** (or run `.\scripts\reset_demo.ps1`) so tomorrow's IST schedule starts cleanly at **10 visits, 3 technicians, 12 slots (2 open: `TECH-02` & `TECH-03` `16:00-18:00`), 4 waiting-list entries**.

---

## Timed Script (`0:00` – `3:00`)

| Time | Screen / Route | Exact Actions & Inputs | Voiceover / Key Talking Points |
|---|---|---|---|
| **0:00–0:20** | **Dashboard** (`/`) | Show KPI cards (10 visits, 3 technicians, 12 slots, 4 waiting list), utilization chart, and dependency health strip. | *"Hi, this is Shramii VoiceOps — an intelligent, multi-agent repair scheduling system using LangGraph, LangChain, Gemini, ChromaDB RAG, PostgreSQL, and MongoDB. All customer records and calls are 100% fictional and simulated, and tomorrow's date is dynamically computed in `Asia/Kolkata` IST."* |
| **0:20–0:55** | **Call Simulator** (`/simulator`) | 1. Select **`VIS-001` (Aarav Sharma, EN)** → **Start Call**. Point out exact prompt: *"Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."* → press **DTMF `1`**.<br>2. Select **`VIS-002` (Priya Verma, HI)** → **Start Call** → type `"जी हाँ, कल सुबह 09:00-11:00 बजे फ्रिज की विज़िट कन्फर्म है।"` (or Hinglish) → show extracted `DetailExtraction` JSON. | *"CallingAgent delivers the exact assignment IVR prompt in English, Hindi, or Hinglish. DetailAgent parses multilingual replies into strict Pydantic JSON — unknown fields stay null, never guessed."* |
| **0:55–1:25** | **Call Simulator** (`/simulator`) | 1. Select **`VIS-007` (Kabir Mehta)** → **Start Call** → press **DTMF `1`** (confirmed) → send text `"Actually I won't be home tomorrow."` → highlight `contradiction_detected=true` and status flipped to **`unconfirmed`**.<br>2. Quick-switch to **`VIS-008` (Deepa Reddy)** → send `"Come sometime after lunch, maybe."` → show `preferred_time_slot: null` + clarification prompt. | *"When a customer confirms and then contradicts themselves, our guardrail clears the confirmation immediately instead of leaving a stale 'confirmed' booking. Vague phrases like 'after lunch, maybe' stay null and trigger a focused slot clarification."* |
| **1:25–1:55** | **Call Simulator** (`/simulator`) → **Human Review** (`/human-review`) | 1. Select **`VIS-009` (Siddharth Rao)** → send `"There is a burning smell coming from my RO purifier!"` → show non-DIY safety warning + `urgency=critical` + **`human_review_interrupt`**.<br>2. Open **Knowledge Base** (`/knowledge-base`) or ask `"How much will the repair cost?"` → show **₹249 inspection fee** retrieved from ChromaDB, no fixed repair quote, `escalate_to_human=true`. | *"Safety hazards always take top priority: stop using, unplug only if safe, zero DIY instructions, immediate escalation. For repair-cost questions, RAG retrieves only the ₹249 inspection fee and escalates to a human specialist instead of guessing a repair total."* |
| **1:55–2:20** | **Schedule** (`/schedule`) + **Waiting List** (`/waiting-list`) + **Human Review** (`/human-review`) | 1. Show **`11:00-13:00` is 100% occupied** (3/3 technicians). Try moving a visit into `11:00-13:00` → show conflict/409 protection preserving original booking + alternatives.<br>2. Show **Waiting List** (`/waiting-list`): note cancellation of `VIS-003` makes `WL-001` eligible, **requiring explicit acceptance** before allocation.<br>3. Open **Human Review** (`/human-review`) → resolve one case → show LangGraph thread resumed cleanly via `Command(resume=...)`. | *"PostgreSQL enforces double-booking protection with `btree_gist` exclusion constraints, partial unique index `uq_final_schedule_active_slot`, and `SELECT ... FOR UPDATE`. Resolving a human review case resumes the real paused LangGraph thread."* |
| **2:20–2:40** | **Agent Workflow** (`/workflow`) + **Logs & Observability** (`/logs`) | 1. Briefly show compiled LangGraph topology matching `docs/agent-flow.png`.<br>2. Open **Logs & Observability** (`/logs`) → click **SQL Demo** (`TOMORROW_SCHEDULE_SQL`) and **Mongo Demo** (`agent_decision_logs` human-attention query) + outbox status. | *"Our flow diagram comes directly from the compiled LangGraph graph. PostgreSQL handles ACID scheduling with a transactional outbox feeding MongoDB transcripts, extractions, and decision logs."* |
| **2:40–3:00** | **Test Lab** (`/test-lab`) + **Dashboard** (`/`) | 1. Show **Test Lab** listing all **8 mandatory + 6 bonus cases** running on isolated fixture dates (`is_test_fixture=true`).<br>2. Click **Run All 8 Mandatory** (or show latest live run summary) and close on Dashboard. | *"Finally, the isolated Test Lab verifies all 8 assignment edge cases end-to-end without touching tomorrow's schedule. Full documentation, one-page integration design PDF, and interview guide are in `docs/`. Thank you!"* |

---

## How to Record the Demo Video (Manual Steps)

### Option A — OBS Studio (Recommended for crisp 1080p MP4)
1. Install/open **OBS Studio**.
2. Under **Sources**, click **`+` → Window Capture** (select browser window) or **Display Capture**, plus **Audio Input Capture** (your microphone).
3. Go to **Settings → Video**: Base & Output Resolution `1920x1080`, Common FPS `30`.
4. Go to **Settings → Output → Recording**: Recording Format `mp4` (or `mkv` then **File → Remux Recordings** to `mp4`), Video Bitrate `4500–6000 Kbps`.
5. Click **Start Recording**, follow the timed table above, press **Stop Recording**, and verify audio/text readability before uploading.

### Option B — Windows Game Bar (`Win + G`)
1. Focus your browser window running `http://localhost:5173`.
2. Press **`Win + G`** to open Xbox Game Bar (or **`Win + Alt + R`** to start/stop recording directly).
3. Enable the microphone toggle in the Capture widget if narrating.
4. Recorded `.mp4` files are saved under `C:\Users\<you>\Videos\Captures\`.
5. Rename and verify playback (keep duration ≤ `3:00` and file size upload-friendly).
