# 001 — Funded Agent Harness Architecture

**Proposed architecture · First Taskwell prototype**

[Visitor introduction](../website/index.md) · [Worked example](../website/funded-task.md) · [Mainstay](https://mainstay.safebox.dev/)

## Decision

Build Taskwell as a standalone Python application. Use LangGraph to
coordinate a bounded task and the Clear402 Agent SDK to purchase
individual model responses. Keep task planning, tools, memory and
judgment about output quality in Taskwell. Clear402 need not know why
the agent wants an answer or how many steps remain.

A sponsor can fund a run without giving the agent continuing authority
over the sponsor’s wallet. The amount transferred bounds the value at
risk from that allowance. It does not guarantee useful work or limit
unrelated costs such as external tools. The first prototype uses local
input files and no paid tools beyond model calls.

## Components and trust boundaries

```text
Sponsor CLI
    |
    +-- Task, inputs and run policy
    |       |
    |       v
    |   Taskwell / LangGraph <----> SQLite task checkpoints
    |       |
    |       +-- API-key adapter ---------> Provider or broker
    |       |
    |       +-- Funded adapter ----------> Clear402 Agent SDK
    |                                           |
    +-- Private funding input ------------------+
                                                |
                               +----------------+----------------+
                               |                                 |
                      Encrypted SDK store                 Clear402 gateway
                                                                 |
                                                      Model and settlement
```

| Component | Responsibility |
| --- | --- |
| Sponsor | Select the model, route, funding mode and limits. Approve top-ups and receive unused funds. |
| Taskwell CLI | Create, inspect, resume or stop a run. Collect credentials separately from task text. |
| LangGraph | Plan steps, checkpoint progress and pause for funding or operator review. |
| Provider adapter | Map a Taskwell step to a supported model request. Keep credentials outside graph state. |
| Clear402 SDK | Validate the offer, manage tender and change, and recover a purchase using its durable ID. |
| Clear402 gateway | Quote a request, dispatch the model call and report payment status. |
| Mint | Enforce proof spendability and handle supported exchanges or refreshes. |

Use Poetry and target Python 3.13 for the prototype. Start with a CLI
on one host, one active worker per budget and persistent SQLite
checkpoints. A later FastAPI interface could reuse the same run controls.
The documentation environment also supports Python 3.12.

## One explicit payment choice per run

| Mode | Access and billing | When to stop |
| --- | --- | --- |
| Provider API key | A separate adapter uses the sponsor’s configured account at a provider or broker such as OpenRouter. | Enforce task limits and surface provider failures. Account billing rules apply. |
| Clear credits | The SDK checks the approved Clear mint, unit, full keyset, route, model, price and tender ceiling. | Pause if the approved next purchase cannot be funded. |
| Cashu sats | A separate sat budget pins the mint and keyset. Check the quote, input fee cap and positive change requirement. | Pause if the available proofs cannot cover the price, fee and required change. |

Select a compatible offer before starting. Avoid assuming identical
models or prices across modes. Keep each asset in its own store and
never silently switch providers, spend a different asset or fall back
to an API key. A conventional account has no inherent prepaid ceiling
in Taskwell. Bound every run by step count and retry limits.

For the funded path, call the SDK’s non-streaming text interface from
trusted application code. The model never receives a payment token or
a handle to the SDK. Clear402 supports a subset of Chat Completions.
Taskwell will coordinate local actions outside the model call. Native
tool calling and automatic integration with other harnesses are outside
the first prototype.

## A recoverable step

A task checkpoint and a payment are separate writes. A crash between
them must not turn a retry into a second purchase.

1. **Prepare.** Persist the run ID, step ID, unique purchase ID, pinned
   policy reference and immutable request before calling the SDK. Use
   a new purchase ID only for an intentionally new purchase.
2. **Purchase.** Submit the saved request with its purchase ID. Keep the
   SDK’s encrypted store authoritative for funds. Never calculate
   spendable value solely from the graph’s last recorded balance.
3. **Record.** Save the result, charge, fee if applicable and next step.
   Advance only once. If a crash interrupts this write, replay the same
   ID and request to retrieve the SDK’s saved result.
4. **Resume.** On restart, reopen the original store with its key and
   check for a pending purchase before scheduling any new spending.
   A mismatched run, store or pending ID requires review.

Keep a funding interrupt in a separate graph node from a paid action.
LangGraph may rerun the interrupted node when it resumes. Continue with
the same thread ID and checkpoint. Never pass a raw token as a graph
resume value. The sponsor funds the SDK privately and signals readiness.

| Event | Taskwell response |
| --- | --- |
| FundingRequired | Pause before the next purchase. Offer stop or sponsor-funded resume. |
| PaymentPending or uncertain delivery | Keep the original ID. Back off and resume the pending operation. Stop automatic retries at the run limit. |
| ReviewRequired, conflicting request or changed terms | Freeze spending and retain evidence for review. |
| Missing or unreadable store | Stop. Recover the original store and key before continuing. |
| Sponsor cancels | Stop new steps. Reconcile pending purchases before releasing idle value. |

The SDK’s recovery behavior applies to the funded path. For ambiguous
API-key calls, pause for review unless the provider offers equivalent
recovery semantics. Do not promise a refund for an unsatisfactory answer.

## Change, top-ups and custody

Choose exact payment, direct change or a supported mint refresh when
creating the policy. Direct change can leave a copy with the gateway.
Mint-assisted refresh moves trust to the mint, which sees the new token.
The full tender is exposed during payment. Limit the amount entrusted to
the process and never downgrade the change policy during recovery.

The SDK currently holds one active token per store. Fund an empty store
only. If a small remainder cannot purchase another answer, release it
privately to the sponsor before refilling. Record a stable release ID
and use it for recovery. A repeated release can return the same token.
Never treat it as newly issued value. No automatic merging or top-ups.

Store keys separately from encrypted budgets. Exclude tokens, secrets,
private retry keys and released proofs from prompts, logs, traces and
graph checkpoints. Protect the task database too, since it may contain
sensitive inputs and generated text. Do not run concurrent copies of a
budget or restore an old balance over a newer settlement.

## First demonstration and acceptance criteria

Run the [garden proposal comparison](../website/funded-task.md) against deterministic
test adapters first. Use a new test budget for any later live trial.

- Complete two summaries with two credits. Verify the first change funds
  the second call and the third request never leaves the client at zero.
- Restart while paused. Add one credit privately and finish the saved task
  without purchasing either summary again.
- Interrupt after settlement but before the task checkpoint. Recover the
  original answer and verify one charge for that step.
- Simulate a pending payment, a mismatched mint and a fee above the cap.
  Verify no new purchase or fallback account charge occurs.
- Run the same workflow separately with a sat offer and an API-key
  adapter. Record actual prices and fees independently by asset.
- Check the final report for completed work, charges, fees, remaining
  balance and unresolved operations. Check logs and checkpoints for secrets.

## Related designs

- [Clear402 009 — The Clear402 Architectural Boundary](https://github.com/trbouma/clear402/blob/main/docs/009-funded-agent-harness-integration-and-autonomous-task-execution.md)
- [Clear402 Agent SDK for Python](https://github.com/trbouma/clear402/tree/main/sdk)
- [Clear402 008 — Walletless Bitcoin Payments for AI Agents](https://github.com/trbouma/clear402/blob/main/docs/008-walletless-bitcoin-payments-for-ai-agents.md)
- [LangGraph interrupts and resumption](https://docs.langchain.com/oss/python/langgraph/interrupts)
