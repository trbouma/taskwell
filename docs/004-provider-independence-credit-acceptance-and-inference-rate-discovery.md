# 004 — Provider Independence, Credit Acceptance and Inference Rate Discovery

**Phase 2 implemented · Explicit selection for new balances**

[Visitor overview](../website/milestone-004.md) · [003 — Prepaid Knowledge Work and Sponsored Intelligence](003-prepaid-knowledge-work-and-sponsored-intelligence.md) · [002 — Taskwell in Action](002-taskwell-in-action.md)

## Decision

Let people start with either an assignment and a preferred model or a
balance they already hold. Taskwell should show which services accept those
funds, how much each call costs and which service will receive the work.
The user approves one offer, one balance and a spending ceiling for the
assignment. The planner can choose steps within those terms. It cannot
choose a new payee or a different source of funds.

This keeps the [agent harness](001-funded-agent-harness-architecture.md)
independent of any one inference provider. A treasury can arrange for
several providers to accept its credits. A provider can accept several
units for the same model, price them separately or accept just one.

## Starting point

Taskwell started with one policy in `taskwell/graph.py`. Clear402
at `compute.safebox.dev` sells access to Mistral Small 3.2 through
OpenRouter on the `inference-mistral` route. Each call costs one Clear
Brazil Inference Credit. A named balance can fund successive assignments.
Each assignment has a ten-credit cap including revisions.

