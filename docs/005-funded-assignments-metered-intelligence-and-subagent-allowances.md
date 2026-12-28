# 005 — Funded Assignments, Metered Intelligence and Subagent Allowances

**Live result · Qwen3 Coder generated a Bitcoin Savings Calculator for
2,637 Inference Credits in Standard mode.** The hosted pilot remains
disabled by default on new installations.

Each comparison starts with `GET /info` at each configured Clear402 gateway.
Taskwell reads version 1 of the directory and follows the same-origin
`catalogue` link for each requested service. Missing services are skipped.
An invalid directory prevents comparison for that provider. An invalid
catalogue does not suppress another valid service. Taskwell validates
the advertised credit identity, rate version and limits before displaying
an offer. It combines both token costs and rounds up once to whole credits.
Discovery has no access to payment authorization or recovery journals.

[Visitor overview](../website/milestone-005.md) · [004 — Provider and rate discovery](004-provider-independence-credit-acceptance-and-inference-rate-discovery.md) · [002 — Taskwell in Action](002-taskwell-in-action.md)

## Decision

Let a person approve a deliverable, a source of funds and a maximum
spend. Taskwell should manage the steps, show the cost of each one and
return any unused allowance to the working balance. The same assignment
view should support fixed-price answers, metered inference and, eventually,
work delegated to independently funded subagents.

**Fund the task. Don’t delegate the account.** The operator keeps the
upstream API key. A worker receives only the purchasing power allocated
to its assignment.

## What exists today

Hosted Taskwell accepts prepaid credits, keeps working balances separate
by credit identity and records completed work and pending purchases.
A fixed price lets the planner divide the assignment budget by the price
per call. Hosted fixed-price assignments have a six-credit limit. The local
prototype has its own storage and limits.

Keep those offers, limits and recovery paths intact. Introduce metered
assignments as an explicit choice. Never reinterpret an existing balance,
saved quote or pending fixed-price purchase as a metered one.

## Phase 2 pilot

