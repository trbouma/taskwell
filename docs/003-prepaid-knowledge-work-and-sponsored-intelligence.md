# 003 — Prepaid Knowledge Work and Sponsored Intelligence

**Product positioning · Proposed community pilot**

[Visitor overview](../website/milestone-003.md) · [002 — Taskwell in Action](002-taskwell-in-action.md) · [001 — Funded Agent Harness Architecture](001-funded-agent-harness-architecture.md)

## Who Taskwell is for

Focus Taskwell on people who occasionally need a useful piece of work
and want to decide how much to spend before they begin. Start with small
businesses, community organizations and independent professionals. A
good first assignment has a clear audience, fits in a short prompt and
produces a draft the person can evaluate themselves.

| Who has the assignment | What they can ask for | What they must check |
| --- | --- | --- |
| A shop owner | A launch plan for a weekend market stall | Supplier prices, staffing and permissions |
| A community organizer | A volunteer rota and a short public invitation | Availability, venue details and accessibility |
| An independent consultant | A client briefing comparing two options | Assumptions, evidence and the recommendation |

The product should lead with the assignment, the available balance and
the finished work. Users should be able to answer three questions at
any point. What did I ask for? What has it cost so far? What can I do
with the work and the change?

## Two ways to fund the same work

**Prepaid knowledge work** means a person supplies a finite balance,
approves an assignment and pays for the model calls Taskwell uses to
complete it. Unused credits can fund another assignment. Someone with an
occasional need can use the current Clear402 route without opening a model
provider account, managing an API key or buying a recurring subscription.

**Sponsored intelligence** means someone else supplies that purchasing
power. A business association could give each member an allowance to
prepare for a market. Members could choose their own assignments. The
association could set its total distribution in advance and keep its
wallet credentials private.

This extends the [funded agent model](001-funded-agent-harness-architecture.md).
The sponsor transfers credits to the participant. The participant decides
when to put them to work. A bearer token can be spent by whoever holds it.
An intended use such as event planning is a programme objective. The
token alone cannot enforce it, identify the beneficiary or guarantee that
unused value returns to the sponsor.

## A proposed first pilot

Partner with a neighbourhood association to help ten volunteer organizers
prepare for local events. Give each organizer ten Inference Credits for
a total distribution of **100 credits**. Start with a supervised session
where organizers bring a real task and review their own results.

For example, a repair café coordinator needs to schedule six volunteers.
A four-call assignment could leave six credits for a second task, such
as drafting a public invitation. The number of calls varies. An allowance
caps spending without promising a fixed number of finished documents.

| Component | Responsibility in the pilot |
| --- | --- |
| Clear and the participating treasury | The treasury arranges the supply of credits. Clear issues and checks the units. |
| OakGate | The sponsor distributes credits. Participants can use their wallets to issue the tokens they load into Taskwell. |
| Taskwell | The participant approves each assignment. Taskwell plans the work, saves progress and tracks the remaining allowance. |
| Clear402 | Quotes the accepted unit and price, processes each paid request and returns applicable change. The service operator manages upstream provider access. |

Use the existing Clear Brazil Inference Credits route for an initial trial.
A new sponsor-specific unit would require an accepting provider, compatible
terms and a matching Taskwell policy. Creating a unit does not by itself
make it spendable for inference.

## What we have demonstrated

[Milestone 002](002-taskwell-in-action.md) recorded two assignments from a
single ten-credit balance. The weekend plan cost four credits. A coffee
shop business plan cost five, including a recovered final call. One credit
remained. The exercise demonstrated carry-over and payment recovery.
The proposed sponsor distribution and community outcomes are untested.

Today the terminal console accepts a short text assignment and produces
a local Markdown report. The custom workflow buys a plan, one to four
drafts and a synthesis at one credit per call. The ten-credit cap applies
per assignment, including top-ups. The user can retain change, start
another task or cash out a spendable balance. Pending payments must be
resolved before the funds can be reused.

## What the pilot should measure

- **Access.** How many participants can load credits and start a task
  without help? Record where people need assistance.
- **Usefulness.** Ask each participant whether they used the draft, edited
  it or discarded it, and why. Measure credits per useful deliverable
  alongside calls per assignment.
- **Control.** Can participants explain the balance, recognize a pending
  purchase and recover or reuse their change?
- **Repeat use.** How many choose a second assignment with the remaining
  credits? Ask what they chose and whether the allowance was sufficient.

Collect voluntary feedback and aggregate counts. Keep prompts, reports,
tokens and recovery keys out of sponsor reporting. Participants should
know that the gateway and model provider see submitted text and that
local task checkpoints and reports contain plaintext. Use non-sensitive
material and require human review before sharing a draft.

## Development priorities

First, let people revise a draft with a follow-up instruction and see
the cost before approving it. Next, explore user-selected source documents
and exports suitable for sharing, including formatted briefs, spreadsheets
and presentations. Use pilot feedback to decide which formats matter.
The current prototype cannot browse for evidence, read arbitrary files or
submit applications on a participant’s behalf.

Keep the responsibilities separate as the product grows. Taskwell owns
the work and the user experience. Clear402 provides paid access to
inference. Other applications can use the same payment service independently.
