"""MDDB plane map — collection -> home instance, stdlib-only.

Split out of mddb_client.py so standalone scripts (report-*, cms_regen,
scenario-live, nest-bench-update, ops-health-report) can resolve the
canonical plane for a collection without importing httpx.

Planes (verified 2026-12-13, lesson-4cb72911f22e):
  :11023 memory/leader — ada-ha-bank-*, devin-*, nlm-answers, device-*
  :11025 ada-ops       — ada-ha-events/actions/snapshots/recall-summary/
                         scenario-reports, yomi-digest
  :11026 host-logs     — host-logs*, device-telemetry, nest-heartbeats...
  :11027 content/CMS   — ada-cms-*, chaba-*, kb-*, documents, ssot...
"""

from __future__ import annotations

import os

MDDB_BASE_URL = os.environ.get(
    "MDDB_BASE_URL", "http://127.0.0.1:11023/v1").rstrip("/")

# Ada-ops store: events/actions/snapshots/recall/scenario reports —
# high-volume, no embedding provider. Unset used to fall back to the
# leader's parked pre-split residue (KNB-2258).
MDDB_OPS_URL = (os.environ.get("MDDB_OPS_URL")
                or "http://100.123.163.11:11025/v1").rstrip("/")

# CMS/content store: chaba-owned collections (reports, cms pages, kb
# mirror, ssot docs). Same default-plane rule as ops.
MDDB_CMS_URL = (os.environ.get("MDDB_CMS_URL")
                or "http://100.102.134.91:11027/v1").rstrip("/")

# Host-logs/telemetry plane — separate from ada-ops even though both are
# "ops-ish": the shipper writes explicit :11026 URLs.
MDDB_LOGS_URL = (os.environ.get("MDDB_LOGS_URL")
                 or "http://100.102.134.91:11026/v1").rstrip("/")

# Prefix match — per-instance names (ada-ha-events-tony) route with
# their family. Keep in sync with docs/kb/mddb-ops-split.md.
OPS_COLLECTION_PREFIXES = (
    "host-logs",
    "ada-ha-events-",
    "ada-ha-actions-",
    "ada-ha-snapshots-",
    "ada-ha-recall-summary-",
    "ada-ha-scenario-reports",
    "ada-ha-memory-search-",
    "yomi-digest",
)


def is_ops_collection(name: str) -> bool:
    return any(name.startswith(p) for p in OPS_COLLECTION_PREFIXES)


# Chaba/content plane — prefix families plus a few exact names.
CMS_COLLECTION_PREFIXES = ("ada-cms-", "chaba-", "kb-")
CMS_COLLECTION_EXACT = {
    "documents", "infrastructure-ssot", "devin-kb", "ssot",
    "ada-tools", "ada-scenario", "ada-session-audit", "ada-tool-profile",
}


def is_cms_collection(name: str) -> bool:
    return name in CMS_COLLECTION_EXACT or any(
        name.startswith(p) for p in CMS_COLLECTION_PREFIXES)


# Host-logs plane — checked BEFORE is_ops_collection because "host-logs"
# also sits in OPS_COLLECTION_PREFIXES (deployments that point
# MDDB_OPS_URL at :11026 rely on that).
LOGS_COLLECTION_PREFIXES = ("host-logs", "device-telemetry")
LOGS_COLLECTION_EXACT = {
    "ada-nest-heartbeats", "health-probe", "chaba-watchdog",
}


def is_logs_collection(name: str) -> bool:
    return name in LOGS_COLLECTION_EXACT or any(
        name.startswith(p) for p in LOGS_COLLECTION_PREFIXES)


def plane_base_for(collection: str, default: str | None = None) -> str:
    """Canonical base URL for a collection's home plane.

    logs -> MDDB_LOGS_URL, ops -> MDDB_OPS_URL, cms -> MDDB_CMS_URL,
    everything else -> `default` or MDDB_BASE_URL. For standalone
    scripts that talk to several planes through one MDDB_* env.
    """
    name = collection or ""
    if is_logs_collection(name):
        return MDDB_LOGS_URL
    if is_ops_collection(name):
        return MDDB_OPS_URL
    if is_cms_collection(name):
        return MDDB_CMS_URL
    return (default or MDDB_BASE_URL).rstrip("/")
