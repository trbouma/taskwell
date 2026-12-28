# 006 — QR Funding and Nostr Payment Settlement

**Demonstrated in hosted Taskwell with OakGate, Spurline, Clear Brazil and Clear402.**

A user scanned a payment request in OakGate and added **99,000 Inference
Credits** to Taskwell. The browser displayed a QR code and a receipt.
The Taskwell server made HTTP requests to Clear402. Neither needed a Nostr
client to receive the payment.

## Evidence from the live top-up

| Check | Result |
| --- | --- |
| Credit identity | Clear Brazil Inference Credits, unit `cmu-008057f10479383f` |
| Opening balance | 120 |
| Clear402 funding result | `CLAIMED`, 99,000 funded and 99,000 returned |
| Taskwell funding record | One completed 99,000-credit deposit |
| Saved balance | **99,120 available** across two tokens |
| Recovery state at verification | No pending withdrawal, assignment or funding reservation |

A read-only comparison matched the token in the gateway’s claim result
to the token in Taskwell’s encrypted balance. This verified delivery and
storage. No inference purchase or second redemption was needed. The
balance is the face value of the saved tokens. Only the mint can confirm
whether the proofs remain spendable.

## How a scan becomes a deposit

1. **Select the destination.** Taskwell binds the signed-in user and the
   selected credit to a balance. It checks Clear402’s `GET /info` against
   the configured mint, unit, keyset, payment receiver, relay and limits.
   Clear Brazil issues multiple credit types, so the mint URL alone
   cannot identify the requested credit.
2. **Create the quote.** Taskwell saves a random claim secret and separate
   retry keys in its encrypted funding journal. It sends the unit, keyset,
   amount and a hash of the secret to `POST /v1/funding/quote`. Clear402
   routes the request to Clear Brazil, which opens a payment record called
   a quote.
3. **Present the request.** Clear returns a Cashu NUT-18 payment request
   (`creqA`). Taskwell checks the amount, unit, mint, quote reference and
   Nostr destination before showing the QR. The claim secret stays on
   the server. Knowing the quote number alone cannot collect the funds.
4. **Send the payment.** The user reviews and approves in OakGate. OakGate
   sends the payment reference and Cashu proofs in an encrypted Nostr
   message to Clear Brazil’s payment identity via `wss://spurline.safebox.dev`.
   Spurline relays the message. It has no authority to mark a quote paid.
5. **Settle at Clear.** Clear matches the payment reference to the quote,
   checks the credit identity, amount and proofs, and exchanges valid
   unspent proofs for fresh ones. This moves existing value without
   increasing the total credits in circulation.
6. **Collect through Clear402.** Taskwell polls
   `GET /v1/funding/quote/{quote}` and, once paid, calls
   `POST /v1/funding/claim` with the quote, private authorization and
   the saved claim retry key. Clear402 returns a `cashuB` bearer token.
7. **Record the deposit.** Taskwell validates the returned identity,
   funded amount, token value and proofs. It records the encrypted
   balance, duplicate-proof index and completed funding entry in one
   database transaction. The browser refreshes the balance and shows
   the green checkmark.

## Recovery and trust

Two people can request the same amount at the same mint. The quote
reference distinguishes their payments. Taskwell’s saved association
selects the user balance, and the claim secret authorizes collection.

Detection can precede settlement. If connectivity fails after approval,
check the original request. Taskwell can resume with the saved credentials
and retry keys. If the balance is busy, a claimed token can wait in the
encrypted journal for deposit. A replay of a completed claim must never
credit the balance twice.

The mint-assisted path trades privacy for simpler reception. Clear
handles the replacement proofs, Clear402 handles the claim result and
Taskwell holds spendable bearer value. Keep these services trusted and
exclude tokens, claim credentials and payment payloads from logs. The
model receives no funding credentials.

## Funding and spending are separate

The live top-up predated removal of the aggregate balance limit. A
100,000-credit request would then have exceeded the limit by 120.
Today the limit applies per request. The existing 120 credits would
stay in place and a full 100,000-credit deposit would bring the total
to **100,120**.

Taskwell keeps up to 100 tokens per credit identity. A combined claim
is possible for eligible tokens within 1,000 credits. Larger deposits
stay separate. A top-up authorizes no model calls. The user still sets
the assignment budget, with a 10,000-credit maximum per metered Qwen call.

[Visitor walkthrough](../website/milestone-006.md) ·
[005 — Funded Assignments](005-funded-assignments-metered-intelligence-and-subagent-allowances.md) ·
[Clear402 Funding Gateway](https://trbouma.github.io/clear402/milestone-016/) ·
[Clear payment reception](https://trbouma.github.io/clear/mint-assisted-payment-requests/)
