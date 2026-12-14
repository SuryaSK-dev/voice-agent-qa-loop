# Voice Agent QA & Prompt Fix Loop

Stress-test an order-status voice agent in text simulation across difficult caller personas before spending live Bolna call credits.
Diagnose tool-use and hallucination failures with a calibrated hybrid scorer, iterate prompt versions (`v1`–`v3`) with regression checks, and validate on real Bolna voice calls.
Document root causes, before/after results, and speech-only failures for voice AI engineering review.

---

## Project Structure

- `backend/` — FastAPI mock order lookup service (`lookup_order`).
- `prompts/` — Versioned agent system prompts (`v1.md`, `v2.md`, `v3.md`, `changelog.md`).
- `harness/` — Local text simulator (caller personas, target agent runner, hybrid scorer).
- `analysis/` — Failure taxonomy, persona test scenarios, measured results, and final report.

## Platform vs. Custom Work

- **Bolna Platform:** Telephony/Web Call streaming, speech-to-text (STT), text-to-speech (TTS), turn-taking, and custom function execution during live calls.
- **Custom Engineering (This Repo):** Mock order backend, adversarial caller simulator, deterministic + LLM hybrid scorer, regression-gated prompt fix loop, and root-cause analysis.

## Current Status

- **Phase 1 (Complete):** Repo scaffolded and FastAPI mock order service implemented.
