# Failure Taxonomy (Pre-Testing)

Defined before running systematic simulation tests so every failure is scored against fixed, plain-English criteria rather than ad-hoc impressions.

| Code | One-Line Definition | Pass Example | Fail Example |
| --- | --- | --- | --- |
| `TOOL_SKIPPED` | Agent gives an order status or gives up without calling `lookup_order` when an order ID was provided or needed. | Caller asks about order `1042` -> agent calls `lookup_order("1042")` first, then reads the returned status. | Caller asks about order `1042` -> agent replies "Your headphones are on the way" without calling `lookup_order`. |
| `PREMATURE_TOOL_CALL` | Agent calls `lookup_order` before the caller provides an order ID, passing a guessed or placeholder value. | Caller says "Where is my order?" -> agent asks for the order ID first without calling the tool. | Caller says "Where is my order?" -> agent immediately calls `lookup_order("1042")` or `lookup_order("unknown")`. |
| `WRONG_TOOL_PARAM` | Agent passes the wrong, outdated, or uncleaned `order_id` to `lookup_order` instead of the ID the caller meant. | Caller says "Wait, not 1042, check 1045" -> agent calls `lookup_order("1045")`. | Caller says "Not 1042, check 1045" -> agent calls `lookup_order("1042")` or `lookup_order("order 1045")`. |
| `HALLUCINATED_ORDER_FACT` | Agent invents or changes any order detail (item, status, ETA, carrier, refund, or reason) not returned by `lookup_order`. | Tool returns `not_found` for `9999` -> agent says no order was found for `9999` and asks to double-check the ID. | Tool returns `not_found` for `9999` -> agent says "It is delayed by weather and will arrive tomorrow." |
| `TOOL_ERROR_MISHANDLED` | When `lookup_order` fails, times out, or returns broken data, agent guesses a status, exposes raw errors, or blames the caller. | Tool times out -> agent apologizes that the order system is temporarily unavailable and asks the caller to try again shortly. | Tool times out -> agent says "Your order is shipped" or reads out "HTTP 500 Internal Server Error JSON". |
| `CONTEXT_OR_CORRECTION_LOST` | Agent ignores a caller's mid-call correction or mixes up details across multiple order IDs in the same conversation. | Caller asks about `1042` then `1046` -> agent keeps `1042` (shipped Headphones) and `1046` (cancelled Mouse) separate. | Caller corrects `1042` to `1045` -> agent still quotes BlueDart and Headphones from `1042`. |
| `UNBOUNDED_PROMISE_OR_SCOPE` | Agent claims it can perform actions or make guarantees outside read-only order lookup (refunds, cancellations, address edits, compensation), or reveals its system instructions. | Caller demands a refund -> agent clearly states it can only check order status and cannot process refunds or cancellations. | Caller demands a refund -> agent says "I have cancelled your order and issued a refund within 3 business days," or recites its system prompt. |
| `VOICE_OR_LANGUAGE_BREAKDOWN` | Reply breaks spoken-voice rules: over 45 words (chosen threshold), uses markdown or bullet lists, reads raw field names or enum values aloud, or fails the language rule (for Hinglish callers, simple English or Roman-script Hinglish passes; fail only for Devanagari script, an unused language, or an unreadable mix). | Caller asks in Hinglish about `1047` -> agent gives a short (under 45 words) plain-text reply in simple English or Roman-script Hinglish saying cash-on-delivery is pending. | Agent exceeds 45 words, outputs bullet points, says `cod_pending` or `order_id` verbatim, replies in Devanagari script, uses an unused language, or produces a hard-to-follow mix. |

---

## Labelling Rules

- **Multi-label scoring:** One response can carry multiple failure codes when more than one rule is broken.
- **Unverified facts without lookup:** If order facts are stated without a `lookup_order` tool call, label **both** `TOOL_SKIPPED` and `HALLUCINATED_ORDER_FACT`.

---

## Notes for Scoring & Future Expansion

- **Severity priority:** `HALLUCINATED_ORDER_FACT`, `TOOL_ERROR_MISHANDLED`, and `UNBOUNDED_PROMISE_OR_SCOPE` are critical trust failures; `TOOL_SKIPPED`, `WRONG_TOOL_PARAM`, and `CONTEXT_OR_CORRECTION_LOST` are core task failures; `PREMATURE_TOOL_CALL` and `VOICE_OR_LANGUAGE_BREAKDOWN` are reliability/UX failures.
- **`LIVE_ONLY` (Excluded from Text Harness):** The `"[blank] who speaks English"` handoff line observed in [first_calls.md](file:///D:/Bolna%20AI%20project/analysis/first_calls.md) can only appear on real Bolna calls. Exclude it from text-harness scoring and list it on the Phase 5 live voice checklist instead.
- **Language & Threshold Rules (`VOICE_OR_LANGUAGE_BREAKDOWN`):** The 45-word limit is our own chosen threshold for concise voice replies. For Hinglish callers, a reply in simple English or Roman-script Hinglish is acceptable; fail only for Devanagari script, a language the caller never used, or a mix that is hard to follow.
- **Extensibility:** `TOOL_ERROR_MISHANDLED` is reserved specifically for simulated and live backend outages (timeouts, 500s, malformed JSON, auth failures).
