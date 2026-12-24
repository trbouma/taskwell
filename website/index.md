---
title: Taskwell
hide:
  - navigation
  - toc
---

<div class="intro" markdown>
<div markdown>
<p class="eyebrow">Taskwell &nbsp; / &nbsp; Mainstay</p>

# Give an agent an allowance.<br>Let it get to work.

**How much can an agent spend?** Give it two credits and it can buy two one-credit answers. The rest of your wallet stays out of reach.

Taskwell is a prepaid AI work assistant for small businesses, community groups and independent professionals. Give it a writing or planning assignment and decide how much to spend.

[Explore Funded Agents](milestone-001.md){ .md-button .md-button--primary }
[Taskwell in Action](milestone-002.md){ .md-button }
</div>

<section class="allowance" aria-label="Simulated research task">
<div class="task-label"><img src="assets/taskwell-logo.svg" width="44" height="44" alt=""> Research task</div>
<h2 id="garden">Compare two garden proposals</h2>
<div aria-live="polite" aria-atomic="true">
<strong id="balance">2 credits left</strong>
<p id="progress">Each summary costs one credit. A comparison costs one more.</p>
</div>
<button type="button" id="advance" hidden>Summarize proposal A</button>
<button type="button" id="restart" hidden>Reset</button>
<small>Simulation only. No payments or AI calls.</small>
</section>
</div>

## How a funded agent works

<div class="steps" markdown>
<div markdown>

### 01 &nbsp; Set the allowance

Choose a task and a price you accept. The prototype uses Clear credits. Bitcoin payments are planned.

</div>
<div markdown>

### 02 &nbsp; Pay for each answer

The agent checks the offer from [Clear402](https://trbouma.github.io/clear402/). On a route that supports change, it can reuse the balance for its next request.

</div>
<div markdown>

### 03 &nbsp; Decide whether to continue

If the next answer costs more than the remaining balance, the agent pauses. Keep the work so far or add funds to finish.

</div>
</div>

## Give it your own assignment

Try the [Taskwell terminal console](https://github.com/trbouma/taskwell#run-the-terminal-console)
on your Mac. Ask it to plan a book fair, draft a newsletter or compare
two ideas. Save your assignment for free, then choose how many Inference
Credits to give it. Once you confirm, the agent buys a plan, drafts and
a final answer for three to six credits in total. You can pause between
calls and return to the same task later.

Choose **Top Up** to add credits from OakGate without first cashing out.
With one credit left after a task, you can add up to nine for the next
one. The console shows the new balance before you confirm.

## One balance, two assignments

In a live test, a weekend plan used four credits. We chose **Next task**
and used the same **working balance** for a coffee shop business plan.
When the final answer stalled, Taskwell kept the drafts and resumed the
purchase. Both reports were complete with one credit left.

[See how Taskwell recovered the payment](milestone-002.md){ .md-button }
[Walk through the garden example](funded-task.md){ .md-button }

## Who pays for the work?

You can fund your own assignment, or someone else can give you an
allowance. Imagine a neighbourhood association helping volunteers plan
events. Each organizer chooses the work while the association decides
how many credits to distribute.

[Explore prepaid work and sponsored intelligence](milestone-003.md){ .md-button }

## Where Taskwell fits

[Mainstay](https://mainstay.safebox.dev/product-family/) brings together independent projects. [Clear](https://trbouma.github.io/clear/) issues credits. Clear402 accepts payment for AI services. [SmartThing](https://smartthing.safebox.dev/) shows how a physical device can buy a briefing from its own allowance. Taskwell applies that idea to software agents.

The [Clear402 Python client](https://github.com/trbouma/clear402/tree/main/sdk) has already demonstrated payments and change. The [Taskwell CLI prototype](https://github.com/trbouma/taskwell#community-barbecue-prototype) uses LangGraph to plan a community barbecue with a ten-credit allowance.
