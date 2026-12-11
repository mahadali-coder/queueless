"""The setups of factory/ai-tools/setups.yaml, as the installer, the health check and the
second review use them."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import compat_scorecard

DEFAULT = "claude-code"
LOCAL = "local"         # the family of a model the team serves itself
BY_MODEL = "by-model"   # the family is the provider of the model the team sets (MODEL_VARIABLE)
MODEL_VARIABLE = "OPENCODE_MODEL"               # in .factory/config.env: <provider>/<model>
PROVIDER_MODEL = re.compile(r"([a-z0-9-]+)/\S+")


@dataclass(frozen=True)
class Setup:
    key: str
    needs: str              # the name of its AI tool in factory/tools.yaml
    tool: str               # the tool's name as a person reads it: "Claude Code"
    data_stays: object      # False: what the tool reads goes to a hosted model
    family: str             # who made the model: one word
    reviews: bool           # it has a reviewer driver

    @property
    def local(self) -> bool:
        return self.family == LOCAL


def load(root: Path) -> dict[str, Setup]:
    """Every setup by its key, in the order of the file.

    Raises ValueError (with a sentence for a person) or OSError when the file cannot be used.
    """
    listed = compat_scorecard.load(root)["setups"]
    assert isinstance(listed, list)
    return {str(setup["key"]): Setup(
        key=str(setup["key"]), needs=str(setup["needs"]).strip(), tool=str(setup["tool"]),
        data_stays=setup["data_stays"], family=setup["family"], reviews=setup["reviews"])
        for setup in listed}


def needs(root: Path) -> dict[str, str]:
    """Every setup key, in the order of the file, with the name of the AI tool it needs."""
    return {key: setup.needs for key, setup in load(root).items()}
