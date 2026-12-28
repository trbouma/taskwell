# 002 — Taskwell in Action

**Live milestone · Two assignments, one working balance**

[Visitor overview](../website/milestone-002.md) · [001 — Funded Agent Harness Architecture](001-funded-agent-harness-architecture.md)

A user gave Taskwell ten Clear Brazil Inference Credits. It planned a weekend
getaway and then drafted a business plan for a neighbourhood coffee shop.
The second assignment stalled on its final answer. Taskwell resumed that
purchase, finished the report and retained one credit.

## From a single run to a working balance

The original barbecue prototype tied an allowance to one assignment. Moving
its change to a new assignment required closing the run, copying a bearer
token and loading it again. In this test, the first assignment started with
a fresh ten-credit allowance. The earlier barbecue balance is outside these
totals.

The user reopened the named balance, selected **New Taskwell** and saved a new
assignment. **Do a Taskwell** required separate approval. The new task inherited the
six credits left by the first task. It started its own plan and conversation.
No token crossed the clipboard between assignments.

## Accounting for the live run

Taskwell used Mistral Small 3.2 through Clear402 and OpenRouter. The quoted
price was one Inference Credit per completed model call.

| Checkpoint | New charges | Available | Locked |
| --- | ---: | ---: | ---: |
| Initial funding | 0 | 10 | 0 |
| Weekend report complete | 4 | 6 | 0 |
| Coffee shop plan and three drafts complete | 4 | 2 | 0 |
| Final answer awaiting confirmation | 0 | 0 | 2 |
| Original purchase resumed and change received | 1 | 1 | 0 |

**Ten funded, nine spent, one remaining.** The last call cost one credit.
The SDK presented the entire two-credit token and held it out of circulation
until it could confirm the result and recover change. The two locked credits
and the two previously available credits were the same funds.

## Why the fifth call stalled

The final synthesis was the fifth purchase of the second assignment.
Taskwell had checkpointed four completed calls. The SDK still had the
original request in its payment phase. Its automatic retries had stopped.

1. A read-only check of Clear402 on Beelink found no matching purchase or
   settlement receipt. Clear Brazil reported the two-credit proof unspent.
   Both checks described that moment. Neither authorized reuse of the token.
2. A separate diagnostic call through OpenRouter reproduced the failure.
   Mistral returned HTTP 200 with `finish_reason=length` at exactly 384
   output tokens. Clear402 requires a complete answer before proceeding to
   payment on this route. The original logs did not retain the stop reason,
   so this replay is evidence of the likely cause. The diagnostic used the
   provider account and consumed no Taskwell credits.
3. The operator raised Beelink’s `CLEAR402_OPENROUTER_MAX_TOKENS` from
   384 to 1,024 and verified the running service. This setting applies to
   OpenRouter calls on that deployment. The one-credit price stayed fixed.
4. Taskwell resumed the saved request under its original purchase ID.
   The final answer matched one settled one-credit receipt on Beelink.
   The local journal showed five completed calls for the second assignment,
   one credit remaining and no pending payment. Both reports were preserved.

This run demonstrated recovery from an incomplete answer before settlement.
The offline suite separately exercises a lost response after settlement and
an interrupted change refresh. A missing response alone cannot distinguish
these cases.

## What persists across assignments

| Scope | State and safeguards |
| --- | --- |
| Named working balance | One encrypted Clear402 SDK budget, a separate local key and an exclusive lock. A pending purchase blocks funding, cash-out and switching tasks on that balance. |
| Assignment | A fresh LangGraph thread, purchase IDs, step count and report. The ten-credit cap applies to each assignment including refills. Starting a new task creates no credits. |
| Purchase | Taskwell checkpoints the messages and purchase ID before calling the SDK. The SDK retains the payment request and recovery state. Resume reuses them. |
| Reports | The first custom report stays in `result.md`. Later reports use `result-2.md`, `result-3.md` and so on. Checkpoints and reports contain plaintext task content. |

## Operating a pending purchase

The console distinguishes a missing answer, pending settlement and an
interrupted mint refresh. It shows available and locked credits separately.
After waits of three and eight seconds, automatic retries stop if confirmation
is still missing. **Drafts** displays saved sections locally, without a model
call. Follow the recovery message for the current phase. A mint refresh has
a limited recovery window. A review warning requires reconciliation.

New custom tasks request a concise final synthesis to reduce truncation risk.
Changing a prompt template leaves a pending request intact. Never rewrite
the journal or reload a locked token to force a retry.

[Run Taskwell and review the recovery steps](https://github.com/trbouma/taskwell#run-the-terminal-console)
