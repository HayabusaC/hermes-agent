"""The working directory a messaging platform's sessions are minted with.

``platforms.<name>.workspace`` (an absolute or ``~`` path): a session's Desktop project is
derived from its stored ``cwd``, and platform sessions are otherwise created without one —
every Slack/Telegram conversation then piles into the synthetic "Home" bucket instead of a
project. Unset (the default) keeps the historical NULL cwd, so single-profile installs and
every platform that does not opt in are byte-identical to before.
"""
import logging
import os


def platform_workspace(runner, platform):
    """The configured workspace directory for *platform*, or None when unset/unusable."""
    config = getattr(runner, "config", None)
    platform_cfg = (getattr(config, "platforms", None) or {}).get(platform)
    raw = str((getattr(platform_cfg, "extra", None) or {}).get("workspace") or "").strip()
    if not raw:
        return None
    path = os.path.abspath(os.path.expanduser(raw))
    if not os.path.isdir(path):
        logging.getLogger(__name__).warning(
            "platform %s workspace is not a directory, keeping the session cwd unset: %s",
            getattr(platform, "value", platform), path)
        return None
    return path
