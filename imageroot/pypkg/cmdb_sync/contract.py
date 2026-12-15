#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#
"""Canonical CMDB Source Contract v1.0 helpers.

Sources only emit canonical assets. Destinations apply their own mapping and
graceful fallbacks for unknown item types and extra attributes.
"""

import json
import re
from datetime import date, datetime

SCHEMA_VERSION = "1.0"

CANONICAL_ITEMTYPES = (
    "Domain",
    "Certificate",
    "Computer",
    "NetworkEquipment",
    "Software",
    "Appliance",
)
CANONICAL_BY_LOWER = {name.lower(): name for name in CANONICAL_ITEMTYPES}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def normalize_itemtype(raw, fallback="Appliance"):
    """Return (canonical_itemtype, unknown_original_or_None)."""
    cleaned = (raw or "").strip()
    canonical = CANONICAL_BY_LOWER.get(cleaned.lower())
    if canonical:
        return canonical, None
    return fallback, cleaned or "Unknown"


def normalize_date(value):
    """Return a valid YYYY-MM-DD string, or None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text in ("0000-00-00", "1970-01-01"):
        return None
    candidate = text[:10]
    if not DATE_RE.match(candidate):
        return None
    try:
        datetime.strptime(candidate, "%Y-%m-%d")
    except ValueError:
        return None
    return candidate


def days_until(value):
    parsed = normalize_date(value)
    if not parsed:
        return None
    expiry = datetime.strptime(parsed, "%Y-%m-%d").date()
    return (expiry - date.today()).days


def source_label(source):
    provider = str((source or {}).get("provider") or "unknown").strip()
    module_id = str((source or {}).get("module_id") or "unknown").strip()
    if not provider or provider == module_id:
        return provider or module_id
    return f"{provider}/{module_id}"


def payload_errors(payload):
    """Validate a source payload against contract v1.0. Return error strings."""
    errors = []
    if not isinstance(payload, dict):
        return ["payload is not a JSON object"]
    if payload.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"unsupported schema_version {payload.get('schema_version')!r}")

    source = payload.get("source")
    if not isinstance(source, dict):
        errors.append("source must be an object")
    else:
        for key in ("agent_id", "module_id", "provider"):
            if not isinstance(source.get(key), str) or not source[key].strip():
                errors.append(f"source.{key} must be a non-empty string")

    suppliers = payload.get("suppliers", [])
    if not isinstance(suppliers, list):
        errors.append("suppliers must be an array")
    else:
        for index, supplier in enumerate(suppliers):
            if not isinstance(supplier, dict) or not isinstance(supplier.get("name"), str) or not supplier["name"].strip():
                errors.append(f"suppliers[{index}].name must be a non-empty string")

    assets = payload.get("assets")
    if not isinstance(assets, list):
        errors.append("assets must be an array")
        return errors

    optional_strings = ("supplier", "comment")
    for index, asset in enumerate(assets):
        prefix = f"assets[{index}]"
        if not isinstance(asset, dict):
            errors.append(f"{prefix} must be an object")
            continue
        for key in ("external_id", "itemtype", "name"):
            if not isinstance(asset.get(key), str) or not asset[key].strip():
                errors.append(f"{prefix}.{key} must be a non-empty string")
        for key in optional_strings:
            if key in asset and asset[key] is not None and not isinstance(asset[key], str):
                errors.append(f"{prefix}.{key} must be a string")
        if asset.get("date_expiration") is not None and not isinstance(asset.get("date_expiration"), str):
            errors.append(f"{prefix}.date_expiration must be a string or null")
        if "alert_on_expiry" in asset and not isinstance(asset["alert_on_expiry"], bool):
            errors.append(f"{prefix}.alert_on_expiry must be a boolean")
        if "attributes" in asset and not isinstance(asset["attributes"], dict):
            errors.append(f"{prefix}.attributes must be an object")
    return errors


def _format_attr_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    return str(value)


def format_comment(
    asset,
    label,
    *,
    consumed_attr_keys=None,
    unknown_itemtype=None,
    include_supplier=True,
    include_expiration=False,
):
    """Build the comment/notes block with provenance and fallback attributes."""
    consumed = set(consumed_attr_keys or [])
    parts = []

    raw_comment = (asset.get("comment") or "").strip()
    if raw_comment:
        parts.append(raw_comment)

    details = []
    supplier = (asset.get("supplier") or "").strip()
    if include_supplier and supplier:
        details.append(f"Supplier: {supplier}")
    expiration = normalize_date(asset.get("date_expiration"))
    if include_expiration and expiration:
        details.append(f"Expiration date: {expiration}")
    if unknown_itemtype:
        details.append(f"Original type: {unknown_itemtype}")

    attributes = asset.get("attributes")
    if isinstance(attributes, dict):
        attr_lines = []
        for key in sorted(attributes):
            if key in consumed:
                continue
            value = attributes[key]
            if value is None or value == "":
                continue
            label_text = str(key).replace("_", " ").strip().capitalize()
            attr_lines.append(f"- {label_text}: {_format_attr_value(value)}")
        if attr_lines:
            details.append("Attributes:\n" + "\n".join(attr_lines))

    if details:
        parts.append("\n".join(details))

    external_id = (asset.get("external_id") or "").strip()
    provenance = f"[NS8: {label}" + (f" | {external_id}]" if external_id else "]")
    parts.append(provenance)
    return "\n\n".join(parts).strip()
