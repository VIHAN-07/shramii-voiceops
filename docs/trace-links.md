# Shramii VoiceOps — LangSmith Trace Links

## Configuration (Verified Live — AWS US Region)

- **Project**: `shramii-voiceops`
- **Dashboard**: `https://aws.smith.langchain.com`
- **API Endpoint**: `https://aws.api.smith.langchain.com`
- **Tracing Key Type**: Write-only Tracing Key (`lsv2_tr_...`) stored strictly in gitignored `.env` (never committed).

> **Root Cause Fixed**: The earlier `HTTP 403` errors happened because `.env` pointed at the GCP US endpoint (`https://api.smith.langchain.com`) instead of this account's **AWS US** endpoint (`https://aws.api.smith.langchain.com`). `backend/app/core/observability.py` now derives the matching web UI host (`aws.smith.langchain.com`, `eu.smith.langchain.com`, `apac.smith.langchain.com`, or `smith.langchain.com`) dynamically from `LANGSMITH_ENDPOINT`.

---

## Verified Real Traces (`2026-12-29T16:37Z` UTC)

Both traces below were genuinely executed through the compiled LangGraph `StateGraph` + live **`gemini-3.5-flash-lite`** and flushed cleanly via `wait_for_all_tracers()` + `client.flush()` to `https://aws.api.smith.langchain.com`.

### 1. Successful End-to-End Trace (Live Gemini Confirmation)

- **Run Name**: `shramii_success_03_gemini_detail_confirm`
- **Run ID (UUID)**: `436929c7-7ead-4e6a-bf21-fc125c6d5554`
- **Thread ID**: `ls-success-3e711660`
- **Timestamp (UTC)**: `2026-12-29T16:37:12Z`
- **Sibling Thread Runs**:
  - `shramii_success_01_start_call`: `f2a7c42b-518a-40d8-bc20-f7ca12b7bc1e` (`awaiting_input`)
  - `shramii_success_02_dtmf_confirm`: `63a00bb4-d8a2-4233-b61f-1e511c3ebd6e` (`confirmed`)
- **Outcome**: `status = confirmed`, `decision_reason = "Visit confirmed and original technician slot retained."`
- **Live Gemini Structured Extraction**: `washing_machine`, `motor makes a rattling noise`, `near Hanuman Mandir`, `preferred_date = 2026-12-30`, `preferred_time_slot = 09:00-11:00`, `confidence = 1.0`, `explicit_facts` vs `inferred_fields: ["preferred_date"]`.
- **Dashboard Lookup**: Open `https://aws.smith.langchain.com` → **Workspace 1** → project **`shramii-voiceops`** → search `436929c7-7ead-4e6a-bf21-fc125c6d5554` (or `shramii_success_03_gemini_detail_confirm`).
- **Public Share URL**: *Pending manual click* (**Share → Copy Public Link** in the LangSmith UI — the write-only `lsv2_tr_` key intentionally cannot call `PUT /runs/{id}/share`).

### 2. Controlled Failed Trace (Fault Injection in LangChain Extractor)

- **Root-Level Error Run Name**: `shramii_root_controlled_failure_trace`
- **Root-Level Error Run ID (UUID)**: `e4d4c159-38c8-493c-9ee1-51dc38fa3f08` *(shows red ERROR status directly in the project runs table)*
- **Graph-Level Trace Run Name**: `shramii_failure_controlled_llm_fault`
- **Graph-Level Trace Run ID (UUID)**: `4e9bf566-eab1-43e1-8462-bbc87da1ca72` *(contains the failed `gemini_fault_injected_call` child span + graceful fallback escalation to `human_review`)*
- **Thread ID**: `ls-failure-5ec9e9dc`
- **Timestamp (UTC)**: `2026-12-29T16:37:26Z`
- **Recorded Error**: `RuntimeError: Controlled failure injection: simulated Gemini structured-output validation/upstream error for Shramii VoiceOps LangSmith verification.`
- **Dashboard Lookup**: Open `https://aws.smith.langchain.com` → **Workspace 1** → project **`shramii-voiceops`** → filter **Error** or search `e4d4c159-38c8-493c-9ee1-51dc38fa3f08` / `4e9bf566-eab1-43e1-8462-bbc87da1ca72`.
- **Public Share URL**: *Pending manual click* (**Share → Copy Public Link** in the LangSmith UI).

### Earlier Connectivity Probe (for reference)
- `shramii_aws_us_ingestion_probe`: `6a0a66a2-1dfe-4e8f-9828-5f4313925b07` (minimal write-only connectivity check).

---

## Re-Running Verification

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe scripts\verify_langsmith.py --project shramii-voiceops
```

> **Security Note**: Zero API keys, secrets, or real customer details are sent in traces or committed to this file. Never fabricate share URLs — paste the exact public links copied from `aws.smith.langchain.com` above when ready to submit.
