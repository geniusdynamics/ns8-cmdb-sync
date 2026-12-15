#!/usr/bin/env python3

#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "imageroot" / "pypkg"))

from cmdb_sync import config as cfgmod  # noqa: E402
from cmdb_sync import contract  # noqa: E402
from cmdb_sync.destinations import get_destination  # noqa: E402
from cmdb_sync.destinations.glpi import GLPIDestination  # noqa: E402
from cmdb_sync.engine import run_sync  # noqa: E402
from cmdb_sync.sources.cluster import collect_cluster_payload  # noqa: E402


class FakeRedis:
    def __init__(self, hashes=None, strings=None, sets=None, keys=None):
        self.hashes = hashes or {}
        self.strings = strings or {}
        self.sets = sets or {}
        self.keys = keys or []

    def hget(self, key, field):
        return (self.hashes.get(key) or {}).get(field)

    def hgetall(self, key):
        return dict(self.hashes.get(key) or {})

    def get(self, key):
        return self.strings.get(key)

    def smembers(self, key):
        return set(self.sets.get(key) or set())

    def scan_iter(self, match=None):
        return iter(list(self.keys))


class MockGLPI:
    """Small in-memory GLPI REST API server for tests."""

    def __init__(self, app_token="app-token", user_token="user-token"):
        self.app_token = app_token
        self.user_token = user_token
        self.items = {}
        self.next_id = 1
        self.requests = []
        self.sessions = set()
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _reply(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _auth(self, init=False):
                headers = {k.lower(): v for k, v in self.headers.items()}
                if headers.get("app-token") != outer.app_token:
                    self._reply(401, {"message": "bad app token"})
                    return False
                if init:
                    if headers.get("authorization") != f"user_token {outer.user_token}":
                        self._reply(401, {"message": "bad user token"})
                        return False
                elif headers.get("session-token") not in outer.sessions:
                    self._reply(401, {"message": "bad session"})
                    return False
                return True

            def do_GET(self):
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query)
                path = parsed.path.lstrip("/")
                with outer.lock:
                    outer.requests.append(("GET", path, query, None))
                if path == "apirest.php/initSession":
                    if not self._auth(init=True):
                        return
                    token = "session-1"
                    outer.sessions.add(token)
                    self._reply(200, {"session_token": token})
                    return
                if not self._auth():
                    return
                if path == "apirest.php/killSession":
                    outer.sessions.discard(
                        {k.lower(): v for k, v in self.headers.items()}.get("session-token")
                    )
                    self._reply(200, {})
                    return
                if path.startswith("apirest.php/"):
                    itemtype = path.split("/")[1]
                    items = outer.items.get(itemtype, [])
                    needle = ""
                    for key, values in query.items():
                        if key == "searchText[name]":
                            needle = (values[0] if values else "").lower()
                    found = [
                        dict(item)
                        for item in items
                        if needle in str(item.get("name") or "").lower()
                    ]
                    found.sort(key=lambda x: x["id"])
                    self._reply(200, found)
                    return
                self._reply(404, {"message": "not found"})

            def do_POST(self):
                if not self._auth():
                    return
                path = urlsplit(self.path).path.lstrip("/")
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                with outer.lock:
                    outer.requests.append(("POST", path, {}, payload))
                if not path.startswith("apirest.php/"):
                    self._reply(404, {"message": "not found"})
                    return
                itemtype = path.split("/")[1]
                item = dict(payload.get("input") or {})
                with outer.lock:
                    item["id"] = outer.next_id
                    outer.next_id += 1
                    if itemtype in ("Domain", "Certificate") and item.get("date_expiration"):
                        # GLPI returns timestamps for Domain.date_expiration.
                        item["date_expiration"] = f"{item['date_expiration']} 00:00:00"
                    outer.items.setdefault(itemtype, []).append(item)
                self._reply(201, {"id": item["id"], "message": ""})

            def do_PUT(self):
                if not self._auth():
                    return
                parsed = urlsplit(self.path)
                path = parsed.path.lstrip("/")
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                with outer.lock:
                    outer.requests.append(("PUT", path, {}, payload))
                parts = path.split("/")
                if len(parts) != 3 or parts[0] != "apirest.php":
                    self._reply(404, {"message": "not found"})
                    return
                itemtype, item_id = parts[1], int(parts[2])
                changes = dict(payload.get("input") or {})
                with outer.lock:
                    for item in outer.items.get(itemtype, []):
                        if item["id"] == item_id:
                            item.update(changes)
                            if itemtype in ("Domain", "Certificate") and item.get("date_expiration"):
                                date = str(item["date_expiration"])[:10]
                                item["date_expiration"] = f"{date} 00:00:00"
                            break
                self._reply(200, [{str(item_id): True, "message": ""}])

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        host, port = self.server.server_address
        return f"http://{host}:{port}"

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def glpi_config(url, **extra):
    cfg = {
        "driver": "glpi",
        "url": url,
        "verify_ssl": True,
        "create_tickets": True,
        "renewal_days": 30,
        "glpi": {"app_token": "app-token", "user_token": "user-token"},
    }
    cfg.update(extra)
    return cfg


