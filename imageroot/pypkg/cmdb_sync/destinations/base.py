#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Base destination driver and shared HTTP helper."""

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod


class DestinationError(RuntimeError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if value is None:
        return default
    return bool(value)


class BaseDestination(ABC):
    """Interface implemented by every CMDB destination driver."""

    name = "base"

    def __init__(self, config):
        self.config = config or {}
        self.verify_ssl = _as_bool(self.config.get("verify_ssl"), True)
        self.create_tickets = _as_bool(self.config.get("create_tickets"), True)
        try:
            self.renewal_days = int(self.config.get("renewal_days", 30))
        except (TypeError, ValueError):
            self.renewal_days = 30

        self.ssl_ctx = ssl.create_default_context()
        if not self.verify_ssl:
            self.ssl_ctx.check_hostname = False
            self.ssl_ctx.verify_mode = ssl.CERT_NONE
        else:
            # NS8 nodes can be Debian or Rocky: include their system CA bundle
            # even when the agent Python has a different compiled trust path.
            for bundle in ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"):
                try:
                    self.ssl_ctx.load_verify_locations(cafile=bundle)
                except (OSError, ssl.SSLError):
                    pass
        self.opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=self.ssl_ctx))
        self.stats = self._new_stats()

    @staticmethod
    def _new_stats():
        return {
            "suppliers_created": 0,
            "suppliers_existing": 0,
            "assets_created": 0,
            "assets_updated": 0,
            "assets_unchanged": 0,
            "tickets_created": 0,
            "tickets_existing": 0,
        }

    def reset_stats(self):
        self.stats = self._new_stats()

    def http_json(self, method, url, headers=None, params=None, payload=None, timeout=30):
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        req_headers = {"Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        data = None
        if payload is not None:
            req_headers.setdefault("Content-Type", "application/json")
            data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                body = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            detail = body
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict) and parsed.get("message"):
                    detail = str(parsed["message"])
                elif isinstance(parsed, list) and parsed:
                    messages = []
                    for entry in parsed:
                        if isinstance(entry, dict) and entry.get("message"):
                            messages.append(str(entry["message"]))
                    if messages:
                        detail = "; ".join(messages)
            except ValueError:
                pass
            raise DestinationError(
                f"{method} {url} failed with HTTP {exc.code}: {detail[:500]}",
                status=exc.code,
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise DestinationError(f"{method} {url} failed: {reason}") from exc
        if not body:
            return None
        try:
            return json.loads(body)
        except ValueError as exc:
            raise DestinationError(f"{method} {url} returned invalid JSON: {body[:200]}") from exc

    @abstractmethod
    def connect(self):
        """Authenticate or validate connectivity before syncing."""

    @abstractmethod
    def close(self):
        """Release resources (API session, connection)."""

    @abstractmethod
    def sync_supplier(self, name):
        """Ensure a supplier exists in the destination; return its local ID or 0."""

    @abstractmethod
    def sync_asset(self, asset, label):
        """Create or update an asset and trigger renewal alerts if configured."""
