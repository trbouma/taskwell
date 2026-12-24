---
title: A funded task
description: Watch a research agent use two prepaid credits, pause for funding and finish a comparison.
---

# A research task with two credits

A community group wants a one-page comparison of two proposals for a
neighbourhood garden. A volunteer supplies both documents and gives the
agent a token worth two Inference Credits. The volunteer keeps five
other credits in a separate wallet.

This example illustrates the proposed Taskwell workflow. Assume each
model call costs one credit and the mint charges no fee.

## Where the allowance goes

| Step | What happens | Agent balance |
| --- | --- | ---: |
| Start | The volunteer supplies a two-credit token. | 2 |
| Read proposal A | The agent buys a summary and receives one credit in change. | 1 |
| Read proposal B | The agent spends the change on the second summary. | 0 |
| Compare | Taskwell saves both summaries and pauses before the third call. | 0 |
| Top up | The volunteer sends one more credit. | 1 |
| Finish | The agent buys the comparison using the saved summaries. | 0 |

The volunteer could stop after the two summaries. Continuing costs one
additional credit. Only the volunteer can decide to move more money out
of the separate wallet.

## What if the connection drops?

Suppose the first payment leaves the computer just before Wi-Fi fails.
Taskwell cannot assume the money is still available. It would check the
original purchase with Clear402 and recover the answer and change if
available. If the outcome remains unclear, it would pause for review.

## What would the volunteer need to protect?

Treat the token like cash. Someone with a copy could spend it first.
Taskwell would keep it out of the model’s instructions and conversation.
The model service still sees the text submitted for analysis, so the
volunteer should use documents they have permission to share.

## Evidence behind the example

In a [live Clear402 SDK test](https://github.com/trbouma/clear402/blob/main/docs/007-clear402-agent-sdk-and-agent-harness-integration.md),
a Python client bought two Mistral answers and stopped locally before a
third call. The sponsor retained five credits. The garden proposals and
the final top-up illustrate what Taskwell would add.

[Explore the proposed design](001-funded-agent-harness-architecture.md){ .md-button }
