"""
shared/token_capture.py — opt-in capture of the platform's FHIR token for evals.

Prompt Opinion sends a short-lived (about 60 min) FHIR access token in the A2A
request metadata each time it calls the agent. The eval runner needs that
token as EVAL_FHIR_TOKEN. Set

    CAPTURE_FHIR_TOKEN_FILE=~/.config/claims-agent/fhir_token

and the agent writes the token from each authorized request to that file.

Safety rules (any failure means the token is NOT written):
  - off unless CAPTURE_FHIR_TOKEN_FILE is set
  - the path must not be inside this repository or inside any git work tree,
    so the file cannot be committed
  - the parent directory must already exist; the target must not be a symlink
  - the file is created with mode 600 and replaced atomically
  - the token is never logged (only the path and the fact it was written)
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

ENV_VAR = "CAPTURE_FHIR_TOKEN_FILE"
REPO_ROOT = Path(__file__).resolve().parent.parent


def _inside_git_work_tree(path: Path) -> Optional[Path]:
    """Return the work-tree root if *path* (or any parent) contains .git."""
    for parent in [path, *path.parents]:
        if (parent / ".git").exists():
            return parent
    return None


def resolve_capture_path(raw: Optional[str] = None) -> tuple[Optional[Path], Optional[str]]:
    """
    Validate the configured capture path.

    Returns (path, None) if it is safe to write, or (None, reason) if not.
    (None, None) means capture is disabled.
    """
    raw = os.getenv(ENV_VAR, "") if raw is None else raw
    raw = raw.strip()
    if not raw:
        return None, None

    target = Path(raw).expanduser()
    if not target.is_absolute():
        return None, f"{ENV_VAR} must be an absolute path (or start with ~)"

    parent = target.parent
    if not parent.is_dir():
        return None, f"directory {parent} does not exist; create it first (mkdir -p, chmod 700)"
    parent = parent.resolve()
    target = parent / target.name

    if target.is_symlink():
        return None, f"{target} is a symlink; refusing to write through it"
    if target.exists() and not target.is_file():
        return None, f"{target} exists and is not a regular file"

    if parent == REPO_ROOT or REPO_ROOT in parent.parents:
        return None, f"{target} is inside this repository; choose a path outside it"
    git_root = _inside_git_work_tree(parent)
    if git_root is not None:
        return None, f"{target} is inside the git work tree {git_root}; choose a path outside any repository"

    return target, None


def capture_fhir_token(token: Optional[str]) -> bool:
    """
    Write *token* to CAPTURE_FHIR_TOKEN_FILE if capture is enabled and the path
    is safe. Never raises and never logs the token. Returns True if written.
    """
    target, problem = resolve_capture_path()
    if target is None:
        if problem:
            logger.warning("fhir_token_capture_skipped reason=%s", problem)
        return False
    if not token:
        logger.info("fhir_token_capture_skipped reason=request carried no fhirToken")
        return False

    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, token.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, target)
        os.chmod(target, 0o600)
    except Exception as exc:  # never let capture break a request
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        logger.warning("fhir_token_capture_failed path=%s error=%s", target, type(exc).__name__)
        return False

    logger.info("fhir_token_captured path=%s mode=600 (token not logged)", target)
    return True
