# ns8-cmdb-sync

Multi-source Configuration Management Database (CMDB) synchronization hub
for [NethServer 8](https://github.com/NethServer/ns8-core). It discovers
compatible NS8 modules over the NS8 service registry and action bus,
collects canonical assets, and pushes them into a central CMDB (GLPI today)
on a daily schedule or on demand.

The hub uses the **M + N** model: sources export a small canonical contract
and destinations translate it, so adding a source does not add code to
destinations and vice versa.

## Features

- **Built-in NS8 cluster source**: exports cluster nodes as GLPI
  `Computer` and installed application modules as `Software`.
- **Automatic source discovery**: finds modules advertising the
  [CMDB Source Contract v1.0](CMDB-SOURCE-CONTRACT.md). `ns8-domainmod`
  exports active domains (and registrars) as `Domain` and SSL certificates
  (and providers) as `Certificate`, plus renewal alerts.
- **GLPI destination driver** (`/apirest.php`, GLPI 10/11/12): syncs
  suppliers and all six canonical asset types, updates changed records only,
  creates renewal tickets before expiration, never duplicates open tickets.
- **Pluggable drivers**: add a destination by implementing one
  `BaseDestination` subclass and registering it; see
  [docs/adding-drivers.md](docs/adding-drivers.md).
- **Secrets in 0600 state file**, never in Redis or action output.
- **Systemd timer** enabled only when scheduled sync is on; manual
  **Sync now** action; last-run status in the UI.

## Documentation

- [CMDB-SOURCE-CONTRACT.md](CMDB-SOURCE-CONTRACT.md): contract v1.0, RBAC and
  service discovery
- [docs/architecture.md](docs/architecture.md): components, permissions,
  failure model, backup/restore, limits
- [docs/glpi.md](docs/glpi.md): GLPI setup, permissions, field mapping,
  idempotency and tickets

## Install

```
add-module ghcr.io/geniusdynamics/cmdb-sync:latest 1
```

The module is a pure NS8 agent module: it runs no application containers and
opens no TCP port. It requires NS8 core 3.20.1 or newer.

## Configure

From the Cluster Admin UI under **Apps > cmdb-sync1 > Settings**, or with
`api-cli`:

```bash
api-cli run module/cmdb-sync1/configure-module --data - <<'EOF'
{
  "enabled": true,
  "sync_cluster": true,
  "sync_mode": "all",
  "enabled_sources": [],
  "destination": {
    "driver": "glpi",
    "url": "https://glpi.example.org",
    "verify_ssl": true,
    "create_tickets": true,
    "renewal_days": 30,
    "glpi": {
      "app_token": "<GLPI_APP_TOKEN>",
      "user_token": "<GLPI_USER_TOKEN>"
    }
  }
}
EOF
```

- `enabled`: enable the daily timer (02:30 + up to 10 min random delay).
- `sync_cluster`: include nodes and installed modules.
- `sync_mode`: `all` discovered external sources or `selected` ones listed in
  `enabled_sources` (`module/<instance>`).
- `destination.url`: GLPI base URL without `/apirest.php`.
- Tokens are write-only: leaving `app_token`/`user_token` empty on a later save
  keeps the saved values. `get-configuration` returns only
  `app_token_set` / `user_token_set`.

See [docs/glpi.md](docs/glpi.md) for the GLPI API client, service account,
profile rights and field mapping.

### DomainMOD integration

With `ns8-domainmod` installed (version with `export-cmdb`), the module
advertises `module/<id>/srv/api/cmdb-source`, defines the `cmdbreader` role
for `export-cmdb`, and appears automatically in Settings under CMDB sources.
Select it (or use `sync_mode: "all"`) and press **Sync now**. Domains and SSL
certificates with expiration dates become GLPI `Domain` and `Certificate`
assets; registrars and SSL providers become GLPI `Supplier` records.

The hub's image label grants `domainmod@any:cmdbreader`, so NS8 authorizes
the action bus call without exposing DomainMOD's database.

### Commands

```bash
# Run a sync now (also available as the "Sync now" button)
api-cli run module/cmdb-sync1/run-sync --data '{}'

# Show configuration and discovered sources (no secrets)
api-cli run module/cmdb-sync1/get-configuration --data '{}'

# Run the worker inside the module environment
runagent -m cmdb-sync1 cmdb-sync

# Timer and worker logs
runagent -m cmdb-sync1 systemctl --user status cmdb-sync.timer
runagent -m cmdb-sync1 journalctl --user -u cmdb-sync.service -n 50 --no-pager
```

The state files are `state/config.json` (0600, backed up) and
`state/last-sync.json` (status only, not backed up). The module environment
and Redis never contain destination tokens.

## Update

Uninstall with `remove-module --no-preserve cmdb-sync1`. To update:

```
api-cli run update-module --data '{"module_url":"ghcr.io/geniusdynamics/cmdb-sync:latest","instances":["cmdb-sync1"],"force":true}'
```

## Debug and tests

- Enter the module agent environment: `runagent -m cmdb-sync1`
- Verify configuration permissions:
  `runagent -m cmdb-sync1 stat -c '%a' state/config.json` (must be `600`).
- Inspect discovered sources:
  `runagent -m cmdb-sync1 python3 -c 'import agent; print(agent.list_service_providers(agent.redis_connect(use_replica=True), "cmdb-source", "api"))'`
- Unit tests: `PYTHONPATH=imageroot/pypkg python3 -m unittest discover -s tests/unit -v`
- QEMU integration tests: `./test-module.sh <NODE_ADDR> <IMAGE_URL>`

The QEMU suite installs the module, validates configuration and token
handling, starts a local mock GLPI API, runs a live sync twice (creation and
idempotent update), verifies the timer and secret storage, then disables and
removes the module.
