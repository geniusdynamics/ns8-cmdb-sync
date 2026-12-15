# GLPI destination

The GLPI driver (`imageroot/pypkg/cmdb_sync/destinations/glpi.py`) uses
GLPI's REST API at `<url>/apirest.php`. It targets GLPI 11 (shipped by
`ns8-glpi`); the legacy REST API is still supported by GLPI 12.

## GLPI setup

1. Log in to GLPI as an administrator.
2. Under **Setup > General > API**:
   - enable **Enable REST API**;
   - enable **Enable login with external token**;
   - add an API client (e.g. `NS8 CMDB Sync`) and copy its **App-Token**.
3. Create a dedicated service user (e.g. `cmdb-sync`) and a restricted profile
   with Read/Create/Update rights for:
   - Assets: **Domains**, **Certificates**, **Computers**,
     **Network equipment**, **Software**, **Appliances**;
   - Management: **Suppliers**;
   - Assistance: **Tickets** (needed only when renewal tickets are enabled).
   Assign the profile on the root entity (recursive) and generate the user's
   API token (**User-Token**).
4. In `ns8-cmdb-sync` Settings enter the GLPI URL (e.g.
   `https://glpi.example.org`, without `/apirest.php`), the App-Token and the
   User-Token. The hub detects installed `ns8-glpi` instances from cluster
   Redis and offers their URL.

If GLPI uses a self-signed certificate that the NS8 node does not trust, turn
off **Verify destination TLS certificate**. The module loads the node's
system CA bundles when verification is on.

## Field mapping (GLPI 11 schema)

| Contract field | GLPI mapping |
| :--- | :--- |
| `itemtype` | `Domain`, `Certificate`, `Computer`, `NetworkEquipment`, `Software`, `Appliance`; unknown types fall back to `Appliance` and keep `Original type:` in the comment |
| `name` | item `name` |
| `date_expiration` | `date_expiration` for `Domain` and `Certificate`; otherwise appended to the comment |
| `supplier` | GLPI `Supplier` record created/reused; `Supplier: <name>` in the comment (GLPI 11 Domain/Certificate have no supplier column) |
| `comment` | item `comment`, followed by attributes, supplier/expiry fallbacks and provenance tag |
| `attributes.serial` | native `serial` on `Computer`, `NetworkEquipment`, `Appliance`; other keys in the comment |
| `alert_on_expiry` | renewal ticket logic below |

`Domain` records are created with `is_active = 1`.

Every comment ends with:

```
[NS8: domainmod/domainmod1 | domain:42]
```

## Idempotency

Before creating an item the driver searches by exact name
(`GET /<Itemtype>?searchText[name]=...`) and compares the case-insensitive
name. Existing records are updated with `PUT /<Itemtype>/<id>` only when a
managed field changed; unchanged assets are counted and left alone. A
per-run in-memory cache prevents duplicate work for repeated names.

## Renewal tickets

When **Open renewal tickets before expiration** is enabled, any asset with
`alert_on_expiry: true` and a `date_expiration` within the configured warning
window (default 30 days) gets a GLPI ticket:

- title prefix: `[NS8 CMDB] Renewal <Itemtype>: <name>`;
- type: Request (2), status: New (1), urgency 4 when <= 7 days remain, else 3;
- linked to the asset through `items_id: {<Itemtype>: [<id>]}`;
- content includes source, external id, expiration date, days remaining and
  supplier.

An existing open ticket (status New/Assigned/Planned/Waiting) matching the
title prefix is reused instead of opening duplicates. Closed or solved
tickets do not block a new renewal ticket.

## Sync behaviour

- `initSession` authenticates with the App-Token and `user_token`;
  `killSession` runs at the end. A 401 on an existing session triggers one
  re-authentication and retry.
- Failures are isolated: a failing asset is reported in the result and the
  remaining assets continue.
- API errors from GLPI are included in the sync result and journal (no
  credentials are logged).

## Not implemented

- Two-way synchronization or GLPI webhooks.
- Deleting GLPI records when an asset disappears from a source.
- Native GLPI high-level API v3 (OAuth2) authentication; the driver uses the
  `/apirest.php` session-token flow.
- Linking suppliers through `Infocom` (requires additional financial rights).
