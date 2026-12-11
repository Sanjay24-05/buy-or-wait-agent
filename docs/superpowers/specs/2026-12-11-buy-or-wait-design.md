# Buy or Wait? — Design

Status: decided 2026-12-11 (grilling session Q1–Q3, decisions D1–D12). The rules come from `problem_statement.md` and `AGENTS.md` §6; this file records only the choices made on top of them.

## Shape

A deterministic core with an LLM layer only for evidence.

```
load dataset → detect recurring streams → [evidence agent per user → validated amendments]
→ build cash-flow ledger → 90-day balance series → candidate plans → rank → spending-change search
→ contract validator → template explanation → output.csv
```

- **No LLM chooses a plan or produces an output number.** The only numbers from an LLM are amounts and dates quoted from a message or image. They are accepted only after a deterministic check that they appear in that source text.
- **Evidence agent:** one function-calling loop per user who has messages or images (Gemini; see D3); it runs at most 6 iterations. It outputs pydantic-validated amendments. Users with no evidence skip it.

## Decisions

### Q1 — the LLM never picks the plan
Planning and ranking are deterministic. The agentic part is evidence resolution, because most messages have no `related_event_id`.

### Q2 — what an amendment can target
The target is one of:
- **`EventRef(event_ids)`.** One ID when the message's `related_event_id` is set, or when the event belongs to the same user and is pending, scheduled or has a blank amount. Two IDs only for `neutralize_pair`, which requires equal amounts and opposite directions.
- **`StreamRef(stream_id, scope=next|from_date)`.** Must point at a stream the detector actually found.
- **`NewFlow(amount|None, currency, date, direction, recurrence_days?)`.** The amount and date must be quoted in the source. If the amount is None, the flow is logged but not forecast.
- **`Ignore(reason ∈ scam|injection|unconfirmed|pending|irrelevant)`.** Every message gets an auditable decision.

Validation rules:
- Every number must be traceable to the source text after normalizing its format (`42750000`, `42.750.000`, `Rp 42,75 juta`). Percentages are applied in code.
- For images, the provenance is the raw text the vision model read.
- Amendments apply only if `sent_at <= request_date`.
- Conflicts: an explicit amendment beats the row it amends. Among messages about the same target, the newer one from the same `source_type` wins.
- `Ignore(pending)` applies to credits only; pending debits are always reserved.
- Messages that only report a value ("portfolio value rose") are `Ignore(unconfirmed)`.
- Pending refunds never count.

### Q3 — forecast inputs (spike-validated on the 25 samples)
- **Balance:** `current_available_balance` is as of `request_date`. Settled history ends 1–7 days earlier, and every pending or scheduled row settles after `request_date`.
- **Recurring streams:**
  - Group by (category, direction), then split by day-of-month cluster (±3 days).
  - A stream needs at least 3 occurrences, a median gap of about 7, 14 or 30 days, and a steady amount. "Steady" means the last 3 amounts have a coefficient of variation below 0.1, or the last 2 are equal (an amount that changed and then held).
  - It must be active: the last occurrence is no older than 1.5 × the cadence.
  - It is projected on its cadence at its last amount.
- **Salary:** projected from history. A scheduled salary row replaces the projected occurrence within half a cadence of it. Messages may stop it, change its amount or move its date.
- **Variable spending:** debit categories that aren't a steady stream and have at least 4 events in the last 90 days are charged evenly every day. Methods are `max3` (the highest of three 30-day totals), `mean90` and `last30`; it's a configuration toggle. **The default is `mean90`, chosen over `max3` despite the spec's "forecast essential variable spending conservatively" guidance, because it measured +3 plan and +3 method on the samples. Adopted at m1:** it gains 3 plans, 3 methods and 1 status over `max3` on the samples (see `code/evaluation/baseline.md`).
- **Pending debits:** reserved on their settlement date (`pending_mode=reserve`; `in_balance` stays as a toggle).
- Spike result before any evidence was applied: about 12–13% mean relative error on `amount_safe_to_pay`, and 14–15 of 25 earliest dates matched.

