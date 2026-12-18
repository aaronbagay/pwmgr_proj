"""Git-backed sync for the encrypted vault file.

The vault is a single encrypted blob, so it cannot be merged. Sync therefore only
ever fast-forwards: if both sides changed, ``SyncConflict`` is raised and nothing is
overwritten; the user decides which copy to keep. Only the vault file is staged or
committed, never anything else in the repository.
"""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path


class SyncError(Exception):
    """Sync could not complete."""


class SyncConflict(SyncError):
    """Both the local and the remote vault changed; resolve manually."""


@dataclass(frozen=True)
class SyncResult:
    committed: bool
    pulled: bool
    pushed: bool
    message: str


def _git(repo: Path, *args: str, check: bool = True, timeout: float = 60) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",  # never hang waiting for credentials
        "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh") + " -o BatchMode=yes",
        "LC_ALL": "C",
    }
    try:
        proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                              timeout=timeout, env=env)
    except FileNotFoundError:
        raise SyncError("git is not installed") from None
    except subprocess.TimeoutExpired:
        raise SyncError(f"git {args[0]} timed out") from None
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise SyncError(f"git {args[0]} failed: {detail}")
    return proc


def sync(path) -> SyncResult:
    """Commit the vault file, then fast-forward pull and push. Raises ``SyncError``."""
    path = Path(path)
    repo, name = path.parent, path.name
    if not path.is_file():
        raise SyncError(f"vault file not found: {path}")
    inside = _git(repo, "rev-parse", "--is-inside-work-tree", check=False)
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        raise SyncError(f"{repo} is not a git repository (run 'git init' there first)")

    committed = False
    if _git(repo, "status", "--porcelain", "--", name).stdout.strip():
        _git(repo, "add", "--", name)
        _git(repo, "commit", "-m", "Update vault", "--", name)  # pathspec: this file only
        committed = True

    remotes = _git(repo, "remote").stdout.split()
    if not remotes:
        msg = "Committed locally; no remote configured." if committed else \
            "Nothing to commit; no remote configured."
        return SyncResult(committed, False, False, msg)
    if _git(repo, "rev-parse", "--verify", "HEAD", check=False).returncode != 0:
        return SyncResult(False, False, False, "Nothing to sync yet.")

    _git(repo, "fetch")
    upstream = _git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", check=False)
    if upstream.returncode != 0:  # branch not published yet
        _git(repo, "push", "-u", remotes[0], "HEAD")
        return SyncResult(committed, False, True, "Synced: " + ("committed, " if committed else "") + "pushed.")

    ahead, behind = (int(n) for n in _git(repo, "rev-list", "--left-right", "--count", "HEAD...@{u}").stdout.split())
    if ahead and behind:
        raise SyncConflict(
            "Both this copy and the remote vault changed, so they cannot be merged. "
            "Nothing was overwritten. Keep one copy and reset the other with git.")
    pulled = pushed = False
    if behind:
        _git(repo, "merge", "--ff-only", "@{u}")
        pulled = True
    if ahead:
        _git(repo, "push")
        pushed = True

    parts = [label for flag, label in ((committed, "committed"), (pulled, "pulled changes"),
                                       (pushed, "pushed")) if flag]
    return SyncResult(committed, pulled, pushed,
                      "Synced: " + ", ".join(parts) + "." if parts else "Already up to date.")
