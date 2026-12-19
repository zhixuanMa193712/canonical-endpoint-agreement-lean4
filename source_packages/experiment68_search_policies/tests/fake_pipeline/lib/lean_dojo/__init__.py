__version__ = "4.20.0"
import os
from dataclasses import dataclass
from pathlib import Path
from .interaction.dojo import Dojo  # noqa: F401


class LeanGitRepo:
    def __init__(self, url, commit):
        self.url, self.commit = url, commit

    @classmethod
    def from_path(cls, path):
        if not (Path(path) / ".git").exists():
            raise ValueError("not a git repo")
        return cls(str(path), os.environ.get("FAKE_COMMIT", "29dcec074de168ac2bf835a77ef68bbe069194c5"))


@dataclass
class Theorem:
    repo: object
    file_path: str
    full_name: str
