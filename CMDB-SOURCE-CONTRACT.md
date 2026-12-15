# NS8 CMDB Source Contract (v1.0)

This contract keeps the integration at **M + N** instead of **M × N**: every
source module only exports its own inventory in one canonical format, and
every destination driver only translates that format to its own API. Sources
never contain destination logic; destinations never contain source logic.

The first implementation is `ns8-domainmod` (source) and the GLPI driver in
`ns8-cmdb-sync` (destination).

## 1. NS8 service discovery and RBAC

### Role

The source module defines the custom role `cmdbreader` with the single action
`export-cmdb`:

```bash
redis-exec SADD "${AGENT_ID}/roles/cmdbreader" "export-cmdb"
```

Create it in `imageroot/actions/create-module/` (new installations) and in
`imageroot/update-module.d/` (existing installations).

### Service record

The module advertises itself with the standard NS8 service record path
`module/<module_id>/srv/api/cmdb-source`:

| Field | Value | Meaning |
| :--- | :--- | :--- |
| `api` | `actions` | Data is read through NS8 actions, not a network port |
| `provider` | lowercase provider slug, e.g. `domainmod` | Identifies the source application |
| `schema_version` | `1.0` | Contract version implemented |

`ns8-cmdb-sync` discovers sources with
`agent.list_service_providers(rdb, "cmdb-source", "api")`. It never needs the
source's database port or credentials.

### Granting the role

NS8 authorizations are declared on the consumer image label in
`ns8-cmdb-sync/build-images.sh`:

```
org.nethserver.authorizations=domainmod@any:cmdbreader
```

Core grants the role when the hub is installed, when a matching source module
is installed later, and when modules are refreshed. NS8 forbids wildcard
module selectors and `cluster:owner` in authorizations, so adding a new source
type means adding `<module>@any:cmdbreader` to the hub label in a module
update (or granting the role explicitly through NS8 cluster administration).

The source's own database remains private: `export-cmdb` runs inside the
source module agent and returns only inventory data.

## 2. The `export-cmdb` action

Location:

```
imageroot/actions/export-cmdb/
├── validate-input.json
├── validate-output.json
└── 10export
```

Input is a JSON object (default `{}`). The optional `since` ISO-8601 hint is
accepted for forward compatibility; v1.0 sources may perform a full export.
Unknown properties are rejected.

Output is a single JSON object on stdout, exit status 0. Logs go to stderr.

```json
{
  "schema_version": "1.0",
  "source": {
    "agent_id": "module/domainmod1",
    "module_id": "domainmod1",
    "provider": "domainmod"
  },
  "suppliers": [
    {"name": "Cloudflare"}
  ],
  "assets": [
    {
      "external_id": "domain:42",
      "itemtype": "Domain",
      "name": "example.org",
      "supplier": "Cloudflare",
      "date_expiration": "2027-05-14",
      "comment": "Primary corporate domain",
      "alert_on_expiry": true,
      "attributes": {
        "auto_renew": true,
        "privacy": true
      }
    }
  ]
}
```

## 3. Reference

### Top level

| Key | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `schema_version` | string | yes | Must be `"1.0"` |
| `source` | object | yes | `agent_id`, `module_id`, `provider` (non-empty strings) |
| `suppliers` | array | no | `{"name": "..."}` objects, deduplicated by the hub |
| `assets` | array | yes | Canonical assets |

### Canonical `itemtype` values

| itemtype | Scope | GLPI mapping |
| :--- | :--- | :--- |
| `Domain` | Registered DNS domains / zones | `Domain` |
| `Certificate` | SSL/TLS certificates | `Certificate` |
| `Computer` | Servers, VMs, cluster nodes, workstations | `Computer` |
| `NetworkEquipment` | Switches, routers, firewalls, access points | `NetworkEquipment` |
| `Software` | Installed applications, NS8 modules, licenses | `Software` |
| `Appliance` | Catch-all for containers, endpoints, appliances | `Appliance` |

### `assets[]`

| Key | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `external_id` | string | yes | Stable ID within the source, e.g. `domain:42` |
| `itemtype` | string | yes | One of the canonical types above |
| `name` | string | yes | Display name / FQDN in the CMDB |
| `supplier` | string | no | Vendor/registrar/provider name |
| `date_expiration` | string or null | no | `YYYY-MM-DD` or null |
| `comment` | string | no | Plain-text notes |
| `alert_on_expiry` | boolean | no | Destinations that support ticketing open a renewal ticket inside the warning window |
| `attributes` | object | no | Flat key/value extra metadata |

### Fallbacks in destination drivers

- An unknown `itemtype` never fails a sync: the driver falls back to a generic
  asset type (GLPI: `Appliance`) and records the original type in the comment.
- `attributes` keys that are not mapped to native fields are appended to the
  comment as a readable `Attributes:` block. Drivers may map well-known keys
  natively (`serial` for GLPI Computer, NetworkEquipment and Appliance).
- Every record comment ends with the provenance tag
  `[NS8: <provider>/<module_id> | <external_id>]` (or
  `[NS8: ns8-cluster | node:1]` for the built-in source).

## 4. Implementing a source

1. Add `imageroot/actions/create-module/20cmdb_source` (executable) to create
   the role and service record.
2. Add the same registration to `imageroot/update-module.d/` so existing
   installations become discoverable after upgrade.
3. Add `imageroot/actions/export-cmdb/` with the schemas and action step.
4. Add `<module>@any:cmdbreader` to `ns8-cmdb-sync/build-images.sh` and
   release the hub.
5. Test locally: `api-cli run module/<your_module1>/export-cmdb --data '{}'`.

`ns8-domainmod` is the reference implementation; see
`imageroot/pypkg/domainmod_cmdb.py` and
`imageroot/actions/export-cmdb/10export` in the `ns8-domainmod` repository.
