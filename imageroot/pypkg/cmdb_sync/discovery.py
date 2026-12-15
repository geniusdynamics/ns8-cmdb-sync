#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Discovery of CMDB sources and installed GLPI instances from cluster Redis."""

import sys

from .contract import SCHEMA_VERSION

BUILTIN_SOURCE = {
    "agent_id": "ns8-cluster",
    "module_id": "ns8-cluster",
    "provider": "ns8-cluster",
    "schema_version": SCHEMA_VERSION,
    "node": "",
    "ui_name": "NS8 cluster",
    "kind": "builtin",
    "supported": True,
}

CMDB_SERVICE = "cmdb-source"
CMDB_TRANSPORT = "api"


def builtin_source():
    return dict(BUILTIN_SOURCE)


def discover_sources(rdb):
    """All selectable sources: the built-in cluster source plus service records."""
    result = [builtin_source()]
    try:
        import agent

        records = agent.list_service_providers(rdb, CMDB_SERVICE, CMDB_TRANSPORT, sortby="module_seq_asc")
    except Exception as exc:  # noqa: BLE001 - discovery must not break the UI
        print(f"Warning: cannot discover CMDB sources: {exc}", file=sys.stderr)
        return result

    seen = set()
    for record in records:
        module_id = str(record.get("module_id") or "").strip()
        if not module_id or module_id in seen:
            continue
        seen.add(module_id)
        provider = str(record.get("provider") or "").strip()
        schema_version = str(record.get("schema_version") or "").strip()
        api = str(record.get("api") or "actions").strip()
        supported = schema_version == SCHEMA_VERSION and bool(provider) and api == "actions"
        result.append({
            "agent_id": f"module/{module_id}",
            "module_id": module_id,
            "provider": provider or "unknown",
            "schema_version": schema_version or "unknown",
            "node": str(record.get("node") or ""),
            "ui_name": record.get("ui_name") or "",
            "kind": "module",
            "supported": supported,
        })
    result[1:] = sorted(result[1:], key=lambda item: item["module_id"])
    return result


def _image_basename(image_url):
    if not image_url:
        return ""
    ref = image_url.rsplit("@", 1)[0]
    leaf = ref.rstrip("/").rsplit("/", 1)[-1]
    return leaf.split(":", 1)[0]


def discover_glpi_instances(rdb):
    """Installed glpi module instances, with the public URL from their env."""
    found = []
    try:
        modules = rdb.hgetall("cluster/module_node") or {}
    except Exception as exc:  # noqa: BLE001
        print(f"Warning: cannot list installed modules: {exc}", file=sys.stderr)
        return found
    for module_id in sorted(modules):
        image_url = rdb.hget(f"module/{module_id}/environment", "IMAGE_URL") or ""
        if _image_basename(image_url) != "glpi":
            continue
        host = (rdb.hget(f"module/{module_id}/environment", "TRAEFIK_HOST") or "").strip()
        if not host:
            continue
        found.append({
            "module_id": module_id,
            "ui_name": rdb.get(f"module/{module_id}/ui_name") or "",
            "host": host,
            "url": f"https://{host}",
        })
    return found
