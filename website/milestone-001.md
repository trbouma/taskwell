---
title: Funded Agent Harness Architecture
description: See how Taskwell would keep an agent’s work separate from the money it spends, and what happens when a task pauses.
---

# 001 — Funded Agents

**Give an agent a task and a budget.** A volunteer wants to compare two
garden proposals. They can give an agent just enough to summarize each
proposal and decide later whether to pay for a comparison.

[Walk through the two-credit example](funded-task.md){ .md-button .md-button--primary }

## What does a harness do?

A harness is the software that runs the agent. Taskwell remembers
what the volunteer asked for, which steps finished and what still needs
doing. LangGraph coordinates those steps. The Clear402 Python client
handles purchases and keeps the payment token out of the conversation.

## The first prototype

The command-line prototype asks Mistral Small to plan a barbecue for 50.
The event has a $1,000 budget. The agent has a separate allowance of
ten Inference Credits. Mistral decides how to group the work and reviews
the drafts. Taskwell saves the plan between purchases. Only the model
calls cost credits. The agent cannot order supplies.

## Bring your own funds

The prototype supports Clear credits. The remaining options are planned.

| Choice | How a request gets paid |
| --- | --- |
| Clear credits | The agent checks that the service accepts the issuer and type of credit. |
| Cashu sats | The agent checks the bitcoin price and any mint fee before spending. |
| Provider API key | The provider bills the selected account under its own terms. |

You would choose one method at the start. Running out of prepaid funds
would never silently switch the agent to your provider account.

## Two reasons to pause

**The allowance ran out.** You decide whether to add funds. A saved
checkpoint lets the agent continue with the work it already has.

**The connection dropped during payment.** The agent checks the original
purchase before it spends again. If the result is unclear, it waits for
review. Sending more money would not resolve the uncertainty.

## What has been demonstrated?

A [live Clear402 test](https://github.com/trbouma/clear402/blob/main/docs/007-clear402-agent-sdk-and-agent-harness-integration.md)
bought two answers using two credits. The client stopped a third request
even though its sponsor still had five credits. Taskwell’s offline tests simulate a restart and a top-up after a run exhausts its starting allowance.

[Read the full architecture](001-funded-agent-harness-architecture.md){ .md-button }
[See Taskwell in Action](milestone-002.md){ .md-button }