class ContractTests(unittest.TestCase):
    def test_itemtype_and_date_normalization(self):
        self.assertEqual(contract.normalize_itemtype("domain"), ("Domain", None))
        self.assertEqual(contract.normalize_itemtype("WeirdType"), ("Appliance", "WeirdType"))
        self.assertEqual(contract.normalize_date("2027-05-14T10:00:00"), "2027-05-14")
        self.assertIsNone(contract.normalize_date("1970-01-01"))
        self.assertIsNone(contract.normalize_date("not-a-date"))

    def test_format_comment_contains_provenance_supplier_and_attributes(self):
        asset = {
            "external_id": "vm:104",
            "itemtype": "Computer",
            "name": "web01.example.org",
            "supplier": "Proxmox",
            "comment": "Production web server",
            "attributes": {"ip_address": "10.5.4.12", "serial": "SN-1", "vcpu": 4},
        }
        text = contract.format_comment(
            asset, "proxmox/proxmox1", consumed_attr_keys=["serial"], unknown_itemtype="VM"
        )
        self.assertIn("Production web server", text)
        self.assertIn("Supplier: Proxmox", text)
        self.assertIn("Original type: VM", text)
        self.assertIn("- Ip address: 10.5.4.12", text)
        self.assertNotIn("Serial", text)
        self.assertTrue(text.endswith("[NS8: proxmox/proxmox1 | vm:104]"))

    def test_payload_validation(self):
        payload = {
            "schema_version": "1.0",
            "source": {"agent_id": "module/d1", "module_id": "d1", "provider": "domainmod"},
            "suppliers": [{"name": "Registrar"}],
            "assets": [{"external_id": "domain:1", "itemtype": "Domain", "name": "example.org"}],
        }
        self.assertEqual(contract.payload_errors(payload), [])
        bad = {"schema_version": "2.0", "source": {}, "assets": [{"name": "x"}]}
        errors = contract.payload_errors(bad)
        self.assertTrue(any("schema_version" in e for e in errors))
        self.assertTrue(any("external_id" in e for e in errors))


