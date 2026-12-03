"""Prompt templates (``*.md`` next to this module), rendered with ``string.Template``.

``$name`` placeholders are used instead of ``{name}`` so templates can contain JSON braces.
"""

from __future__ import annotations

import hashlib
from functools import cache
from importlib import resources
from string import Template


@cache
def load(name: str) -> str:
    return resources.files(__package__).joinpath(f"{name}.md").read_text(encoding="utf-8")


def render(name: str, **values: str) -> str:
    return Template(load(name)).substitute(**values)


def fingerprint(*names: str) -> str:
    """Hash of the given templates, recorded with every run that used them."""
    digest = hashlib.sha256()
    for name in names:
        digest.update(name.encode())
        digest.update(load(name).encode())
    return digest.hexdigest()[:16]