The [hosted pilot](../deploy/hosted-auth.md#metered-qwen-assignments) buys one
answer through the primary gateway’s Qwen3 Coder route. A plain user message
works on that coding endpoint. No tools run. The cap covers one call and
the whole assignment. The largest token in the selected Inference Credit
balance supplies the tender. Phase 2 initially limited this to 1,000 credits.

### Phase 3B — Larger working balances

Hosted Taskwell stores up to 100 tokens per credit identity without
imposing a separate limit on their total value. A single deposit can
contain up to 100,000 Clear Brazil Inference Credits or 1,000 units for
other credits. QR requests also respect the gateway’s advertised quote
limit. When the combined amount exceeds 1,000, Taskwell stores the new
claim separately. The existing tokens stay available for later payments.

A Qwen call can reserve a single 100,000-credit token. The approved charge
cannot exceed 10,000 credits. Taskwell checks that the gateway can refresh
the largest possible change before sending payment. A 10,000-credit charge
on that token leaves 90,000 credits. If refresh fails, resume the saved
refresh without buying another answer. Fixed-price calls still select only
tokens within their existing limits.

A synthetic integration check with Clear402 used 100 input and 60 output
tokens. Both standard and pass-through settled 160 credits and returned
840 from a 1,000-credit token. Replaying the original purchase returned
the same receipt. Tests also cover a capped pass-through charge, exact
payment, verified cancellation and interrupted change refresh.

## Live Taskwell assignment — Bitcoin Savings Calculator

Hosted Taskwell asked Qwen3 Coder to generate a self-contained HTML
calculator with savings projections and an interactive chart. Clear402
routed one successful call to Qwen through OpenRouter. Taskwell returned
the code as its answer. It did not execute the HTML or run external tools.

An earlier attempt exhausted its 512-token output allowance. Verified
cancellation released the reservation at zero charge. After the output
limit increased to 16,384 tokens, the retry succeeded in **Standard mode**.
Clear402 allowed up to 9,287 output tokens for this prompt after reserving
room for input within the 10,000-credit ceiling. Pass-through was unnecessary.

| Clear402 receipt | Model tokens | Inference Credits |
| --- | ---: | ---: |
| Input | 67 | 67 |
| Output | 2,570 | 2,570 |
| **Total** | **2,637** | **2,637** |

The rate was one Inference Credit per input or output token. The quoted
input allowance determined how long the reply could be. The actual
counts determined the charge.

### Reconciling the saved balance

- **Before the call** Taskwell held 199,120 credits across three payment
  tokens worth 120, 99,000 and 100,000.
- **At payment** Taskwell submitted the 100,000-credit token. The user
  authorized a maximum charge of 10,000. Clear402 charged 2,637 and
  returned **97,363 credits in change**.
- **After refresh** Taskwell stored the replacement token alongside the
  two untouched tokens. The available balance was
  **120 + 99,000 + 97,363 = 196,483 credits**.

The Taskwell report and Clear402 receipt agreed on both usage counts and
the charge. The working balance fell by exactly 2,637 credits, with no
pending reservation. This verifies live accounting for one metered answer.
Multi-step metered budgets and independent subagent allowances still need
separate trials.

## What Goose demonstrated

In a live test, Goose used Qwen3 Coder through OpenRouter in Clear402
pass-through mode to build an Inference Cost Calculator. It started with
38,656 Inference Credits. Six calls consumed 33,037 input tokens and
4,351 output tokens. At one credit per token, the receipts totalled
**37,388 credits**, leaving **1,268**. Goose displayed the balance after
responses and let the user check it with `/balance`.

The first response cost 5,636 credits. Five follow-up calls cost another
31,752, largely because the model kept reading earlier context. A count
of remaining calls would have been a poor guide to the remaining work.
Taskwell should show actual expenditure and the remaining allowance at
each step. The user can leave decisions about context management to the
harness.

See [Clear402 021](https://trbouma.github.io/clear402/milestone-021/) for
the provider’s perspective and [Clear402 022](https://trbouma.github.io/clear402/milestone-022/)
for the proposed distribution of funds. These single-agent trials establish
the payment loop. Multi-agent settlement still needs an end-to-end test.

## One assignment, three limits

Suppose a user has 100,000 Inference Credits and asks for a coffee shop
business plan. They authorize 25,000 for the assignment and at most
10,000 for any one call. These are illustrative values for a future offer.

| Control | What it governs |
| --- | --- |
| Working balance | Credits held across assignments, grouped by mint, unit and keyset |
| Assignment allowance | Total authorized charges for this job, including planning, delegated work, synthesis and any approved revisions |
| Per-call ceiling | Maximum charge for one purchase within the remaining allowance and the provider’s terms |

The tender is the face value of the bearer token submitted for payment.
It can exceed the authorized charge. A logical budget alone cannot protect
the full tender from a dishonest recipient. Use separate tokens when
independent custody is required.

| Step | Settled charge | Allowance remaining |
| --- | ---: | ---: |
| Plan the work | 1,850 | 23,150 |
| Assess the market | 3,420 | 19,730 |
| Project costs and revenue | 4,230 | 15,500 |
| Write the report | 5,100 | 10,400 |
| **Total** | **14,600** | **10,400** |

The final working balance is **85,400**. It comprises 75,000 outside the
assignment and 10,400 unspent within it. Release the unused reservation
once. Adding the returned change again would double-count it.

## How a metered assignment would run

1. **Discover.** Extend [004](004-provider-independence-credit-acceptance-and-inference-rate-discovery.md)
   with the [Clear402 metered catalogues](https://trbouma.github.io/clear402/api-reference/models/#metered-offers).
   Read `services.metered` for text and `services["metered-coding"]` for tool
   conversations from `/info`. Only follow advertised catalogue links.
   Keep authorization and recovery bound to the trusted gateway and saved terms.
   Show the gateway, upstream route, model, credit identity, input and
   output rates, rate version and limits. Discovery requires no bearer token.
2. **Authorize.** Bind the assignment to the approved offer and balance.
   Show the rates in understandable units and keep the provider’s exact
   terms for verification. Require fresh consent for a different provider,
   asset, pricing mode or changed rates. A coding offer alone does not
   establish support for a Taskwell text assignment.
3. **Reserve.** Compute uncommitted funds after settled charges, pending
   purchases and outstanding subagent allocations. Cap the next charge at
   the lowest of those available funds, the user’s per-call limit, the
   offer’s ceiling and the eligible token value. Reserve atomically before
   concurrent work can use the same funds. Never present one token twice
   in parallel. If no eligible purchase fits, save progress and pause.
4. **Purchase.** Check the unpaid HTTP 402 challenge against the approved
   terms. Save the exact request, quote, route, mode, tender and retry key
   before submission. Standard mode budgets output conservatively. Use
   pass-through only when explicitly selected and accepted for that route.
   It permits a larger reply while capping the buyer’s charge. The provider
   bears any excess upstream cost.
5. **Settle.** Verify the receipt against reported usage, quoted rates,
   rounding rules and charge ceiling. Verify the returned credit identity
   and change. Persist the answer and payment state before refreshing
   nonzero change through the Funding Gateway. Record each charge once.
   Exact payment leaves no token. Release unused capacity only as the
   corresponding funds become available.
6. **Report.** Show the deliverable, steps, model, input and output usage,
   settled charges, reserved funds and available balance. Sum verified
   charges across purchases. Keep a separate bound on workflow steps to
   prevent runaway planning. If work stops, show what remains unfinished.

A timeout leaves the purchase reserved. Resume the saved operation or
use verified cancellation when eligible. After a settled payment with
an interrupted refresh, resume only the refresh. Never switch models,
issue replacement funds or restart a paid step on an ambiguous result.

## From one allowance to several workers

A parent could give the market researcher 8,000 credits and the financial
analyst 10,000, leaving 7,000 for planning and synthesis. Their combined
authority still totals 25,000. Each worker gets an independently spendable
token and a private journal. The parent tracks outstanding allocations
separately from its own funds. A worker’s receipts explain its expenditure.
They must not be added on top of the original allocation as a second cost.

Use supported [Funding Gateway operations](https://trbouma.github.io/clear402/api-reference/funding/)
to split value and refresh returned change. Check the operation-specific
limits first. The default split input limit is 1,000 credits. A larger
inference tender or refresh limit does not enable the illustrated splits.
Larger allocations require suitable independent tokens or expanded support.

Save both split outputs before handing one to a worker. Keep tokens out
of prompts, model responses, logs and reports. Track each transfer by a
unique ID. A worker freezes its return until acknowledged. The parent
verifies and refreshes returned value before making it available again.
A lost acknowledgement must not produce a second credit. If a worker
disappears, keep its funds outstanding until reconciled. Bearer tokens
have no automatic recall, and whoever copies one may spend it.

Keep file, tool, data and network permissions separate from funding.
Taskwell continues to reach payment services through Clear402. It needs
no direct mint connection, Nostr client or upstream provider credentials.
The gateway and mint can see tokens during assisted exchanges.

## Implementation sequence

| Phase | Scope | Evidence required before advancing |
| --- | --- | --- |
| 1 | Read-only metered discovery | Compare text and coding offers without opening a balance or changing fixed-price selection |
| 2 | Metered payment and recovery | Test standard and opt-in pass-through, exact payment, change, interrupted refresh and verified cancellation with synthetic funds |
| 3 | Larger balances and assignment allowances | Enforce both ceilings across restarts, concurrent attempts and revisions while retaining existing fixed-price limits |
| 4 | Live accounting | Verified for one Standard-mode answer. Reconcile each step and reservation in a multi-step trial |
| 5 | Optional credit-aware execution | Compare ordinary execution with shorter histories and progress summaries under the same allowance |
| 6 | Independently funded workers | Recover a split and a lost return acknowledgement without duplicating value |

For the first two-worker trial, split ten synthetic credits into four and
six. Have each worker buy one fixed-price answer for one credit. Collect
three and five credits in change. Verify eight available, two spent and
zero outstanding, then replay the return acknowledgement and verify the
same totals. Keep this test independent of metered pricing so a failure
can be traced to the handoff.
