"""The environment a generated script's process receives (spec 0014, AC-1).

The server's own environment holds API keys, the database password and the
webhook secret, because `.env` is loaded into `os.environ`. A script process gets
only the names listed here, plus what the runner adds for the run.
"""

from __future__ import annotations

import logging
import os
import platform
from collections.abc import Iterable, Mapping

logger = logging.getLogger(__name__)

# Needed to start Node and a browser, and to find the installed Playwright browsers.
_COMMON = {
    "PATH", "TEMP", "TMP", "TMPDIR", "TZ", "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "CI",
    "PLAYWRIGHT_BROWSERS_PATH",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "SSL_CERT_DIR",
}
_WINDOWS = {
    "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS", "USERPROFILE", "USERNAME",
    "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "ALLUSERSPROFILE", "PUBLIC",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
}
_POSIX = {
    "HOME", "USER", "LOGNAME", "SHELL", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY",
    "XDG_RUNTIME_DIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "DBUS_SESSION_BUS_ADDRESS",
}


def script_environment(
    source: Mapping[str, str] | None = None, passthrough: Iterable[str] | None = None
) -> dict[str, str]:
    """The allowed part of `source` (default: this process's environment).

    `passthrough` defaults to the `playwright.env_passthrough` setting. Names
    compare without regard to case, because Windows variable names do and proxy
    variables are written both ways on Linux.
    """
    if source is None:
        source = os.environ
    if passthrough is None:
        passthrough = _configured_passthrough()
    allowed = _COMMON | (_WINDOWS if platform.system() == "Windows" else _POSIX)
    allowed = allowed | {name.strip().upper() for name in passthrough}
    return {name: value for name, value in source.items() if name.upper() in allowed}


def _configured_passthrough() -> list[str]:
    try:
        from backend.config.settings import get_settings

        return get_settings().playwright.env_passthrough
    except Exception:
        logger.warning("playwright.env_passthrough could not be read; no extra variables are passed to scripts")
        return []
