"""Publish the repository briefs alongside the visitor pages."""

from pathlib import Path

from mkdocs.structure.files import File


def on_files(files, config):
    docs = Path(config["docs_dir"]).parent / "docs"
    for name in (
        "001-funded-agent-harness-architecture.md",
        "002-taskwell-in-action.md",
        "003-prepaid-knowledge-work-and-sponsored-intelligence.md",
        "004-provider-independence-credit-acceptance-and-inference-rate-discovery.md",
        "005-funded-assignments-metered-intelligence-and-subagent-allowances.md",
        "006-qr-funding-and-nostr-payment-settlement.md",
        "007-one-user-session-multiple-inference-sessions.md",
        "008-credit-aware-service-discovery.md",
    ):
        brief = docs / name
        content = brief.read_text(encoding="utf-8").replace("](../website/", "](")
        # Deployment guides stay in the repository, outside the published site.
        content = content.replace("](../deploy/", f"]({config.repo_url}/blob/main/deploy/")
        files.append(File.generated(config, brief.name, content=content))