class ConfigTests(unittest.TestCase):
    def test_build_config_preserves_tokens_and_requires_them(self):
        prev = cfgmod.default_config()
        prev["destination"]["glpi"] = {"app_token": "saved-app", "user_token": "saved-user"}
        request = {
            "enabled": True,
            "sync_cluster": True,
            "sync_mode": "all",
            "enabled_sources": [],
            "destination": glpi_config("https://glpi.example.org/", glpi={"app_token": "", "user_token": ""}),
        }
        cfg, err = cfgmod.build_config_from_request(request, prev)
        self.assertIsNone(err)
        self.assertEqual(cfg["destination"]["url"], "https://glpi.example.org")
        self.assertEqual(cfg["destination"]["glpi"]["app_token"], "saved-app")
        self.assertEqual(cfg["destination"]["glpi"]["user_token"], "saved-user")

        bad = dict(request)
        bad["destination"] = glpi_config("https://glpi.example.org", glpi={"app_token": "", "user_token": ""})
        cfg, err = cfgmod.build_config_from_request(bad, cfgmod.default_config())
        self.assertEqual(err, ("app_token", "app_token_required"))
        # tokens are never exposed in the public config
        public = cfgmod.public_config(prev)
        self.assertEqual(public["destination"]["glpi"], {"app_token_set": True, "user_token_set": True})
        self.assertNotIn("saved-app", json.dumps(public))

    def test_url_validation(self):
        base = {
            "enabled": True,
            "sync_cluster": True,
            "sync_mode": "all",
            "enabled_sources": [],
            "destination": glpi_config("ftp://glpi.example.org"),
        }
        self.assertEqual(cfgmod.build_config_from_request(base)[1], ("url", "invalid_url"))

    def test_save_config_is_0600_and_last_sync_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = cfgmod.default_config()
            cfg["destination"]["glpi"] = {"app_token": "a", "user_token": "b"}
            cfgmod.save_config(cfg, tmp)
            path = Path(tmp) / "config.json"
            self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
            loaded = cfgmod.load_config(tmp)
            self.assertEqual(loaded["destination"]["glpi"]["app_token"], "a")
            cfgmod.save_last_sync({"status": "success", "summary": "ok"}, tmp)
            self.assertEqual(cfgmod.load_last_sync(tmp)["status"], "success")


class ClusterSourceTests(unittest.TestCase):
    def test_cluster_export(self):
        rdb = FakeRedis(
            strings={
                "cluster/environment": None,
                "node/1/ui_name": "leader-node",
                "module/domainmod1/ui_name": "Domains",
            },
            hashes={
                "cluster/environment": {"NODE_ID": "1"},
                "cluster/module_node": {"domainmod1": "1", "traefik1": "1"},
                "node/1/vpn": {"ip_address": "10.5.4.1", "endpoint": "vpn.example.org:55820"},
                "module/domainmod1/environment": {
                    "IMAGE_URL": "ghcr.io/geniusdynamics/domainmod:5.01.0",
                    "TRAEFIK_HOST": "domains.example.org",
                },
                "module/traefik1/environment": {},
            },
            sets={
                "module/domainmod1/flags": {"rootless"},
                "module/traefik1/flags": {"core_module"},
            },
            keys=["node/1/vpn"],
        )
        payload = collect_cluster_payload(rdb=rdb)
        self.assertEqual(contract.payload_errors(payload), [])
        self.assertEqual(payload["source"]["provider"], "ns8-cluster")
        by_id = {a["external_id"]: a for a in payload["assets"]}
        self.assertIn("node:1", by_id)
        self.assertIn("module:domainmod1", by_id)
        self.assertNotIn("module:traefik1", by_id)
        node = by_id["node:1"]
        self.assertEqual(node["itemtype"], "Computer")
        self.assertEqual(node["name"], "leader-node")
        self.assertEqual(node["attributes"]["role"], "leader")
        module = by_id["module:domainmod1"]
        self.assertEqual(module["itemtype"], "Software")
        self.assertEqual(module["name"], "domainmod1 (Domains)")
        self.assertEqual(module["attributes"]["version"], "5.01.0")
        self.assertEqual(module["attributes"]["fqdn"], "domains.example.org")