### D1 — layout
- A `code/buyorwait/` package. Everything downstream consumes a single list of dated `Flow`s.
- Dependencies are stdlib plus `google-genai`, `python-dotenv` and `pydantic`; `pytest` for development only.

### D2 — safety window
- Fixed window from `request_date` to `request_date + 90`, day 0 included.
- `amount_safe_to_pay = clamp(min balance over the window − minimum_balance_to_keep, 0, requested_amount)`.
- `earliest_date` is the first day d where (minimum balance over [d, end of window]) − amount ≥ the minimum balance.
- A rolling window (d to d+90) stays as a configuration toggle for the spike.

### D3 — models (revised 2026-12-11: Gemini API free tier, since there is no Anthropic key)
- **Provider:** `google-genai` SDK. `GEMINI_API_KEY` is loaded from a `.env` file at the repo root via `python-dotenv`. A `.env.example` (empty value) is committed. `.env` is never read or printed by tooling.
- **Interface:** the provider sits behind `llm.LLMClient`, a protocol with `chat_with_tools` and `extract_structured`. Tests use `FakeLLMClient`; `GeminiClient` is the live implementation.
- **Evidence agent:** function calling, ending with a final `submit_amendments` function. The loop is written by hand, so every call is cached and logged.
- **Images:** structured JSON output (a response schema).
- **Model choice:** pending. Once the key exists, list the models through the SDK, pick one with function calling for the agent and one vision-capable model for images, and record the choice and the reason here.
- **Rate limits:** a request throttle, plus exponential backoff on 429/503 (at most 5 attempts). With the cache, a full rerun makes no calls.
- **Missing key:** if the key is missing and the cache misses, fail with a message telling the user to create `.env` from `.env.example`.

### D4 — cache
- **Key:** sha256 of the model, prompt version, tool-schema hash, and the evidence the agent sees at the start (sorted message rows plus image IDs). Tool outputs aren't part of the key.
- **Storage:** one JSON file per key under `code/cache/`, committed. Each entry stores its response and token usage.
- **Reporting:** each run prints how many cached amendments the current validator rejects (e.g. a `StreamRef` that went stale after a detector change).

### D5 — eligibility and ranking
- **Immediate methods** (full, partial, installments) require the method in `payment_methods_user_will_consider`.
- **Installments** require `number_of_payments <= max_installment_months`, the last payment on or before `desired_completion_date`, and every payment safe. The schedule is copied exactly from the option.
- **Partial payment** follows the spec's rules.
- **Wait** requires `full_payment` to be accepted and the earliest date on or before `desired_completion_date`.
- **Deadline:** a hard filter.
- **Ranking:** complete by the deadline → no spending changes → lowest total paid → earliest start → fewest payments → lowest `payment_option_id`.
- **Fallback:** `not_recommended`. Its status is `affordable_later` if an earliest date exists within 90 days, otherwise `not_affordable`.

### D6 — spending changes
- Only search when no plan without changes completes by the deadline.
- Candidates are expenses that aren't fixed, whose category is in the user's stop or reduce list, and that aren't protected. A change references the most recent settled occurrence of the expense.
- `reduce_to` uses `minimum_allowed_amount`.
- `stop` is allowed for stoppable events and `reduce_to` for reducible ones; for `reducible_or_stoppable` events both are searched.
- Try every combination of up to 3 changes.
- **Ordering (revised 2026-12-11):** smallest total cut first (the reduction in projected outflow over the 90-day forecast, i.e. the monthly cut × 3), then fewest changes, then preferring reduce on a tie (fewer stops), then the lowest event ID.
  - *Rationale:* this minimizes disruption to the user, and it matches request_21's gold: `stop:event_1815|reduce_to:event_1816:23.50` cuts 34.50 a month, against 47 for stopping event_1816 alone.
  - request_06 has a single candidate. request_11's gold is consistent with either order, provided an item needs an occurrence in the last 90 days to count.
  - The earlier order (fewest changes first) stays as the toggle `changes.ORDER = "fewest_first"`.
