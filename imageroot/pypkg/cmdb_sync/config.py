#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Persistent configuration and last-sync state of ns8-cmdb-sync.

The configuration, which holds the destination credentials, is stored in
state/config.json with mode 0600. It is never written to the module
environment (Redis). The last sync summary contains no secrets.
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

CONFIG_FILE = "config.json"
LAST_SYNC_FILE = "last-sync.json"
TIMER_UNIT = "cmdb-sync.timer"


def default_config():
    return {
        "enabled": False,
        "sync_cluster": True,
        "sync_mode": "all",
        "enabled_sources": [],
        "destination": {
            "driver": "glpi",
            "url": "",
            "verify_ssl": True,
            "create_tickets": True,
            "renewal_days": 30,
            "glpi": {
                "app_token": "",
                "user_token": "",
            },
        },
    }


def empty_last_sync():
    return {
        "status": "never",
        "finished_at": "",
        "summary": "",
        "sources": [],
        "counts": {},
        "errors": [],
        "warnings": [],
    }


def state_dir():
    return Path(os.environ.get("AGENT_STATE_DIR") or os.getcwd())


def config_path(base=None):
    return Path(base or state_dir()) / CONFIG_FILE


def last_sync_path(base=None):
    return Path(base or state_dir()) / LAST_SYNC_FILE


def _write_json(path, data, mode):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".cmdb-", dir=str(path.parent))
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            json.dump(data, fp, indent=2, sort_keys=True)
            fp.write("\n")
            fp.flush()
            os.fsync(fp.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if value is None:
        return default
    return bool(value)


def _as_int(value, default=30):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_config(raw):
    """Merge a loaded/request configuration over the defaults."""
    cfg = default_config()
    if not isinstance(raw, dict):
        return cfg
    cfg["enabled"] = _as_bool(raw.get("enabled"), False)
    cfg["sync_cluster"] = _as_bool(raw.get("sync_cluster"), True)
    cfg["sync_mode"] = "selected" if raw.get("sync_mode") == "selected" else "all"
    sources = raw.get("enabled_sources")
    if isinstance(sources, list):
        cfg["enabled_sources"] = [str(s).strip() for s in sources if str(s).strip()]

    dest_raw = raw.get("destination")
    dest = cfg["destination"]
    if isinstance(dest_raw, dict):
        if isinstance(dest_raw.get("driver"), str) and dest_raw["driver"].strip():
            dest["driver"] = dest_raw["driver"].strip().lower()
        if isinstance(dest_raw.get("url"), str):
            dest["url"] = dest_raw["url"].strip().rstrip("/")
        dest["verify_ssl"] = _as_bool(dest_raw.get("verify_ssl"), True)
        dest["create_tickets"] = _as_bool(dest_raw.get("create_tickets"), True)
        dest["renewal_days"] = _as_int(dest_raw.get("renewal_days"), 30)
        glpi_raw = dest_raw.get("glpi")
        if isinstance(glpi_raw, dict):
            if isinstance(glpi_raw.get("app_token"), str):
                dest["glpi"]["app_token"] = glpi_raw["app_token"].strip()
            if isinstance(glpi_raw.get("user_token"), str):
                dest["glpi"]["user_token"] = glpi_raw["user_token"].strip()
    return cfg


def load_config(base=None):
    path = config_path(base)
    try:
        with open(path, encoding="utf-8") as fp:
            raw = json.load(fp)
    except (OSError, ValueError):
        return default_config()
    return normalize_config(raw)


def save_config(config, base=None):
    cfg = normalize_config(config)
    _write_json(config_path(base), cfg, 0o600)
    return cfg


def _valid_url(url):
    if not url or any(ch.isspace() or ord(ch) < 32 for ch in url):
        return False
    try:
        parsed = urlsplit(url)
        parsed.port  # raises ValueError on an invalid port
    except ValueError:
        return False
    return (
        parsed.scheme in ("http", "https")
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
        and not parsed.fragment
    )


def build_config_from_request(request, previous=None):
    """Return (config, None) or (None, (field, error_code)) from a request."""
    cfg = normalize_config(request)
    previous = normalize_config(previous) if previous is not None else default_config()
    dest = cfg["destination"]
    prev_dest = previous["destination"]
    prev_glpi = prev_dest.get("glpi") or {}
    glpi = dest["glpi"]

    # Tokens are write-only in the UI: an empty string keeps the saved one.
    if not glpi["app_token"] and prev_glpi.get("app_token"):
        glpi["app_token"] = prev_glpi["app_token"]
    if not glpi["user_token"] and prev_glpi.get("user_token"):
        glpi["user_token"] = prev_glpi["user_token"]

    for token in (glpi["app_token"], glpi["user_token"]):
        if any(ord(ch) < 32 for ch in token):
            return None, ("token", "invalid_token")

    if dest["url"] and not _valid_url(dest["url"]):
        return None, ("url", "invalid_url")
    try:
        days = int(dest["renewal_days"])
    except (TypeError, ValueError):
        return None, ("renewal_days", "invalid_renewal_days")
    if days < 1 or days > 365:
        return None, ("renewal_days", "invalid_renewal_days")
    dest["renewal_days"] = days

    if cfg["enabled"]:
        if not dest["url"]:
            return None, ("url", "url_required")
        if dest["driver"] == "glpi":
            if not glpi["app_token"]:
                return None, ("app_token", "app_token_required")
            if not glpi["user_token"]:
                return None, ("user_token", "user_token_required")
    return cfg, None


def public_config(config):
    """The configuration for get-configuration and the UI. Never secrets."""
    dest = config.get("destination") or {}
    glpi = dest.get("glpi") or {}
    return {
        "enabled": bool(config.get("enabled")),
        "sync_cluster": bool(config.get("sync_cluster", True)),
        "sync_mode": config.get("sync_mode") if config.get("sync_mode") in ("all", "selected") else "all",
        "enabled_sources": list(config.get("enabled_sources") or []),
        "destination": {
            "driver": dest.get("driver") or "glpi",
            "url": dest.get("url") or "",
            "verify_ssl": bool(dest.get("verify_ssl", True)),
            "create_tickets": bool(dest.get("create_tickets", True)),
            "renewal_days": int(dest.get("renewal_days", 30)),
            "glpi": {
                "app_token_set": bool(glpi.get("app_token")),
                "user_token_set": bool(glpi.get("user_token")),
            },
        },
    }


def load_last_sync(base=None):
    try:
        with open(last_sync_path(base), encoding="utf-8") as fp:
            raw = json.load(fp)
        if isinstance(raw, dict):
            result = empty_last_sync()
            result.update(raw)
            return result
    except (OSError, ValueError):
        pass
    return empty_last_sync()


def save_last_sync(result, base=None):
    _write_json(last_sync_path(base), result, 0o644)
    return result


def _systemctl(*args, check=True):
    proc = subprocess.run(
        ["systemctl", "--user", *args],
        capture_output=True,
        text=True,
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"systemctl --user {' '.join(args)} failed: {detail}")
    return proc


def apply_timer(enabled):
    """Enable or disable the daily sync timer according to configuration."""
    _systemctl("daemon-reload", check=False)
    if enabled:
        _systemctl("enable", "--now", TIMER_UNIT, check=True)
    else:
        _systemctl("disable", "--now", TIMER_UNIT, check=False)