The [Clear402 API](https://github.com/trbouma/clear402#readme) already
exposes configured offers through `GET /v1/models`. The Python SDK checks
`GET /api/terms?route=inference-mistral` and the unpaid HTTP 402 challenge
against its configured policy.

### Phase 1 in Taskwell

Open **Rates** or run `poetry run python -m taskwell rates`. The default
discovery origin is the fixed payment gateway. Operators can override
the comparison list with `TASKWELL_DISCOVERY_ORIGINS` (up to five
comma-separated HTTPS origins). Each view fetches a fresh snapshot.
Only the displayed snapshot is retained.

The adapter uses public GET requests to `/v1/models` and `/api/terms`.
It compares credit routes with the published terms, including change
quotes. Missing, ambiguous or changed terms prevent a match. The two
responses can agree and still become outdated. No discovery result
authorizes payment. Cashu sat routes appear only in the model catalogue.
Lightning rates are browser alternatives.

The sample holding uses the fixed policy’s asset and a hypothetical ten
credits. Call counts assume suitable denominations and zero fees. The
adapter never opens a journal or sends a balance, assignment or token.
Switching a funded balance and spending sats remain future work.

### Hosted comparison across gateways

Hosted discovery keeps its primary gateway and optionally adds four
operator-configured origins. Each comparison reconciles model and terms
responses from the same origin and matches the exact mint, unit and
keyset against the hosted credit registry. The comparison endpoint omits
route identifiers and change quotes. The UI keeps those rows separate
from assignment choices. Identical route names across gateways never
authorize spending. An additional gateway outage cannot block the
primary rates request. See [deployment settings](https://github.com/trbouma/taskwell/blob/main/deploy/hosted-auth.md#additional-comparison-gateways).

### Phase 2 in Taskwell

The private browser app, terminal and CLI share six approved offers in
`taskwell/offers.py`. Each costs one credit per completed chat call. This
preserves the ten-credit cap and the one-credit revision and checkpoint
accounting. The payment service stays at `https://compute.safebox.dev`.

| Route | Upstream and model | Accepted asset | Maximum tender |
| --- | --- | --- | ---: |
| `inference-mistral` | OpenRouter, Mistral Small 3.2 | Clear Brazil Inference Credits | 10 with mint refresh |
| `inference-deepseek` | Numes, DeepSeek V4.1 Flash | Clear Brazil Inference Credits | 10 with mint refresh |
| `inference-numes-mistral-24b` | Numes BTC, Mistral Small 24B (2501) | Clear Brazil Inference Credits | 10 with mint refresh |
| `inference-numes-llama-8b` | Numes BTC, Llama 3.1 8B Instruct | Clear Brazil Inference Credits | 10 with mint refresh |
| `brazil-deepseek` | Numes, DeepSeek V4.1 Flash | Clear Brazil credits | 1 exact |
| `imagineif-gemma` | Ollama, Gemma 3 1B | ImagineIF Credits | 1 exact |

A new balance selects one route ID. Taskwell supplies the pinned policy
locally and checks public terms and the advertised challenge for each
new alternative before creating files. Default creation still works
offline. The SDK verifies terms and the unpaid challenge before each new
purchase. A changed price blocks spending. Discovery URLs and friendly
labels cannot substitute another service or asset.

The encrypted SDK policy is the authoritative binding. Taskwell matches
the full saved policy on reopen, including the existing SDK convention
that an omitted legacy Clear fee cap means zero. Keep historical policy
definitions available for recovery when adding future offers. An unknown
policy stops the operation. No balance migration or automatic switch runs.
Pending purchases retain their original body, purchase ID and retry key.

For exact payments, the next step pauses for a fresh one-credit token.
The user confirms another run after each refill. The ten-credit assignment
cap still counts earlier steps. Only the Mistral offer accepts a larger
token and returns change. Higher prices require separate accounting work.

## Who decides what?

| Participant | Responsibility |
| --- | --- |
| Treasury and mint | The treasury authorizes issuance and defines redemption arrangements. The mint issues proofs and checks whether they have been spent. |
| Inference service | Publishes its rate sheet, chooses which units to accept, delivers answers and settles payments. It may run a model itself or purchase capacity through a broker. |
| Sponsor or holder | Supplies credits and decides which services, models, fees and spending limits are acceptable. |
| Taskwell | Matches offers locally, obtains approval, tracks work and enforces the selected terms through a payment adapter. |

The service accepting payment and the upstream model host can be
different organizations. Show both when known. Buying access to Mistral
through Clear402 does not imply that OpenRouter accepts Clear credits
directly.

## An illustrative rate sheet

These are hypothetical offers for the same writing task. Each row is
independently selectable.

| Service | Model | Accepted unit | Price per completed call |
| --- | --- | --- | ---: |
| Harbour Compute | Small | Community AI Credits | 2 credits |
| Harbour Compute | Small | Research Credits | 1 credit |
| North Studio | Small | Community AI Credits | 1 credit |
| North Studio | Reasoning | Research Credits | 3 credits |
| North Studio | Small | Cashu sats | 21 sats plus applicable mint fees |

With eight Community AI Credits a user could buy up to four calls at
Harbour Compute or eight at North Studio, assuming zero fees and compatible
change. Research Credits and sats have independent purchasing power.
A smaller number in a different unit says nothing about relative cost.
Do not pool balances or infer an exchange rate.

## Discover, verify and authorize

1. **Discover.** Query explicitly configured HTTPS service origins for
   public offers. Send no prompt, wallet inventory or bearer token.
   Cache discovery results for display only. A service-specific adapter
   can translate another catalogue format into the same local offer.
2. **Match.** Check the requested operation, model and payment method.
   Match the mint URL, unit and full keyset ID against the selected
   balance. A friendly label is for display only. Exclude unsupported
   providers and explain mismatches without contacting them with funds.
3. **Quote.** Fetch fresh route terms. Record the service origin, route,
   model, operation, asset identity, price basis, amount per call, fee cap,
   maximum tender, change and recovery requirements, and any offer version
   or expiry. Reject missing required terms. Initially support fixed-price
   completed calls only.
4. **Approve.** Show the recipient of the prompt, payment unit, available
   balance, per-call charge, possible fees, maximum amount tendered and
   assignment ceiling. A four-call estimate is distinct from a hard cap.
   A user may approve fewer calls than a task needs.
5. **Execute.** Save the approved policy with the assignment. Before each
   new purchase, check fresh terms and the payment challenge against it.
   Bound the charge plus fees by the remaining allowance and separately
   check the face value of the tender. A price cap alone cannot protect a
   larger token sent for change. Require a compatible split or stop.
6. **Reconcile.** Record verified charges, fees and change in the original
   unit. Show outstanding commitments separately from available funds.
   Apply the same rules to revisions. A new assignment can choose a
   different eligible offer after the current purchase is resolved.

## Preserve the recovery boundary

Keep balances separate by asset and maintain one authoritative copy of
each spendable token. The current SDK binds an encrypted budget to its
full policy, including the provider and price. For the first pilot, keep
each funded balance bound to that policy. Offer selection happens before
funding. Existing balances open under their original settings.

Using the same balance at another compatible service will require an
explicit, recoverable handoff or an SDK that separates custody from
purchase policy. Never copy a bearer token into two provider journals.
Changing the catalogue must not rewrite a funded budget.

| Event | Required behaviour |
| --- | --- |
| Rate or model changes before a new call | Pause and show the changed terms. Require fresh approval before proceeding. |
| Selected credit is unsupported or insufficient | Keep the drafts. Offer a compatible top-up or stop. Never charge another balance or a provider account automatically. |
| Reply missing after payment submission | Lock the tender. Resume with the original endpoint, body, purchase ID, retry key and terms, even if discovery now prefers another offer. |
| Settlement or mint refresh remains pending | Continue the original recovery procedure within its time window. Block switching, top-up and cash-out while unresolved. |
| Provider disappears or the recovery window expires | Preserve the journals for reconciliation. A missing response cannot establish that funds are safe to reuse. |

## Delivery sequence and acceptance tests

- **Read-only discovery.** Compare configured catalogues against synthetic
  holdings. Test identical labels from different issuers, stale quotes,
  unsupported payment methods and unreachable services. No funds move.
- **Explicit selection.** Enable a second compatible offer for new
  balances. Verify both the web and terminal interfaces show the same
  terms. Keep legacy balances and pending purchases on the current path.
- **Recovery rehearsal.** Change the advertised price during a task and
  interrupt a payment after settlement. Verify the price change blocks
  new calls and recovery returns the original answer and change exactly
  once. Repeat with a pending revision.
- **Portability pilot.** Demonstrate a safe handoff between two services
  accepting the same unit before enabling cross-provider reuse. Check
  that only one journal can spend the funds at every interruption point.

The pilot succeeds when a participant can explain who receives their
work, which credits will be spent, the maximum they authorize and what
happens if a provider changes its terms mid-assignment.
