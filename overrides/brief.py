"""Publish the repository brief alongside the visitor pages."""

from pathlib import Path

from mkdocs.structure.files import File


def on_files(files, config):
    brief = Path(config["docs_dir"]).parent / "docs/001-funded-agent-harness-architecture.md"
    content = brief.read_text(encoding="utf-8").replace("](../website/", "](")
    files.append(File.generated(config, brief.name, content=content))
