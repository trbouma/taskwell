---
title: QR Funding and Nostr Payment Settlement
description: Follow a live 99,000-credit top-up from an OakGate scan to a saved Taskwell balance through Spurline, Clear Brazil and Clear402.
---

# 006 — Where do the credits go when you scan?

You have **120 Inference Credits** in Taskwell. You open OakGate on your
phone, scan the QR code on your laptop and approve **99,000** more.
The code disappears. A moment later, a green checkmark appears and
you have **99,120 credits** ready for your next assignment.

That was our live test. Here’s how the two screens agreed on the result.

## Follow the payment

<figure class="tw-payment" aria-label="Three stages of the OakGate top-up">
  <div>
    <h3>01 · Request 99,000 credits</h3>
    <ol><li>Taskwell<small>Asks for a QR</small></li><li>Clear402<small>Routes the request</small></li><li>Clear Brazil<small>Creates the quote</small></li></ol>
  </div>
  <div>
    <h3>02 · Scan and approve</h3>
    <ol><li>OakGate<small>Sends the credits</small></li><li>Spurline<small>Relays via Nostr</small></li><li>Clear Brazil<small>Settles the payment</small></li></ol>
  </div>
  <div>
    <h3>03 · Collect the token</h3>
    <ol><li>Clear Brazil<small>Releases the token</small></li><li>Clear402<small>Returns the token</small></li><li>Taskwell<small>Saves the credits</small></li></ol>
  </div>
  <figcaption>120 held + 99,000 received = <strong>99,120 available</strong></figcaption>
</figure>

**The QR code is a request.** Clear Brazil, the service that issues these
credits, gives the request a unique reference. Taskwell displays it as
a QR code. Even if someone else asks for exactly 99,000 credits at the
same time, the references tell the two payments apart.

**The payment travels over Nostr.** When you approve, OakGate sends the
credits and reference in an encrypted message. Spurline delivers that
message to Clear Brazil. Clear checks that the credits are genuine,
match the request and haven’t already been spent.

**The green checkmark means Taskwell has saved the credits.** Taskwell
keeps a private collection secret on its server. It uses that secret
through the Clear402 Funding Gateway to collect a fresh digital token
worth 99,000 credits. Someone who photographs the QR code can see the
request but cannot collect the payment with the photo alone.

## Try it with OakGate

1. In [Taskwell](https://taskwell.safebox.dev), select your **Credit balance**.
2. Under **Top up with OakGate**, enter the amount and choose **Show payment QR**.
3. In OakGate, tap **Scan**. Check the credit type, mint and amount before approving once.
4. Wait for the green checkmark and check the updated balance.

!!! note "Already approved the payment?"
    If you see **In transit**, give Taskwell time to finish. If the
    connection drops, use **Check payment** when offered. Check the
    original request before paying again.

## Why this matters for a funded agent

You can give Taskwell purchasing power without giving it control of your
OakGate wallet. Taskwell keeps the token and talks to Clear402. It
doesn’t need to run a Nostr inbox or connect to each mint directly.

Funding the balance and authorizing work are separate decisions.
You can keep 99,120 credits available and set a limit of 2,000 for
one answer. Any change goes back into your working balance.

[Read the technical brief](006-qr-funding-and-nostr-payment-settlement.md){ .md-button .md-button--primary }
[Explore assignment budgets](milestone-005.md){ .md-button }
