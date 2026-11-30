"""What `decouvrir-homelab` leaves out, declared by the deployment (docs/adr/0092, « Exclusions »).

`PIPELINES_DISCOVERY_IGNORE` is a comma-separated list of `<target>:<glob>`:

* `network:<glob>` and `volume:<glob>` — the Docker name;
* `service:<glob>` — `project/service` as the flow names it, `-` for a container outside a stack;
* `image:<glob>` — the image repository; a service of that image is left out whole.

A glob is matched by `fnmatch.fnmatchcase` — case-sensitive, over the whole name, never a regular
expression. Read strictly, at the worker's start: an unknown target, an empty glob, an empty item
or a blank inside a glob is refused, and the message names the variable. Pure: no clock, no
socket, and no import of the settings it validates.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Final, Literal

VARIABLE: Final = "PIPELINES_DISCOVERY_IGNORE"
Target = Literal["network", "volume", "service", "image"]
TARGETS: Final[tuple[Target, ...]] = ("network", "volume", "service", "image")


class IgnoreSyntaxError(ValueError):
    """`PIPELINES_DISCOVERY_IGNORE` does not read; the message names it and what is wrong."""


@dataclass(frozen=True)
class IgnoreRule:
    target: Target
    glob: str

    def __str__(self) -> str:
        return f"{self.target}:{self.glob}"

    def matches(self, target: Target, name: str) -> bool:
        return target == self.target and fnmatchcase(name, self.glob)


def parse_ignore(value: str | Iterable[str]) -> tuple[IgnoreRule, ...]:
    """The rules of `value`, in order; blank is none. `IgnoreSyntaxError` on anything else."""
    if isinstance(value, str):
        if not value.strip():
            return ()
        items: list[str] = value.split(",")
    else:
        items = list(value)
    return tuple(_rule(item.strip()) for item in items)


def _rule(item: str) -> IgnoreRule:
    if not item:
        msg = f"{VARIABLE}: an empty item (two commas, or one at an end)"
        raise IgnoreSyntaxError(msg)
    target, colon, glob = item.partition(":")
    if not colon or target not in TARGETS:
        msg = (
            f"{VARIABLE}: {item!r} does not start with a known target "
            f"({', '.join(TARGETS)}) followed by ':'"
        )
        raise IgnoreSyntaxError(msg)
    if not glob.strip():
        msg = f"{VARIABLE}: {item!r} has an empty pattern"
        raise IgnoreSyntaxError(msg)
    if any(character.isspace() for character in glob):
        msg = f"{VARIABLE}: {item!r} holds a blank, which no Docker name does"
        raise IgnoreSyntaxError(msg)
    return IgnoreRule(target, glob)