class GLPIDriverTests(unittest.TestCase):
    def setUp(self):
        self.mock = MockGLPI()
        self.dest = GLPIDestination(glpi_config(self.mock.url))

    def tearDown(self):
        self.mock.stop()

    def test_auth_headers_and_lifecycle(self):
        self.dest.connect()
        self.assertIn("session-1", self.mock.sessions)
        self.dest.close()
        self.assertNotIn("session-1", self.mock.sessions)
        init = [r for r in self.mock.requests if r[1] == "apirest.php/initSession"]
        self.assertEqual(len(init), 1)

    def test_domain_crud_idempotency_supplier_and_fallback_attributes(self):
        self.dest.connect()
        supplier_id = self.dest.sync_supplier("Cloudflare")
        self.assertGreater(supplier_id, 0)
        asset = {
            "external_id": "domain:42",
            "itemtype": "Domain",
            "name": "example.org",
            "supplier": "Cloudflare",
            "date_expiration": "2099-05-14",
            "comment": "Primary domain",
            "alert_on_expiry": True,
            "attributes": {"auto_renew": True, "privacy": False},
        }
        item_id = self.dest.sync_asset(asset, "domainmod/domainmod1")
        self.assertGreater(item_id, 0)
        self.assertEqual(self.dest.stats["assets_created"], 1)
        stored = self.mock.items["Domain"][0]
        self.assertEqual(stored["name"], "example.org")
        self.assertEqual(stored["date_expiration"], "2099-05-14 00:00:00")
        self.assertEqual(stored["is_active"], 1)
        self.assertIn("Supplier: Cloudflare", stored["comment"])
        self.assertIn("- Auto renew: true", stored["comment"])
        self.assertIn("[NS8: domainmod/domainmod1 | domain:42]", stored["comment"])
        self.assertEqual(self.dest.stats["tickets_created"], 0)  # far future

        # Second identical sync: no PUT, unchanged counter.
        self.dest.sync_asset(asset, "domainmod/domainmod1")
        self.assertEqual(self.dest.stats["assets_unchanged"], 1)
        puts = [r for r in self.mock.requests if r[0] == "PUT"]
        self.assertEqual(len(puts), 0)

        # Change comment: one PUT, updated counter.
        changed = dict(asset, comment="Updated comment")
        self.dest.sync_asset(changed, "domainmod/domainmod1")
        self.assertEqual(self.dest.stats["assets_updated"], 1)
        self.assertEqual(len([r for r in self.mock.requests if r[0] == "PUT"]), 1)

        # Unknown itemtype falls back to Appliance, native serial mapped.
        self.dest.sync_asset(
            {
                "external_id": "vm:1",
                "itemtype": "VirtualMachine",
                "name": "vm-1",
                "attributes": {"serial": "SN-1", "os": "Debian 12"},
            },
            "proxmox/proxmox1",
        )
        appliance = self.mock.items["Appliance"][0]
        self.assertEqual(appliance["serial"], "SN-1")
        self.assertIn("Original type: VirtualMachine", appliance["comment"])
        self.assertIn("- Os: Debian 12", appliance["comment"])
        self.assertNotIn("Serial:", appliance["comment"])
        self.dest.close()

    def test_certificate_and_renewal_ticket_created_once(self):
        self.dest.connect()
        asset = {
            "external_id": "certificate:7",
            "itemtype": "Certificate",
            "name": "*.example.org",
            "date_expiration": "2020-01-01",
            "alert_on_expiry": True,
        }
        item_id = self.dest.sync_asset(asset, "domainmod/domainmod1")
        self.assertEqual(self.dest.stats["tickets_created"], 1)
        tickets = self.mock.items["Ticket"]
        self.assertEqual(len(tickets), 1)
        ticket = tickets[0]
        self.assertTrue(ticket["name"].startswith("[NS8 CMDB] Renewal Certificate: *.example.org"))
        self.assertEqual(ticket["items_id"], {"Certificate": [item_id]})
        self.assertEqual(ticket["urgency"], 4)
        self.assertEqual(ticket["type"], 2)

        # Existing open ticket is reused, not duplicated.
        self.dest.sync_asset(dict(asset, comment="changed"), "domainmod/domainmod1")
        self.assertEqual(self.dest.stats["tickets_created"], 1)
        self.assertEqual(self.dest.stats["tickets_existing"], 1)
        self.assertEqual(len(self.mock.items["Ticket"]), 1)
        self.dest.close()

    def test_tickets_disabled(self):
        dest = GLPIDestination(glpi_config(self.mock.url, create_tickets=False))
        dest.connect()
        dest.sync_asset(
            {
                "external_id": "domain:1",
                "itemtype": "Domain",
                "name": "expired.example.org",
                "date_expiration": "2020-01-01",
                "alert_on_expiry": True,
            },
            "domainmod/domainmod1",
        )
        self.assertEqual(dest.stats["tickets_created"], 0)
        self.assertNotIn("Ticket", self.mock.items)
        dest.close()

    def test_bad_credentials_fail_connect(self):
        dest = GLPIDestination(glpi_config(self.mock.url, glpi={"app_token": "wrong", "user_token": "x"}))
        with self.assertRaises(Exception) as ctx:
            dest.connect()
        self.assertIn("401", str(ctx.exception))


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.mock = MockGLPI()
        self.tmp = tempfile.TemporaryDirectory()
        self.payload = {
            "schema_version": "1.0",
            "source": {"agent_id": "module/domainmod1", "module_id": "domainmod1", "provider": "domainmod"},
            "suppliers": [{"name": "Cloudflare"}],
            "assets": [
                {
                    "external_id": "domain:1",
                    "itemtype": "Domain",
                    "name": "example.org",
                    "supplier": "Cloudflare",
                    "date_expiration": "2099-01-01",
                    "comment": "Primary",
                    "alert_on_expiry": True,
                }
            ],
        }
        self.discovered = [
            {
                "agent_id": "module/domainmod1",
                "module_id": "domainmod1",
                "provider": "domainmod",
                "schema_version": "1.0",
                "node": "1",
                "ui_name": "",
                "kind": "module",
                "supported": True,
            }
        ]
        self.cfg = cfgmod.normalize_config({
            "enabled": True,
            "sync_cluster": False,
            "sync_mode": "selected",
            "enabled_sources": ["module/domainmod1"],
            "destination": glpi_config(self.mock.url),
        })

    def tearDown(self):
        self.mock.stop()
        self.tmp.cleanup()

    def test_engine_sync_success_and_idempotent(self):
        result = run_sync(
            self.cfg,
            rdb=object(),
            discovered=self.discovered,
            collect=lambda agent_id: self.payload,
            state_base=self.tmp.name,
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["counts"]["assets_created"], 1)
        self.assertEqual(result["counts"]["suppliers_created"], 1)
        self.assertEqual(result["sources"][0]["agent_id"], "module/domainmod1")
        saved = Path(self.tmp.name) / "last-sync.json"
        self.assertTrue(saved.exists())
        text = saved.read_text()
        self.assertNotIn("app-token", text)
        self.assertNotIn("user-token", text)

        result2 = run_sync(
            self.cfg,
            rdb=object(),
            discovered=self.discovered,
            collect=lambda agent_id: self.payload,
            state_base=self.tmp.name,
        )
        self.assertEqual(result2["status"], "success")
        self.assertEqual(result2["counts"]["assets_unchanged"], 1)
        self.assertEqual(result2["counts"]["assets_created"], 0)

    def test_engine_partial_when_one_source_fails(self):
        self.discovered.append({
            "agent_id": "module/broken1",
            "module_id": "broken1",
            "provider": "broken",
            "schema_version": "1.0",
            "node": "1",
            "ui_name": "",
            "kind": "module",
            "supported": True,
        })
        self.cfg["enabled_sources"] = ["module/domainmod1", "module/broken1"]

        def collect(agent_id):
            if agent_id.endswith("broken1"):
                raise RuntimeError("export-cmdb failed")
            return self.payload

        result = run_sync(
            self.cfg,
            rdb=object(),
            discovered=self.discovered,
            collect=collect,
            state_base=self.tmp.name,
        )
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["counts"]["assets_synced"], 1)
        self.assertEqual(result["counts"]["errors"], 1)
        self.assertTrue(any("broken1" in e["source"] for e in result["errors"]))

    def test_engine_failed_when_destination_unreachable(self):
        self.cfg["destination"]["url"] = "http://127.0.0.1:1"
        result = run_sync(
            self.cfg,
            rdb=object(),
            discovered=self.discovered,
            collect=lambda agent_id: self.payload,
            state_base=self.tmp.name,
        )
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["errors"])


if __name__ == "__main__":
    unittest.main()
