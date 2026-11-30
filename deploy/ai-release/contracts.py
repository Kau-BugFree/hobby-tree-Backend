"""Strict, offline contracts for a single API image release (no secrets)."""
import hashlib
import json
import math
import re
from datetime import datetime, timedelta, timezone

SERVICES = {"recommender": "ai-recommender", "coach": "ai-coach", "item-api": "ai-items"}
REGISTRY = "494915081306.dkr.ecr.ap-northeast-2.amazonaws.com"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def full_sha(value, size=64):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{%d}" % size, value) is not None


def validate_manifest(m):
    require(set(m) == {"version", "id", "service", "image", "previousImage", "sourceSha",
                       "dataContract", "reviewedFindings", "reviewExpiresAt"}, "MANIFEST_FIELDS")
    require(m["version"] == 1 and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", m["id"]), "RELEASE_ID")
    require(m["service"] in SERVICES and full_sha(m["sourceSha"], 40), "SOURCE_OR_SERVICE")
    prefix = REGISTRY + "/hobbytree/" + SERVICES[m["service"]] + "@sha256:"
    for field in ("image", "previousImage"):
        require(m[field].startswith(prefix) and full_sha(m[field][len(prefix):]), "IMMUTABLE_IMAGE")
    require(m["image"] != m["previousImage"], "IMAGE_UNCHANGED")
    require(full_sha(m["dataContract"]), "DATA_CONTRACT_REQUIRED")
    require(isinstance(m["reviewedFindings"], list), "FINDINGS_REQUIRED")
    for row in m["reviewedFindings"]:
        require(isinstance(row, list) and len(row) == 4 and all(isinstance(x, str) and x for x in row),
                "INVALID_REVIEW")
    require(len({tuple(x) for x in m["reviewedFindings"]}) == len(m["reviewedFindings"]), "DUPLICATE_REVIEW")
    return m


def iso_time(value):
    require(isinstance(value, str), "SCAN_TIME_FORMAT")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("SCAN_TIME_FORMAT") from None
    require(result.utcoffset() is not None, "SCAN_TIMEZONE")
    return result


def scan_time(value):
    """ECR CLI supports ISO timestamps and numeric wire-format epoch seconds."""
    if type(value) in (int, float):
        try:
            require(math.isfinite(value), "SCAN_TIME_FORMAT")
            return datetime.fromtimestamp(value, timezone.utc)
        except (OverflowError, OSError, ValueError):
            raise ValueError("SCAN_TIME_FORMAT") from None
    return iso_time(value)


def scan_gate(m, report, now=None):
    """All severities reviewed against this exact image; do not silently whitelist new findings."""
    validate_manifest(m)
    now = now or datetime.now(timezone.utc)
    require(now < iso_time(m["reviewExpiresAt"]) <= now + timedelta(days=7), "REVIEW_EXPIRED_OR_TOO_LONG")
    require(report.get("registryId") == REGISTRY.split(".")[0]
            and report.get("repositoryName") == "hobbytree/" + SERVICES[m["service"]]
            and report.get("imageId", {}).get("imageDigest") == m["image"].split("@")[1], "SCAN_IDENTITY")
    require(report.get("imageScanStatus", {}).get("status") == "COMPLETE", "SCAN_INCOMPLETE")
    require(not report.get("nextToken") and not report.get("NextToken"), "SCAN_PAGINATED")
    scan = report["imageScanFindings"]
    require("enhancedFindings" not in scan, "BASIC_SCAN_ONLY")
    for key in ("imageScanCompletedAt", "vulnerabilitySourceUpdatedAt"):
        require(timedelta(0) <= now - scan_time(scan[key]) <= timedelta(hours=24), "SCAN_STALE")
    actual, counts = set(), {}
    for finding in scan["findings"]:
        attributes = finding["attributes"]
        attrs = {a["key"]: a["value"] for a in attributes}
        require(len(attrs) == len(attributes), "SCAN_DUPLICATE_ATTRIBUTE")
        require(not any(v for k, v in attrs.items() if "fix" in k.lower()), "FIX_REVIEW_REQUIRED")
        row = (finding["name"], attrs["package_name"], attrs["package_version"], finding["severity"])
        require(row not in actual, "SCAN_DUPLICATE_FINDING")
        actual.add(row)
        counts[row[3]] = counts.get(row[3], 0) + 1
    require(actual <= {tuple(row) for row in m["reviewedFindings"]}, "UNREVIEWED_FINDING")
    supplied = scan["findingSeverityCounts"]
    require(all(type(v) is int and v >= 0 for v in supplied.values()), "SCAN_COUNTS")
    require(counts == {k: v for k, v in supplied.items() if v}, "SCAN_TRUNCATED")


def compose_contract(config, service):
    """Managed API digests have a separate approved ledger; DB/other images remain pinned."""
    value = json.loads(json.dumps(config))
    require(service in SERVICES, "MANAGED_API_REQUIRED")
    for name in SERVICES:
        if name in value["services"]:
            value["services"][name].pop("image", None)
    return fingerprint(value)


def approved_images(policy, records):
    images = {name: service["initialImage"] for name, service in policy["services"].items()}
    for record in sorted(records, key=lambda r: r["createdNs"]):
        if record["stage"] != "completed":
            continue
        m = validate_manifest(record["manifest"])
        require(record["manifestHash"] == fingerprint(m), "APPROVED_LEDGER_INTEGRITY")
        require(images[m["service"]] == m["previousImage"], "APPROVED_LEDGER_CHAIN")
        images[m["service"]] = m["image"]
    return images


def runtime_contract(info):
    # Compare effective values, including image defaults. An image changing defaults is NOT image-only.
    config = info["Config"]
    config = dict(config, Env=sorted(config.get("Env") or []))
    return fingerprint({
        "config": {k: config.get(k) for k in ("User", "Env", "Entrypoint", "Cmd", "WorkingDir", "Healthcheck")},
        "mounts": sorted([{k: m.get(k) for k in ("Type", "Source", "Destination", "RW", "Propagation")}
                          for m in info["Mounts"]], key=lambda m: m["Destination"]),
        "host": {k: info["HostConfig"].get(k) for k in
                 ("ReadonlyRootfs", "Privileged", "CapDrop", "CapAdd", "SecurityOpt", "PortBindings",
                  "Memory", "MemorySwap", "NanoCpus", "PidsLimit", "DeviceRequests", "RestartPolicy")},
        "networkMode": info["HostConfig"].get("NetworkMode"),
        "networks": sorted(info.get("NetworkSettings", {}).get("Networks", {})),
    })
