# 008 — Credit-Aware Service Discovery

**Status — Design proposal grounded in the hosted Taskwell and Clear402 integration.**

**The credits you hold determine the intelligence you can access.**

[007](007-one-user-session-multiple-inference-sessions.md) answers “Where
should this Credit Key go?” Once Taskwell has funded the matching Inference
Session, the next question is “What can I do with it?”

## What works today

Taskwell starts with a selected Inference Session. It reads the balance and
asks Clear402 for the models available to that Session API Key. It checks the
credit identity, pricing and limits against supported profiles. A separate
set of Wizard mappings determines which tasks the interface can offer.
A model can therefore appear in the catalogue without a runnable Wizard.

The following snapshot comes from the [Clear402 session offers](https://compute.safebox.dev/sessions)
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

## Proposed discovery flow

1. **Start with the account.** List the signed-in user's managed Inference
   Sessions. Include an external key only while the user has connected it.
   Keep working balances and Test Drive separate.
2. **Check each balance independently.** Read `/v1/session/balance` using
   that session's credential at its configured Clear402 origin. Distinguish
   available credits from reserved credits. Offer a top-up for a depleted
   managed session.
3. **Find eligible offers.** Use public `/info` for service discovery and
   authenticated `/v1/models` for session eligibility. Verify the mint,
   credit unit and keyset against the session. Keep the session, model and
   route together through selection. Public listings alone cannot authorize work.
4. **Validate capabilities.** Check the pricing version, all three token
   rates, output and charge limits, delivery mode and capabilities required
   by the task. Reject unsupported terms. A chat-only model can answer a
   prompt without being offered a task that requires structured tool calls.
5. **Present useful choices.** Group eligible offers by credit. Prefer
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

## What would demonstrate success?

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
