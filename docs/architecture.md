# Architecture

`ns8-cmdb-sync` is a hub that connects M sources to N destinations through the
canonical [CMDB Source Contract v1.0](../CMDB-SOURCE-CONTRACT.md). Sources only
know what they own; destination drivers only translate the canonical model.
Adding a source or destination does not multiply integrations.

## Components

- **Source collection** (`imageroot/pypkg/cmdb_sync/sources/`)
  - Built-in `ns8-cluster` collector: reads the module's read-only Redis view
    (`cluster/*`, `node/*`, `module/*`) and exports NS8 nodes as `Computer`
    and installed application modules (excluding core modules) as `Software`.
  - External NS8 modules: discovered through the service record
    `module/<id>/srv/api/cmdb-source`. The hub calls their `export-cmdb`
    action over `agent.tasks.run` (NS8 authenticated action bus).
- **Engine** (`cmdb_sync/engine.py`): selects sources from configuration,
  validates contract payloads, aggregates suppliers and assets, pushes them
  through one destination driver, and records a secret-free `last-sync.json`.
  A failing source or a single failed asset does not abort the whole run:
  the result is `partial` with errors reported.
- **Destination drivers** (`cmdb_sync/destinations/`): subclass
  `BaseDestination` and register in `DRIVERS`. GLPI is the first driver; see
  [adding-drivers.md](adding-drivers.md).
- **Configuration** (`cmdb_sync/config.py`): stored in `state/config.json`
  (mode 0600) because it contains the destination tokens. Tokens are never
  written to the module environment/Redis and `get-configuration` returns
  only `*_set` booleans.
- **Scheduling**: `cmdb-sync.timer` runs `cmdb-sync.service` daily at 02:30
  with up to 10 minutes of random delay, persistent across downtime. The
  timer is enabled by `configure-module` only when scheduled sync is on.
  `run-sync` action (UI "Sync now") runs synchronously on demand.

## Why the hub pulls from sources

- Source modules own their database: `ns8-domainmod` runs `export-cmdb`
  inside its own module agent and queries its MariaDB container locally. No
  database port or credential leaves the module.
- NS8 Redis service discovery and the action bus handle cross-node routing
  over the cluster WireGuard network without exposing new TCP ports.
- Destinations are pull-targets owned by the hub: GLPI credentials live only
  in the hub's 0600 state file.

## Permissions

`imageroot/actions/...` are authorized by NS8 roles:

- `domainmod` defines `cmdbreader` with action `export-cmdb`.
- `ns8-cmdb-sync` declares `org.nethserver.authorizations=domainmod@any:cmdbreader`
  in `build-images.sh`. Core grants the role automatically to matching
  installed instances and refreshes authorizations when modules are added.
- The hub only needs normal module read access for discovery (`cluster/*`,
  `node/*`, `module/*`), which every module has.

## Identity and idempotency

- GLPI records are matched by exact (case-insensitive) name within their item
  type, then updated only when a managed field differs.
- Comments carry a provenance tag
  `[NS8: <provider>/<module_id> | <external_id>]`.
- Asset `external_id` is stable in the source (e.g. `domain:<id>`,
  `certificate:<id>`, `node:<id>`, `module:<id>`). In GLPI the match key is
  the asset name; renaming an asset in the source creates a new GLPI record
  rather than renaming the old one. This avoids overwriting unrelated records
  with the same name in a shared CMDB.

## Failure model

- Destination connect/auth failure -> sync `failed`, nothing changed.
- Source collection/invalid payload -> error recorded, other sources still
  sync (`partial` if some work succeeded).
- Supplier/ticket/asset error -> error recorded with source and asset id,
  remaining assets continue.
- The timer service exits non-zero on `partial`/`failed`, so systemd
  journal/status surfaces the problem; `last-sync.json` and the Status page
  show details.

## Backup and restore

- `state/config.json` (including destination tokens, mode 0600) is included
  in Restic backups.
- `state/last-sync.json` is transient and excluded.
- After restore/clone the module re-applies the timer state from the restored
  configuration; a clone drops the source instance's `last-sync.json`.

## Known limits

- One-way sync (source -> destination). GLPI webhooks / two-way sync and
  automatic deletion of removed assets are not implemented.
- GLPI 11 `Domain` and `Certificate` do not have a supplier field; suppliers
  are created as GLPI `Supplier` records and recorded in the asset comment
  (`Supplier: <name>`).
- Only the GLPI REST API (`/apirest.php`) is implemented today.
