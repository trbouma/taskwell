---
title: Funded Assignments, Metered Intelligence and Subagent Allowances
description: Follow a proposed coffee shop business plan from a prepaid allowance to an itemized report and the change left over.
---

# 005 — What would you spend on a business plan?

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
An optional Qwen pilot now supports one metered answer. Larger budgets
and independently funded helpers remain proposals.

We tested the underlying payment approach with Goose, a coding assistant.
It built an Inference Cost Calculator in six calls using Qwen3 Coder
through OpenRouter. It spent 37,388 of its 38,656 credits and displayed
the balance as it worked. The final **1,268 credits** matched the payment
records.

## Compare the cost before you spend

In the local Taskwell app, open **Rates** and choose **Metered rates**.
The hosted version adds **Compare metered rates** under **Compare rates**
once deployed. Taskwell checks each provider’s service directory first.
For example, [Clear402’s directory](https://compute.safebox.dev/info)
can list metered coding even when it offers no metered text models.
Each offer shows what the provider charges to read your
input and generate its answer.

For example, at one credit per token in both directions, a request with
1,000 input tokens and a 250-token answer would cost **1,250 credits**.
Taskwell uses that same example across models so you can compare prices
without sharing your balance.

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

In a simulation, Taskwell sent a 1,000-credit token. Qwen read 100 tokens
and wrote 60, so the answer cost 160 credits. Taskwell refreshed the 840
credits in change for the next assignment. If the refresh is interrupted,
resume it without paying for the answer again.

[Read the full design](005-funded-assignments-metered-intelligence-and-subagent-allowances.md){ .md-button .md-button--primary }
[Explore funded subagents in Clear402](https://trbouma.github.io/clear402/milestone-022/){ .md-button }
