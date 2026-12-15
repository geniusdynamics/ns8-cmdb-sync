#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""GLPI destination driver (REST API /apirest.php, GLPI 10/11/12).

The driver uses the legacy REST API because it is available in GLPI 11
(shipped by ns8-glpi) and still supported by GLPI 12. Authentication uses an
Application token (App-Token) and a dedicated service account user token.
"""

import sys

from .base import BaseDestination, DestinationError
from ..contract import (
    days_until,
    format_comment,
    normalize_date,
    normalize_itemtype,
)

TICKET_OPEN_STATUSES = (1, 2, 3, 4)  # new, assigned, planned, waiting
TICKET_TITLE_MAX = 255
TICKET_PREFIX_MAX = 200


class GLPIDestination(BaseDestination):
    name = "glpi"

    def __init__(self, config):
        super().__init__(config)
        url = (config.get("url") or "").strip().rstrip("/")
        if not url:
            raise DestinationError("GLPI destination URL is not configured")
        self.base_url = url if url.endswith("/apirest.php") else f"{url}/apirest.php"
        glpi_cfg = config.get("glpi") or {}
        self.app_token = (glpi_cfg.get("app_token") or "").strip()
        self.user_token = (glpi_cfg.get("user_token") or "").strip()
        self.session_token = None
        self.supplier_cache = {}
        self.item_cache = {}

    # ------------------------------------------------------------------ HTTP
    def _request(self, method, endpoint, params=None, payload=None, headers=None, retry_auth=True):
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        req_headers = {}
        if self.app_token:
            req_headers["App-Token"] = self.app_token
        if self.session_token:
            req_headers["Session-Token"] = self.session_token
        if headers:
            req_headers.update(headers)
        try:
            return self.http_json(method, url, headers=req_headers, params=params, payload=payload)
        except DestinationError as exc:
            if retry_auth and exc.status == 401 and self.session_token and endpoint != "initSession":
                self._init_session()
                return self._request(method, endpoint, params, payload, headers, retry_auth=False)
            raise

    def _init_session(self):
        response = self.http_json(
            "GET",
            f"{self.base_url}/initSession",
            headers={
                "App-Token": self.app_token,
                "Authorization": f"user_token {self.user_token}",
            },
        )
        token = response.get("session_token") if isinstance(response, dict) else None
        if not token:
            raise DestinationError("GLPI initSession did not return a session token")
        self.session_token = token

    def connect(self):
        if not self.app_token or not self.user_token:
            raise DestinationError("GLPI destination requires App-Token and User-Token")
        self.reset_stats()
        self.supplier_cache = {}
        self.item_cache = {}
        self._init_session()

    def close(self):
        if not self.session_token:
            return
        try:
            self.http_json(
                "GET",
                f"{self.base_url}/killSession",
                headers={"App-Token": self.app_token, "Session-Token": self.session_token},
            )
        except Exception as exc:  # noqa: BLE001 - closing must not fail the run
            print(f"Warning: cannot close the GLPI session: {exc}", file=sys.stderr)
        finally:
            self.session_token = None

    # -------------------------------------------------------------- lookups
    def _find_by_name(self, itemtype, name):
        key = (itemtype, name.strip().lower())
        if key in self.item_cache:
            return self.item_cache[key]
        response = self._request(
            "GET",
            itemtype,
            params={
                "searchText[name]": name,
                "range": "0-200",
                "get_hateoas": "0",
                "expand_dropdowns": "0",
            },
        )
        found = None
        if isinstance(response, list):
            target = name.strip().lower()
            matches = []
            for item in response:
                if not isinstance(item, dict):
                    continue
                if str(item.get("name") or "").strip().lower() == target:
                    matches.append(item)
            if matches:
                matches.sort(key=lambda item: int(item.get("id") or 0))
                found = matches[0]
        elif response is not None:
            raise DestinationError(f"GLPI returned an unexpected answer searching {itemtype} {name!r}")
        self.item_cache[key] = found
        return found

    # ------------------------------------------------------------ suppliers
    def sync_supplier(self, name):
        name = (name or "").strip()
        if not name:
            return 0
        if name.lower() in self.supplier_cache:
            return self.supplier_cache[name.lower()]
        existing = self._find_by_name("Supplier", name)
        if existing:
            supplier_id = int(existing["id"])
            self.stats["suppliers_existing"] += 1
        else:
            created = self._request("POST", "Supplier", payload={"input": {"name": name}})
            supplier_id = int((created or {}).get("id") or 0)
            if supplier_id <= 0:
                raise DestinationError(f"GLPI did not create the supplier {name!r}")
            self.stats["suppliers_created"] += 1
            self.item_cache[("Supplier", name.lower())] = {"id": supplier_id, "name": name}
        self.supplier_cache[name.lower()] = supplier_id
        return supplier_id

    # --------------------------------------------------------------- assets
    def _prepare_fields(self, asset, label):
        itemtype, unknown = normalize_itemtype(asset.get("itemtype"), fallback="Appliance")
        attributes = asset.get("attributes") if isinstance(asset.get("attributes"), dict) else {}
        consumed = []
        fields = {}

        # Native fields that exist on the GLPI item types.
        if itemtype in ("Computer", "NetworkEquipment", "Appliance"):
            serial = attributes.get("serial")
            if serial is not None and str(serial).strip():
                fields["serial"] = str(serial).strip()
                consumed.append("serial")

        native_expiration = itemtype in ("Domain", "Certificate")
        fields["comment"] = format_comment(
            asset,
            label,
            consumed_attr_keys=consumed,
            unknown_itemtype=unknown,
            include_supplier=True,
            include_expiration=not native_expiration,
        )
        if native_expiration:
            # Always send the field so a previously set expiration can be
            # cleared; GLPI converts null to SQL NULL for date fields.
            fields["date_expiration"] = normalize_date(asset.get("date_expiration"))
        if itemtype == "Domain":
            fields["is_active"] = 1
        return itemtype, fields

    @staticmethod
    def _changed(existing, key, value):
        current = existing.get(key)
        if key == "date_expiration":
            old = str(current or "").strip()[:10]
            new = str(value or "").strip()[:10]
            return old != new
        if key == "is_active":
            try:
                return int(current or 0) != int(value or 0)
            except (TypeError, ValueError):
                return True
        old = "" if current is None else str(current).replace("\r\n", "\n")
        new = "" if value is None else str(value).replace("\r\n", "\n")
        return old != new

    def sync_asset(self, asset, label):
        itemtype, fields = self._prepare_fields(asset, label)
        name = (asset.get("name") or "").strip()
        if not name:
            raise DestinationError("asset name is empty")

        supplier = (asset.get("supplier") or "").strip()
        if supplier:
            # GLPI 11 Domain/Certificate have no supplier field: the supplier
            # record is created and its name is kept in the comment.
            self.sync_supplier(supplier)

        existing = self._find_by_name(itemtype, name)
        if existing:
            item_id = int(existing["id"])
            changes = {key: value for key, value in fields.items() if self._changed(existing, key, value)}
            if changes:
                self._request("PUT", f"{itemtype}/{item_id}", payload={"input": changes})
                self.stats["assets_updated"] += 1
            else:
                self.stats["assets_unchanged"] += 1
            updated = dict(existing)
            updated.update(fields)
            updated["id"] = item_id
            updated["name"] = existing.get("name") or name
            self.item_cache[(itemtype, name.lower())] = updated
        else:
            payload = {"input": {"name": name, **fields}}
            created = self._request("POST", itemtype, payload=payload)
            item_id = int((created or {}).get("id") or 0)
            if item_id <= 0:
                raise DestinationError(f"GLPI did not create the {itemtype} {name!r}")
            self.stats["assets_created"] += 1
            record = {"id": item_id, "name": name, **fields}
            self.item_cache[(itemtype, name.lower())] = record

        expiration = normalize_date(asset.get("date_expiration"))
        if self.create_tickets and asset.get("alert_on_expiry") and expiration:
            remaining = days_until(expiration)
            if remaining is not None and remaining <= self.renewal_days:
                self._ensure_renewal_ticket(itemtype, item_id, name, expiration, remaining, label, asset)
        return item_id

    # --------------------------------------------------------------- tickets
    def _ensure_renewal_ticket(self, itemtype, item_id, name, expiration, days_left, label, asset):
        prefix = f"[NS8 CMDB] Renewal {itemtype}: {name}"
        if len(prefix) > TICKET_PREFIX_MAX:
            prefix = prefix[:TICKET_PREFIX_MAX].rstrip()
        response = self._request(
            "GET",
            "Ticket",
            params={
                "searchText[name]": prefix,
                "range": "0-200",
                "get_hateoas": "0",
                "expand_dropdowns": "0",
            },
        )
        if isinstance(response, list):
            for ticket in response:
                if not isinstance(ticket, dict):
                    continue
                ticket_name = str(ticket.get("name") or "")
                status = ticket.get("status")
                try:
                    status = int(status)
                except (TypeError, ValueError):
                    status = 0
                if status in TICKET_OPEN_STATUSES and prefix in ticket_name:
                    self.stats["tickets_existing"] += 1
                    return

        title = f"{prefix} expires on {expiration}"
        if len(title) > TICKET_TITLE_MAX:
            title = title[:TICKET_TITLE_MAX].rstrip()
        provenance = f"{label} | {asset.get('external_id', '')}"
        supplier = (asset.get("supplier") or "").strip()
        lines = [
            "Automated renewal reminder from NS8 CMDB Sync.",
            "",
            f"Asset type: {itemtype}",
            f"Asset: {name}",
            f"Expiration date: {expiration}",
            f"Days remaining: {days_left}",
            f"Source: {provenance}",
        ]
        if supplier:
            lines.append(f"Supplier: {supplier}")
        lines.append("")
        lines.append("Please review and renew this asset before it expires.")
        payload = {
            "input": {
                "name": title,
                "content": "\n".join(lines),
                "type": 2,  # demand / request
                "status": 1,
                "urgency": 4 if days_left <= 7 else 3,
                "items_id": {itemtype: [item_id]},
            }
        }
        created = self._request("POST", "Ticket", payload=payload)
        ticket_id = int((created or {}).get("id") or 0)
        if ticket_id <= 0:
            raise DestinationError(f"GLPI did not create the renewal ticket for {itemtype} {name!r}")
        self.stats["tickets_created"] += 1
