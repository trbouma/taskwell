# 007 — One User Session, Multiple Inference Sessions

**Implemented in hosted Taskwell with Clear402.**

A user pasted a Credit Key into Taskwell and saw it go to the right Session
API Key. That small interaction captures a design decision. **Taskwell finds
the destination. The user authorizes the transfer.** The user can fund a
different kind of work without signing in again or handling provider credentials.

## What belongs to whom?

| Object | Purpose | Lifetime |
| --- | --- | --- |
| User Session | Identifies the signed-in user and opens My Taskwells | Ends on sign-out or expiry |
| Inference Session | Holds a prepaid balance at Clear402 for one credit identity | Independent of the browser login |
| Credit Key | Carries transferable credits that can fund an Inference Session | Exchanged in full on successful funding |
| Session API Key | Authorizes inference against that balance across compatible models | Reused across requests until the provider session ends |
| Recovery Key | Authorizes closure and collection of remaining value | Kept separately from spending authority |

Taskwell keeps the managed Inference Sessions with the account so they
survive a new User Session. Each managed entry has its own spending and
recovery credentials in the encrypted vault. The browser refers to that entry
by a handle. A user can select one entry at a time and switch between them.

## How Taskwell chooses the destination

1. **Identify the credit.** Decode the Bech32m or cashuB Credit Key and
   validate its proofs against supported credit identities. The mint, credit
   unit (CMU) and keyset identify the asset. Display names and model names
   are insufficient to match funds.
2. **Review the destination.** Look up the signed-in account's managed entry
   for that identity. For an existing entry, verify the provider session and
   its available balance. A depleted session can receive a top-up. An
   outstanding reservation blocks funding. With no matching entry, offer
   to create one. Review shows the amount, mint, unit and expected balance.
3. **Confirm the whole key.** Recheck the reviewed operation, token, account
   state and starting balance. A stale review requires a new confirmation.
   Clear402 inspects the amount and identity before funding proceeds.
4. **Record before sending.** For a new session, generate separate spending
   and recovery keys. Save the pending operation, original token and retry
   identifier before requesting creation or top-up. Check the provider's
   result before reporting success.
5. **Discover eligible work.** Use the selected Session API Key to discover
   compatible models and match them to Taskwell wizards. Model availability
   and rates can change independently of the credit identity.

An externally connected Session API Key can fund compatible Wizards in
the current tab. With **Remember this Session API Key**, Taskwell saves
the verified spending key in the encrypted account journal and binds it
to the Clear402 session and credit identity. Later requests use an opaque
account-scoped handle. Forgetting removes the saved key while preserving
history and the upstream session. Pending work must be resolved first.
Taskwell excludes the external key from automatic Credit Key deposits. Its owner manages funding and recovery
through Clear402. The Taskwell working balance and Test Drive also remain
separate.

## Why the distinction matters

A single model can accept two credits at different rates. In the Boumster
Qwen3 8B example, both input rates were zero. The provider charged 500,000
Inference Credits or 5,000 ImagineIF Credits per million output tokens.
A 2,000-token answer cost 1,000 or 10 respectively. Matching by model alone
would leave the funding destination ambiguous.

Providers can adjust uncached input, cached input and output rates for each
credit. Those rates determine purchasing power for a particular workload.
Changes in purchasing power can influence demand for a credit. A provider
can respond to changes in its market price by revising future offers.
Taskwell keeps balances separate and performs no exchange between credits.

## Recovery and verification

After an interrupted operation, resume the saved request with its original
retry identifier. Closing a managed Inference Session returns any remaining
value as a Credit Key. Taskwell can show that same key again until the user
acknowledges collection. Signing out or disconnecting leaves the provider
session open.

Hosted tests cover account and credit isolation, creation, top-up after
depletion, stale reviews, interrupted funding and closure, collection,
model discovery outages and running a Taskwell with a managed key.

[Follow a worked example](../website/milestone-007.md) ·
[Using and closing Inference Sessions](../website/sessions.md)
