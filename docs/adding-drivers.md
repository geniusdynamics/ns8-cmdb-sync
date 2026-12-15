# Extending ns8-cmdb-sync

## Add a destination driver

1. Create `imageroot/pypkg/cmdb_sync/destinations/<name>.py` with a class
   subclassing `BaseDestination` from `.base`:
   - implement `connect()`, `close()`, `sync_supplier(name)`,
     `sync_asset(asset, label)`;
   - use `self.http_json(...)` for JSON HTTP;
   - use `contract.normalize_itemtype(asset.get("itemtype"), fallback=...)`,
     `contract.format_comment(...)` and `contract.days_until(...)` for the
     canonical fallbacks and provenance;
   - increment `self.stats` counters (`assets_created`, `assets_updated`,
     `assets_unchanged`, `suppliers_created`, `tickets_created`) and call
     `self.reset_stats()` in `connect()`.
2. Register the class in `DRIVERS` in `destinations/__init__.py`.
3. Extend the `destination.driver` enum and configuration fields in
   `configure-module/validate-input.json`, `config.py` (`normalize_config`,
   `public_config`, `build_config_from_request`) and the Settings UI.
4. Add unit tests with a mock HTTP server and document credentials, field
   mappings (GLPI fallback rules are a good example) and permissions.

## Add an external source module

Implement the [CMDB Source Contract v1.0](../CMDB-SOURCE-CONTRACT.md):

1. On the source module, create role `cmdbreader` with `export-cmdb` in
   `actions/create-module/` and `update-module.d/`.
2. Publish `module/<id>/srv/api/cmdb-source` with `api=actions`,
   `provider=<slug>`, `schema_version=1.0`.
3. Implement the `export-cmdb` action with input/output validation schemas.
4. Grant the role to the hub: add `<module>@any:cmdbreader` to
   `org.nethserver.authorizations` in `ns8-cmdb-sync/build-images.sh` and
   release the hub (NS8 refreshes grants on module add).
5. Once installed, the source appears automatically in the hub Settings
   source list, with `supported` true when the contract version is `1.0`.

No code change is needed in destinations or in the sync engine.

## Add a built-in source

Built-in collectors live in `cmdb_sync/sources/` and are registered in
`BUILTIN_SOURCES` in `sources/__init__.py`. They return the same contract
payload as external sources and can read cluster Redis (read-only) or invoke
authorized NS8 actions.

## Unit tests

```
PYTHONPATH=imageroot/pypkg python3 -m unittest discover -s tests/unit -v
```

The unit tests cover the contract helpers, configuration validation, the
cluster source with a fake Redis, and the GLPI driver against an in-process
mock GLPI REST API.
