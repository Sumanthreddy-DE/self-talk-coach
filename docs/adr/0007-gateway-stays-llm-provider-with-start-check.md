# ADR 0007 – The gateway stays the LLM provider; `stc talk` checks it before the first turn

**Status:** Accepted
**Date:** 2026-12-26

`stc talk` and `stc report` keep using the OpenAI-compatible gateway; there is no direct Claude API client (Sumanth, 2026-12-26). A factory run on 2026-12-24 had added one as a switch (`STC_LLM_PROVIDER=claude`); it was reverted before merge, because per-token billing on a separate key is not wanted. Reliability comes instead from a start check: before the first turn, `stc talk` sends one partner turn to the partner model, moves to the fallback model for the whole session with a visible `[Hinweis]` line if the partner fails, and stops with the reasons if both fail. `stc preflight` runs the same probe on demand for every configured model plus candidates.

The known limit: when the gateway key's shared weekly credits run out (2026-10-05, 2026-12-24 to 2026-12-26: `429 You've used all your weekly credits`), every gateway model fails at once, so no fallback helps. The start check turns that into one clear message before the learner starts, instead of failures turn by turn.

**Live probe 2026-12-26** (`stc preflight --runs 3`, credits back): `deepseek-v4-pro`, the default partner, answered 3 of 3 times with plain text instead of the JSON partner turn (`format`); `claude-sonnet-5` ok in 1.1–8.5 s; `glm-5-3` ok in 2.6–5.1 s; `space-bunny` is no longer on the plan (400). With the default settings, the start check therefore moves every session to `claude-sonnet-5`; before it, each turn first lost 3–6 s on `deepseek-v4-pro`. Changing the default partner model is a separate decision.

**Default models changed 2026-12-26** (Sumanth): second probe, 3 runs each — `claude-sonnet-5` ok 3/3 in 1.1–4.9 s, `gpt-6-3-astra` ok 3/3 in 2.8–4.1 s, `glm-5-3` ok 2/3 in 2.6–3.3 s (one 15 s timeout). Astra was not clearly better, so the partner is now `claude-sonnet-5` and the fallback `glm-5-3`; `deepseek-v4-pro` stays a preflight candidate only.
