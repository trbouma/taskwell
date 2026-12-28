---
title: Funded Assignments, Metered Intelligence and Subagent Allowances
description: See how Taskwell paid 2,637 Inference Credits for a Bitcoin Savings Calculator and saved the change for the next assignment.
---

# 005 — What did it cost to build a Bitcoin Savings Calculator?

**2,637 Inference Credits.** In a live Taskwell assignment, Qwen3 Coder
wrote the HTML for a calculator that projects the value of monthly Bitcoin
purchases. The user set a limit of 10,000 credits for one answer.

## The receipt for one answer

Taskwell used Qwen3 Coder through Clear402 and OpenRouter in **Standard
mode**. The model reads and writes small pieces of text called tokens.
For this assignment, each token cost one credit.

| What Qwen did | Tokens | Credits charged |
| --- | ---: | ---: |
| Read the request | 67 | 67 |
| Wrote the answer | 2,570 | 2,570 |
| **Total** | **2,637** | **2,637** |

Standard mode left room for up to 9,287 output tokens within the budget.
Qwen finished after 2,570. The user paid only for what Qwen read and wrote.

## Why did Taskwell reserve 100,000 credits?

Think of paying with a large banknote. Taskwell handed Clear402 one
digital payment token worth 100,000 credits. The spending limit was
10,000 credits. After charging 2,637, Clear402 returned **97,363 credits
in change**.

Taskwell refreshed the change and saved it alongside the 99,120 credits
it had left untouched. The working balance went from **199,120 to
196,483 credits**. Taskwell’s receipt matched Clear402’s, and the whole
remaining balance was available for another assignment.

## What if an assignment takes several steps?

The calculator took one successful call. The following coffee shop
example illustrates a proposed way to budget for a longer assignment.

**“Write a business plan for a coffee shop in Ottawa. Spend up to
25,000 Inference Credits and show me where they went.”**

You have 100,000 credits saved in Taskwell. You want to put a quarter
of them toward this decision and keep the rest for future work. How
many times should the assistant consult a model? You may have no idea.
You already know what you’re willing to spend.

## A report with a receipt

Here’s what a completed assignment could look like. The figures are an
example of the proposed design.

| What Taskwell delivered | Credits spent |
| --- | ---: |
| A plan for the research | 1,850 |
| A neighbourhood market assessment | 3,420 |
| A projection of costs and revenue | 4,230 |
| A finished business plan | 5,100 |
| **Total** | **14,600** |

You keep **10,400 credits** from the assignment. Together with the
75,000 you set aside, that leaves **85,400 credits** for future work.

## Why would each step cost a different amount?

With a fixed price, you know the cost of an answer in advance. With
metered pricing, the service counts how much text the model reads and
writes. Those pieces of text are called tokens. The service publishes
a price for each kind, and you pay in credits.

A short follow-up can still be expensive if the model has to read a
long report again. You could set a second limit of 10,000 credits for
any single request. Every request would also have to fit within what
remains of the 25,000-credit assignment. If the next step won’t fit,
Taskwell would save the work and ask how you want to proceed.

## Could two helpers work at the same time?

Imagine giving a research helper 8,000 credits to study the neighbourhood
and a financial helper 10,000 to work through rent, wages and sales.
That leaves the lead assistant 7,000 to plan the work and write the report.
All three share the original 25,000-credit budget.

Each helper would receive a separate allowance it could spend without
your provider API key. When it finishes, it would send back its findings
and any change. Like cash handed to someone for supplies, a missing
allowance cannot simply be recalled. Taskwell would have to confirm
the return before counting those credits as available again.

## What works today?

Taskwell already supports [prepaid assignments](milestone-002.md),
[comparing offers](milestone-004.md) and recovering interrupted payments
at fixed prices. Hosted fixed-price work has a six-credit limit.
The hosted Qwen pilot supports one metered answer per assignment.
Multi-step metered budgets and independently funded helpers remain proposals.

We tested the underlying payment approach with Goose, a coding assistant.
It built an Inference Cost Calculator in six calls using Qwen3 Coder
through OpenRouter. It spent 37,388 of its 38,656 credits and displayed
the balance as it worked. The final **1,268 credits** matched the payment
records.

## Compare the cost before you spend

In the local Taskwell app, open **Rates** and choose **Metered rates**.
In hosted Taskwell, choose **Compare metered rates** under **Compare rates**. Taskwell checks each provider’s service directory first.
For example, [Clear402’s directory](https://compute.safebox.dev/info)
can list metered coding even when it offers no metered text models.
Providers can set different prices for new input, input they reuse from
their cache and the answer they generate. Taskwell compares offers using
uncached input so the estimate assumes no discount. For a completed
assignment, the receipt shows how much input the provider reused when
it reports separate rates.

For example, at one credit per token in both directions, a request with
1,000 input tokens and a 250-token answer would cost **1,250 credits**.
Taskwell uses that same example across models so you can compare prices
without sharing your balance. With free input and four credits per output
token, the same example costs **1,000 credits**. A 10,000-credit limit
then allows up to 2,500 output tokens in Standard mode.

## Top up once and set a limit for each answer

If you have **99,120 Inference Credits**, you can request another
100,000 by QR. Once paid, your balance is **199,120**. The credits you
already hold don’t reduce the size of your next top-up.

This applies to all six credit types. Each QR request or pasted token
can add up to 100,000 Inference Credits or 1,000 units of another credit.
Taskwell stores up to 100 tokens per credit type. Each call uses one
eligible token, so your total balance can exceed what a model accepts
in a single payment.

Qwen can receive one whole token worth up to 100,000 credits. You choose
how much it can charge, up to **10,000 credits per call**. For example,
if the answer costs 1,250 credits, a 100,000-credit token returns 98,750
in change. Fixed-price models still need tokens of 1,000 credits or less.

## Buy one metered answer

When enabled, choose **Qwen3 Coder** in **New assignment**. Set the most
you’ll spend from one Inference Credit token. Standard mode limits the
reply to fit your budget after allowing for the prompt. For longer
answers, pass-through allows up to **16,384 output tokens**. Both modes
respect your selected limit of at most **10,000 credits**.

If you see a 100,000-credit token reserved for a 2,000-credit answer,
2,000 is the most you can be charged. If Qwen runs out of output tokens,
choose **Cancel and verify release** before starting a shorter assignment.
If only the change refresh is pending, resume that refresh to collect
the change without buying another answer.

[See how the working balance was funded with OakGate](milestone-006.md).

[Read the full design](005-funded-assignments-metered-intelligence-and-subagent-allowances.md){ .md-button .md-button--primary }
[Explore funded subagents in Clear402](https://trbouma.github.io/clear402/milestone-022/){ .md-button }
