<p align="center">
  <img src="assets/taskwell-logo.svg" width="144" alt="Taskwell">
</p>

# Taskwell

**Give an agent an allowance.**<br>
**Let it get to work.**

Taskwell is part of the [Mainstay family](https://mainstay.safebox.dev/product-family/).
It explores how a software agent can pay [Clear402](https://trbouma.github.io/clear402/)
for an answer, keep the change and pause when its allowance runs out.

[Visitor introduction](website/index.md) · [001 — Funded Agent Harness Architecture](docs/001-funded-agent-harness-architecture.md) · [A funded task](website/funded-task.md)

## What can I try?

The [homepage](website/index.md) includes a browser simulation. Give an
agent two credits to compare two garden proposals. Once it spends the
second credit, you decide whether to fund the comparison. No real tokens
or model calls are involved.

**Status** — Architecture and documentation. The Python harness and CLI
are planned. [Milestone 001](website/milestone-001.md) explains what the
first prototype will test.

| Planned option | How the agent pays |
| --- | --- |
| Clear credits | Send a token from an accepted issuer and keep any change. |
| Cashu sats | Check the bitcoin price and mint fee against the sponsor’s limits. |
| Provider API key | Use a selected provider account under its billing rules. |

## Preview the documentation

Use Poetry 1.8.2 and Python 3.12 or 3.13. From the repository root, run

```sh
poetry install --only docs --no-root
poetry run mkdocs build --strict
poetry run mkdocs serve
```

Open [the local preview](http://127.0.0.1:8000/). Visitor pages live in
`website/`. The build includes the original brief from `docs/` so the
website and repository share one technical specification.

## Publication

The documentation workflow checks pull requests and builds the site on
pushes to main. With GitHub Pages configured to use GitHub Actions,
the main branch deploys to https://trbouma.github.io/taskwell/.
