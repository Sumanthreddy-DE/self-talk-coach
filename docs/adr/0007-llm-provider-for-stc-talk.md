# ADR 0007 – LLM provider for `stc talk`: fail fast at start, decide by preflight data

**Status:** Proposed (provider choice open; fail-fast check accepted)
**Date:** 2026-12-24

`stc talk` and its session report call an LLM on every turn. Through the dlabkeys gateway they failed twice in ways the learner only saw mid-session: 2026-10-05 a 429 ("plan expired") on every call, and empty replies from `space-bunny` and `glm-5-3`. Decision 2026-12-13 (Sumanth): test before deciding, with one short turn per provider; the official DeepSeek API is out.

**Accepted now.** `stc talk` sends one short partner turn (the real system prompt, so a reply must parse as a partner turn) to the main model before the first turn. Main model fails, fallback answers → a `[Hinweis]` line and the fallback serves both slots, so no turn waits for a dead main model's timeout. Both fail → exit 1 with the reasons. `stc preflight` runs the same probe for every gateway model and, with `ANTHROPIC_API_KEY`, for the Claude API (official Anthropic SDK), and prints status, seconds and reply. `STC_LLM_PROVIDER=gateway|claude` picks who serves the partner and the report, so the provider choice below is one `.env` line.

**Data, 2026-12-24 10:16 CET** (`stc preflight --runs 3`, 10 gateway models incl. `space-bunny`, `glm-5-3`, `deepseek-v4-pro`, `claude-sonnet-5`, `claude-sonnet-5-5`): all 30 probes `error` — `429 You've used all your weekly credits … reset at 2026-12-26 11:21 UTC`. `space-bunny` is no longer in the gateway's `/models` list (51 models). Claude API: not probed, `ANTHROPIC_API_KEY` is empty in `.env`.

**What the data says so far.** The gateway's failure is not one model: it is the key's shared weekly credit pool, and every model fails together when it runs out. A fallback to another gateway model therefore does not help against the most frequent failure seen (2026-10-05 and 2026-12-24 were both 429s for the whole key). Only a second provider with its own budget does.

**Proposed choice (Sumanth decides after one run).** Claude API as the `stc talk` provider (`STC_LLM_PROVIDER=claude`, Sonnet 5.5 partner, Haiku 5.5 fallback), if `stc preflight` with Sumanth's key shows `ok` replies in about the time `deepseek-v4-pro` took live (the Partner's per-turn timeout is 15 s). Keep the gateway for `stc analyze`, `stc web` and coding agents. Rejected: renewing dlabkeys alone, because the pool ran dry twice (whether this key is shared with the opencode workers that also use dlab models is not verified); a gateway-only fallback, for the reason above. Cost is the open trade-off: the Claude API bills per token on Sumanth's own key.

**To close this ADR:** put the key in `.env`, run `stc preflight --runs 3`, and record the table here; then set `STC_LLM_PROVIDER` and mark the ADR Accepted.
