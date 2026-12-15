#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Synchronization engine: collect enabled sources, push to the destination."""

import sys
from datetime import datetime, timezone

from . import config as config_mod
from . import sources as sources_mod
from .contract import payload_errors, source_label
from .destinations import get_destination
from .discovery import builtin_source, discover_sources

MAX_RECORDED_ERRORS = 100


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _log(message):
    print(message, file=sys.stderr)


def _error(errors, source, asset, message):
    if len(errors) < MAX_RECORDED_ERRORS:
        errors.append({"source": source, "asset": asset, "error": str(message)[:1000]})


def _select_targets(cfg, discovered, errors, warnings):
    targets = []
    external = {item["agent_id"]: item for item in discovered if item.get("kind") == "module"}

    if cfg.get("sync_cluster", True):
        builtin = next((item for item in discovered if item.get("kind") == "builtin"), builtin_source())
        targets.append(builtin)

    if cfg.get("sync_mode") == "selected":
        for agent_id in cfg.get("enabled_sources") or []:
            agent_id = str(agent_id).strip()
            if not agent_id or agent_id == "ns8-cluster":
                continue
            source = external.get(agent_id)
            if source is None:
                warnings.append(f"Selected source {agent_id} is not installed or does not advertise the CMDB contract")
                continue
            if not source.get("supported"):
                _error(
                    errors,
                    agent_id,
                    "",
                    f"source uses unsupported CMDB contract version {source.get('schema_version')!r}",
                )
                continue
            targets.append(source)
    else:
        for agent_id in sorted(external):
            source = external[agent_id]
            if source.get("supported"):
                targets.append(source)
            else:
                warnings.append(
                    f"Skipping {agent_id}: unsupported CMDB contract version {source.get('schema_version')!r}"
                )

    unique = []
    seen = set()
    for target in targets:
        agent_id = target["agent_id"]
        if agent_id not in seen:
            seen.add(agent_id)
            unique.append(target)
    return unique


def _build_result(status, finished_at, summary, sources=None, counts=None, errors=None, warnings=None):
    return {
        "status": status,
        "finished_at": finished_at,
        "summary": summary,
        "sources": sources or [],
        "counts": counts or {
            "sources_total": 0,
            "sources_ok": 0,
            "assets_seen": 0,
            "assets_synced": 0,
            "assets_failed": 0,
            "assets_created": 0,
            "assets_updated": 0,
            "assets_unchanged": 0,
            "suppliers_created": 0,
            "tickets_created": 0,
            "errors": 0,
        },
        "errors": errors or [],
        "warnings": warnings or [],
    }


