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

A harness is the software that runs the agent. Taskwell would remember
what the volunteer asked for, which steps finished and what still needs
doing. LangGraph would coordinate those steps. The Clear402 Python client
would handle purchases and keep the payment token out of the conversation.

## Bring your own funds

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
even though its sponsor still had five credits. The next step for Taskwell
is to demonstrate a complete task that survives a restart and resumes
after a top-up.

[Read the full architecture](001-funded-agent-harness-architecture.md){ .md-button }
