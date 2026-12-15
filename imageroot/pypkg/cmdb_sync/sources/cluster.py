#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Built-in ns8-cluster source.

Reads the cluster state directly from the module's read-only Redis
connection (cluster/*, node/*, module/* are readable by every module).
Exports cluster nodes as Computer and installed application modules as
Software. Core infrastructure modules are not exported.
"""

import os

from ..contract import SCHEMA_VERSION


def _image_parts(image_url):
    if not image_url:
        return "", ""
    ref = image_url.rsplit("@", 1)[0]
    leaf = ref.rstrip("/").rsplit("/", 1)[-1]
    if ":" in leaf:
        image, version = leaf.rsplit(":", 1)
    else:
        image, version = leaf, ""
    return image, version


def _node_sort_key(node_id):
    text = str(node_id)
    return (0, int(text)) if text.isdigit() else (1, text)


def collect_cluster_payload(rdb=None):
    if rdb is None:
        import agent

        rdb = agent.redis_connect(use_replica=True)

    leader_id = str(rdb.hget("cluster/environment", "NODE_ID") or "")
    module_nodes = rdb.hgetall("cluster/module_node") or {}

    node_ids = set()
    for key in rdb.scan_iter(match="node/*/vpn"):
        parts = str(key).split("/")
        if len(parts) >= 3 and parts[0] == "node":
            node_ids.add(parts[1])
    for node_id in (module_nodes.values() or []):
        if str(node_id):
            node_ids.add(str(node_id))

    node_names = {}
    assets = []

    for node_id in sorted(node_ids, key=_node_sort_key):
        vpn = rdb.hgetall(f"node/{node_id}/vpn") or {}
        ui_name = (rdb.get(f"node/{node_id}/ui_name") or "").strip()
        name = ui_name or f"ns8-node-{node_id}"
        node_names[str(node_id)] = name
        role = "leader" if str(node_id) == leader_id else "worker"
        attributes = {"role": role}
        if vpn.get("ip_address"):
            attributes["vpn_ip"] = str(vpn["ip_address"])
        if vpn.get("endpoint"):
            attributes["endpoint"] = str(vpn["endpoint"])
        assets.append({
            "external_id": f"node:{node_id}",
            "itemtype": "Computer",
            "name": name,
            "comment": f"NS8 cluster node (ID {node_id})",
            "attributes": attributes,
        })

    for module_id in sorted(module_nodes):
        try:
            flags = rdb.smembers(f"module/{module_id}/flags") or set()
        except Exception:
            flags = set()
        if "core_module" in flags:
            continue
        env = rdb.hgetall(f"module/{module_id}/environment") or {}
        image_url = str(env.get("IMAGE_URL") or "")
        image_name, version = _image_parts(image_url)
        ui_name = (rdb.get(f"module/{module_id}/ui_name") or "").strip()
        name = f"{module_id} ({ui_name})" if ui_name else str(module_id)
        node_id = str(module_nodes.get(module_id, ""))
        attributes = {"node": node_id or "unknown"}
        if image_name:
            attributes["image"] = image_name
        if version:
            attributes["version"] = version
        host = str(env.get("TRAEFIK_HOST") or "").strip()
        if host:
            attributes["fqdn"] = host
        assets.append({
            "external_id": f"module:{module_id}",
            "itemtype": "Software",
            "name": name,
            "comment": f"NS8 module instance {module_id}",
            "attributes": attributes,
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "source": {
            "agent_id": "ns8-cluster",
            "module_id": "ns8-cluster",
            "provider": "ns8-cluster",
        },
        "suppliers": [],
        "assets": assets,
    }
