# 008 — Credit-Aware Service Discovery

**Status — Implemented in hosted Taskwell and tested with synthetic sessions.**

**The credits you hold determine the intelligence you can access.**

[007](007-one-user-session-multiple-inference-sessions.md) answers “Where
should this Credit Key go?” Once Taskwell has funded the matching Inference
Session, the next question is “What can I do with it?”

## Funding before a model is available

ClearCare illustrates two separate decisions. Clear402 can accept a credit
for an Inference Session even when no model accepts it for work. For a new
credit identity, Taskwell checks the public `/info` funding catalogue at
review and confirmation. It requires a unique match on mint, CMU and keyset
and explicit `session_funding.allow_without_models` permission. Discovery
sends no keys. The gateway still validates the Credit Key before exchange.

Taskwell saves the identity with the encrypted managed session so pending
operations, closure and collection can survive a catalogue outage. An empty
authenticated `/v1/models` list leaves the balance visible and contributes
no Wizard. Existing working balances keep their own acceptance rules.

## What works today

Taskwell checks managed and remembered Inference Sessions when My Taskwells opens
and refreshes offers after funding and purchases. **My Credits** totals verified
amounts by credit identity (mint, unit and keyset), including working balances.
An account-specific reference prevents a temporary connection to the same
saved key from being counted twice. **Balance details** lists the sources.
Reserved amounts, unconfirmed deposits and change awaiting collection stay
outside the available total. Missing balances make the total partial.

The Wizard picker groups offers by Wizard, model and provider. For a revision,
the original eligible source has priority. Otherwise Taskwell prefers the last
successful managed or remembered choice for that Wizard and model, then
a managed balance, a working balance or a connected shared balance.

For a selected Inference Session, compare only eligible sessions for the same
credit. Prefer the largest amount usable for this answer, capped at the offer
limit. Keep the preferred source on ties. A fixed price or maximum image
charge must fit on one key. The total never authorizes a purchase.

Use **Change credits** to override the selection before approval. Every
purchase needs approval. If the approved key becomes unavailable, Taskwell
does not try a second key. A retry stays with the original purchase.

### Balance and spending limits

A Clear Brazil Inference Credit session can hold more than the 100,000
credits accepted in one top-up. Taskwell checks the combined balance against
the gateway’s technical limit (2,147,483,647) for eligible sessions, including
image purchases and collection of remaining funds. Individual deposits and
direct payments retain their separate limits.

The Strategy Wizard checks the Claude Sonnet 4.6 offer from OpenRouter
and uses its verified per-call limit (30,000 Inference Credits at review).
A balance of 145,611 credits therefore permits up to 30,000 for that answer.
Other models retain their own limits.

## Example of output-only rates

The following historical snapshot comes from the [Clear402 session offers](https://compute.safebox.dev/sessions)
and a read-only check of Taskwell’s compatibility rules. All four offers
priced both uncached and cached input at zero. Rates and availability can change.

| Credit accepted | Model | Provider | Credits per million output tokens | Output limit |
| --- | --- | --- | ---: | ---: |
| Inference Credits | Gemini 3.1 Flash-Lite | Google | 1,000,000 | 8,192 |
| Inference Credits | Qwen3 Coder | OpenRouter | 1,000,000 | 16,384 |
| Inference Credits | Qwen3 8B | Boumster | 500,000 | 4,096 |
| ImagineIF Credits | Qwen3 8B | Boumster | 5,000 | 4,096 |

These are four offers for three models. Grouping by model alone would
discard one of the two ways to pay for Qwen3 8B. Grouping by Wizard alone
would hide which balance funds the work.

## Discovery flow

1. **Start with the account.** List the signed-in user's managed Inference
   Sessions. Include temporary keys only while connected. Recheck remembered
   keys at sign-in against their saved session and credit identity. Skip
   unavailable balances and allow the user to retry discovery.
   Keep working balances and Test Drive separate.
2. **Check each balance independently.** Read `/v1/session/balance` using
   that session's credential at its configured Clear402 origin. Distinguish
   available credits from reserved credits. Offer a top-up for a depleted
   managed session.
3. **Find eligible offers.** The public `/info` describes the service. The picker uses
   authenticated `/v1/models` for session eligibility. Verify the mint,
   credit unit and keyset against the session. Keep the session, model and
   route together through selection. Public listings alone cannot authorize work.
4. **Validate capabilities.** Check the pricing version, all three token
   rates, output and charge limits, delivery mode and capabilities required
   by the task. Reject unsupported terms. A chat-only model can answer a
   prompt without being offered a task that requires structured tool calls.
5. **Present useful choices.** Group eligible balances by Wizard. Prefer
   specialized Wizards where configured. For a compatible new model with
   no mapping, offer a general-purpose Wizard using Taskwell's own instructions.
   Show the provider, rates, limits and applicable data-use notices.
6. **Confirm before spending.** Recheck the selected session, available
   funds and terms before submission. If the rate or destination changes,
   show the new terms for review. Keep the existing spending ceiling,
   settlement and recovery path for the confirmed request.

Discovery must be read-only. A failed lookup for one session should leave
other verified choices usable. Show an unavailable or unverified offer
without allowing a purchase. Never send a key to an endpoint supplied by a
model listing or silently substitute a different balance, provider or model.

## Continue Taskwell across Inference Sessions

Any completed result in the signed-in workspace can start a revision,
including fixed-price work and results funded from a depleted balance.
The user selects a Wizard, model and compatible working balance or funded
Inference Session. The server rechecks the destination offer and current
rate. Wizard guidance is user text and grants no spending rights.

The server looks up the parent and original instructions in the owner's
encrypted history. It records the new version under the same root with
its own funding source, usage and estimate. A retry remains bound to the
saved request, original retry identifier and key used for that purchase.
The parent and root references identify the history containing each saved
version. Only the final answer and saved instructions enter the new request.
A working-balance purchase still uses the existing payment journal. Test
Drive can change Wizards within the visit's funds and cannot access account
history. Older requests without an explicit destination retain their checks.

## General Wizard compatibility

The fallback accepts new Clear402 session models with verified metered-v2
rates, delivery after settlement, 256 tokens of prompt overhead, up to
16,384 output tokens and a charge ceiling of at most 10,000 credits.
Taskwell requests a text answer and executes no tools. Known routes keep
their existing checks. A failed check cannot turn a known model into a
General Wizard.

## Verification scenarios

- A user with only ImagineIF Credits sees the eligible Boumster offer.
  Adding Inference Credits reveals additional choices without another login.
- The two Boumster offers retain their own rates and balances. Selecting
  either charges only the chosen Inference Session.
- A new model within an already supported capability and pricing contract
  becomes usable without a Taskwell release. An unknown contract stays disabled.
- A changed quote requires renewed approval. Refreshing discovery during
  a pending purchase leaves the original request recoverable.

[Compare the same task across two credits](../website/milestone-008.md) ·
[Provider independence and rate discovery](004-provider-independence-credit-acceptance-and-inference-rate-discovery.md)
