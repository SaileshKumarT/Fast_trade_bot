# User decisions on the judge's open questions (2026-11-27)

These answers override the defaults assumed in `07_judge_final_plan.md` §9.

| # | Question | User's answer | Consequence for the plan |
|---|---|---|---|
| Q1 | Can the ~$198 demo balance be topped up or reset? | **Yes, conditionally:** the demo wallet can be reloaded once the balance falls **below $99**. | M10 is no longer ruled out, but capital stays small (about $100–200). Reloads must be journaled as **external deposits, never as PnL**. They must not reset the drawdown and retirement statistics. A reload is a manual, logged operator action that the bot never performs. Sizing stays "1 contract or skip" unless the risk math allows more. |
| Q2 | Is a static-IP machine available? | **No.** | Keep the judge's default: a whitelist/IP failure ends the run safely with exit code 2, and the alert shows the IP the exchange saw. |
| Q3 | May the bot rely on the Windows Time service? | *Not answered.* | Keep the judge's default: measure clock skew and block entries above 2 s. |
| Q4 | May research read Delta's **production public candles** (read-only, no API key)? | **Yes.** | `00_research` uses the production public candles endpoint as the primary history source, with no key and read-only access. Live/demo trading still uses demo URLs only. The production base URL is a separate config value that only the research step reads. |
