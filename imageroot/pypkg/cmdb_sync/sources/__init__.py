#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Source registry and external CMDB source collection."""

from .cluster import collect_cluster_payload
from ..contract import payload_errors

BUILTIN_SOURCES = {
    "ns8-cluster": collect_cluster_payload,
}


def collect_external(agent_id):
    import agent

    response = agent.tasks.run(
        agent_id=agent_id,
        action="export-cmdb",
        data={},
        extra={"isNotificationHidden": True},
    )
    if not isinstance(response, dict) or response.get("exit_code") != 0:
        detail = ""
        if isinstance(response, dict):
            detail = response.get("error") or response.get("output") or ""
        raise RuntimeError(f"export-cmdb failed on {agent_id}: {str(detail)[:400]}")
    payload = response.get("output")
    errors = payload_errors(payload)
    if errors:
        raise RuntimeError(f"export-cmdb on {agent_id} returned an invalid payload: {'; '.join(errors[:5])}")
    return payload


def collect_payload(agent_id, rdb=None):
    if agent_id in BUILTIN_SOURCES:
        return BUILTIN_SOURCES[agent_id](rdb=rdb)
    return collect_external(agent_id)