def run_sync(
    cfg=None,
    *,
    rdb=None,
    destination=None,
    discovered=None,
    collect=None,
    state_base=None,
):
    """Run one synchronization. Never raises for sync errors: returns a result
    object with status success/partial/failed, also saved to last-sync.json."""
    finished_at = _now()
    cfg = cfg if cfg is not None else config_mod.load_config(state_base)
    cfg = config_mod.normalize_config(cfg)
    errors = []
    warnings = []

    if rdb is None:
        import agent

        rdb = agent.redis_connect(use_replica=True)
    if discovered is None:
        discovered = discover_sources(rdb)

    targets = _select_targets(cfg, discovered, errors, warnings)
    error_count = len(errors)
    counts = {
        "sources_total": len(targets),
        "sources_ok": 0,
        "assets_seen": 0,
        "assets_synced": 0,
        "assets_failed": 0,
        "assets_created": 0,
        "assets_updated": 0,
        "assets_unchanged": 0,
        "suppliers_created": 0,
        "tickets_created": 0,
        "errors": 0,
    }
    sources = []

    def finish(status, summary):
        counts["errors"] = error_count
        result = _build_result(status, finished_at, summary, sources, counts, errors, warnings)
        try:
            config_mod.save_last_sync(result, state_base)
        except Exception as exc:  # noqa: BLE001 - a status save must not hide the sync result
            _log(f"Warning: cannot save last-sync.json: {exc}")
        return result

    if not targets:
        return finish("success", "No CMDB sources selected; nothing to synchronize.")

    dest_cfg = cfg["destination"]
    if destination is None:
        try:
            destination = get_destination(dest_cfg.get("driver"), dest_cfg)
        except Exception as exc:  # noqa: BLE001
            _error(errors, "destination", "", exc)
            error_count += 1
            return finish("failed", f"Sync failed: {exc}")

    if collect is None:
        def collect(agent_id):
            if agent_id in sources_mod.BUILTIN_SOURCES:
                return sources_mod.collect_payload(agent_id, rdb=rdb)
            return sources_mod.collect_external(agent_id)

    try:
        destination.connect()
    except Exception as exc:  # noqa: BLE001
        _error(errors, "destination", "", exc)
        error_count += 1
        return finish("failed", f"Cannot connect to the destination: {exc}")

    synced_suppliers = set()
    try:
        for target in targets:
            agent_id = target["agent_id"]
            try:
                payload = collect(agent_id)
                validation_errors = payload_errors(payload)
                if validation_errors:
                    raise ValueError("invalid CMDB payload: " + "; ".join(validation_errors[:5]))
            except Exception as exc:  # noqa: BLE001 - one failing source must not stop the others
                _log(f"Source {agent_id} failed: {exc}")
                _error(errors, agent_id, "", exc)
                error_count += 1
                sources.append({
                    "agent_id": agent_id,
                    "provider": target.get("provider") or "",
                    "module_id": target.get("module_id") or "",
                    "assets_seen": 0,
                    "assets_synced": 0,
                    "assets_failed": 0,
                    "error": str(exc)[:500],
                })
                continue

            payload_source = payload.get("source") or {}
            label = source_label(payload_source)
            assets = payload.get("assets") or []
            counts["sources_ok"] += 1
            counts["assets_seen"] += len(assets)
            source_synced = 0
            source_failed = 0

            declared_suppliers = []
            for supplier in payload.get("suppliers") or []:
                name = (supplier.get("name") or "").strip() if isinstance(supplier, dict) else ""
                if name and name not in declared_suppliers:
                    declared_suppliers.append(name)
            for asset in assets:
                name = (asset.get("supplier") or "").strip()
                if name and name not in declared_suppliers:
                    declared_suppliers.append(name)
            for name in declared_suppliers:
                if name.lower() in synced_suppliers:
                    continue
                try:
                    destination.sync_supplier(name)
                    synced_suppliers.add(name.lower())
                except Exception as exc:  # noqa: BLE001
                    _error(errors, label, f"supplier:{name}", exc)
                    error_count += 1

            for asset in assets:
                external_id = str(asset.get("external_id") or asset.get("name") or "?")
                try:
                    destination.sync_asset(asset, label)
                    source_synced += 1
                    counts["assets_synced"] += 1
                except Exception as exc:  # noqa: BLE001 - continue with the next asset
                    source_failed += 1
                    counts["assets_failed"] += 1
                    _error(errors, label, external_id, exc)
                    error_count += 1
                    _log(f"Cannot sync {label} {external_id}: {exc}")

            sources.append({
                "agent_id": agent_id,
                "provider": payload_source.get("provider") or target.get("provider") or "",
                "module_id": payload_source.get("module_id") or target.get("module_id") or "",
                "assets_seen": len(assets),
                "assets_synced": source_synced,
                "assets_failed": source_failed,
            })
    finally:
        try:
            destination.close()
        except Exception as exc:  # noqa: BLE001
            _log(f"Warning: closing the destination failed: {exc}")

    stats = getattr(destination, "stats", {}) or {}
    counts["assets_created"] = int(stats.get("assets_created", 0))
    counts["assets_updated"] = int(stats.get("assets_updated", 0))
    counts["assets_unchanged"] = int(stats.get("assets_unchanged", 0))
    counts["suppliers_created"] = int(stats.get("suppliers_created", 0))
    counts["tickets_created"] = int(stats.get("tickets_created", 0))

    if error_count == 0:
        status = "success"
        summary = (
            f"Synced {counts['assets_synced']} asset(s) from {counts['sources_ok']} source(s): "
            f"{counts['assets_created']} created, {counts['assets_updated']} updated, "
            f"{counts['assets_unchanged']} unchanged"
        )
        if counts["tickets_created"]:
            summary += f", {counts['tickets_created']} renewal ticket(s) opened"
        summary += "."
    elif counts["assets_synced"] > 0 or counts["sources_ok"] > 0:
        status = "partial"
        summary = (
            f"Partial sync: {counts['assets_synced']} asset(s) synced from "
            f"{counts['sources_ok']}/{counts['sources_total']} source(s), "
            f"{error_count} error(s)."
        )
    else:
        status = "failed"
        first = errors[0]["error"] if errors else "unknown error"
        summary = f"Sync failed: {first}"
    return finish(status, summary)