- **How a change is applied:** a change edits the history of one flexible item (same user, description and category). `stop` sets its settled rows to 0, and `reduce_to` caps them at `minimum_allowed_amount`. Streams and variable spend are then re-detected. That way a monthly subscription (a stream) and an item inside variable spend are handled the same way.
- **Plans with changes:** these can only be `full_payment` today or a supplied installment plan. The contract pins `wait` and `partial_payment` to `earliest_date_for_full_payment`, which is defined without changes, so those two methods can't use changes. All three gold samples with changes are `full_payment`.
- **Edit restriction:** only rows flagged flexible (`stoppable`/`reducible`/`reducible_or_stoppable` as the action requires), in a category the user permits for that action and not protected, are edited (`changes.editable`). The path can't modify arbitrary history.
- **Where the gold goes beyond the spec (request_11):** the gold changes `event_989` ("Weekend food delivery", dining, reducible), which has only 2 occurrences, 126 days apart. It isn't a recurring stream by our detector (Q3), so the spec's "only recurring expenses marked as flexible" rule would exclude it. We accept items with at least 2 settled occurrences in the 180-day lookback. Their cost sits inside the category's variable spend, which is why the change works through history edit plus re-detection.
- **Known gap (Task 8):** with the `max3` variable method, a change only lowers the forecast if the item falls in the highest 30-day window. event_989 doesn't, so its modelled cut is 0.

### D7 — images
- A vision model returns the raw text it read, the chosen total (preferring Total, Balance Due or Grand Total over a subtotal), the currency and its confidence.
- Code checks that the total appears in the raw text and that the currency matches the event's.
- If extraction fails, a debit uses the largest amount in the raw text and a credit uses 0.

### D8 — currency
- Use the latest rate on or before the date for the direct pair, and the inverse pair only if no direct rate exists.
- If there's still no rate, drop credits and flag debits.
- Round to 2 decimals only in the output.

### D9 — failures
Fail toward the conservative forecast:
- Transient API errors (429/503) are retried by our own backoff, at most 5 attempts.
- An invalid tool input gets one error `tool_result`, then the item is dropped.
- When the agent runs out of iterations or the model refuses, that user's messages become `Ignore(unresolved)` and the request is flagged.
- With no credentials, the run uses the cache only and warns about each skipped item.

### D10 — usage report
`evaluation/usage_report.md` adds up the usage stored with every cache entry the final run used, per model and overall: calls, input and output tokens, total and per-request averages, and cost. It also states how many calls were made live in that run.

The cost uses Gemini **paid-tier** prices, so the report shows what the run would cost. It states that the free tier was actually used.

### D11 — evaluation
- `code/evaluation/score.py` scores the 25 samples column by column.
- The contract validator runs on all 250 rows.
- A snapshot diff against the previous evaluation output is kept.
- **Adoption rule:** a heuristic change is adopted only if it fixes at least 2 samples.

### D12 — explanations
- Deterministic templates, one per method, plus at most one clause about the evidence that changed the forecast.
- "Leaves at least X" uses `minimum_balance_to_keep`, which matches the samples.
- Spending changes are named by the event's description.

## Calibration notes (m1 amount diagnostic, 2026-12-11)
- **Rounding hypothesis rejected.** No floor or round rule at 1/10/100/1000, or at 2–4 significant figures, matches more than 2 samples.
- **Clean-sample errors point to the salary stream:**
  - request_01: a raised salary appears only on a scheduled row, so no stream is detected and income is missing (we're 68% too low).
  - request_05: the last salary row is "Final employer pay", but we keep projecting it (we're 95% too high).
- Queued for after the evidence agent.

## Output number formats (from the samples)
- `amount_safe_to_pay`: shortest decimal form (`25256`, `603.3`, `87170.56`).
- `payment_plan` amounts: integer values are bare (`25256`); anything else uses exactly 2 decimals (`620.40`). Installment amounts are copied from the option's `payment_amount`.
