"""Collect facts that show which data plane, cloud and region a task runs on.

Every lookup is best-effort with a short timeout: a blocked metadata endpoint
or missing env var shows up as "unavailable" instead of failing the task.
Nothing here needs credentials.
"""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import urllib.request
from pathlib import Path

TIMEOUT = 2  # seconds per network lookup


def _http(url: str, headers: dict | None = None, method: str = "GET") -> str | None:
    try:
        req = urllib.request.Request(url, headers=headers or {}, method=method)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.read().decode().strip()
    except Exception:
        return None


def _aws() -> dict | None:
    """EC2 instance metadata (IMDSv2). Pods reach it only when the node allows a hop limit of 2;
    EKS nodes default to 1, which blocks pods (see _aws_from_egress for the fallback)."""
    token = _http(
        "http://169.254.169.254/latest/api/token",
        headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"},
        method="PUT",
    )
    if not token:
        return None
    doc = _http(
        "http://169.254.169.254/latest/dynamic/instance-identity/document",
        headers={"X-aws-ec2-metadata-token": token},
    )
    if not doc:
        return None
    d = json.loads(doc)
    return {
        "cloud": "aws",
        "region": d.get("region"),
        "zone": d.get("availabilityZone"),
        "instance_type": d.get("instanceType"),
        "instance_id": d.get("instanceId"),
    }


def _aws_from_egress(ip: str) -> dict | None:
    """Match the egress IP (the VPC's NAT gateway) against AWS's published EC2 ranges.

    Needs no metadata access, so it works on EKS nodes with an IMDS hop limit of 1.
    """
    try:
        addr = ipaddress.ip_address(ip)
        with urllib.request.urlopen("https://ip-ranges.amazonaws.com/ip-ranges.json", timeout=15) as resp:
            prefixes = json.load(resp)["prefixes"]
    except Exception:
        return None
    hits = [ipaddress.ip_network(p["ip_prefix"]) for p in prefixes
            if p["service"] == "EC2" and addr in ipaddress.ip_network(p["ip_prefix"])]
    if not hits:
        return None
    best = max(hits, key=lambda n: n.prefixlen)
    region = next(p["region"] for p in prefixes if p["service"] == "EC2" and p["ip_prefix"] == str(best))
    return {"cloud": "aws", "region": region, "source": f"egress IP in AWS EC2 range {best}"}


def _gcp() -> dict | None:
    """GCE/GKE metadata server. Works with or without Workload Identity for these keys."""
    base = "http://metadata.google.internal/computeMetadata/v1/"
    hdr = {"Metadata-Flavor": "Google"}
    project = _http(base + "project/project-id", hdr)
    if project is None:
        return None
    zone = _http(base + "instance/zone", hdr) or ""
    return {
        "cloud": "gcp",
        "project": project,
        "zone": zone.rsplit("/", 1)[-1] or None,
        "gke_cluster": _http(base + "instance/attributes/cluster-name", hdr),
        "gke_location": _http(base + "instance/attributes/cluster-location", hdr),
    }


def _namespace() -> str | None:
    p = Path("/var/run/secrets/kubernetes.io/serviceaccount/namespace")
    return p.read_text().strip() if p.exists() else None


def collect(dag_file: str) -> dict:
    """Return everything we know about where this task is running."""
    here = Path(dag_file).resolve()
    egress = _http("https://checkip.amazonaws.com") or "unavailable"
    meta = _aws() or _gcp() or (egress != "unavailable" and _aws_from_egress(egress)) or "unavailable"
    return {
        # Set per deployment by the lab bootstrap (Houston environment variables).
        "declared": {
            "dataplane": os.getenv("LAB_DATAPLANE", "unset"),
            "cloud": os.getenv("LAB_CLOUD", "unset"),
            "region": os.getenv("LAB_REGION", "unset"),
            "pillar": os.getenv("LAB_PILLAR", "unset"),
        },
        # Derived from the git-sync checkout: pillars/<pillar>/<team>/<file>.
        "repo_path": {"pillar_dir": here.parent.parent.name, "team_dir": here.parent.name},
        # Discovered at runtime; independent of anything the lab declared.
        "observed": {
            "cloud_metadata": meta,
            "egress_ip": egress,
            "pod": socket.gethostname(),
            "namespace": _namespace(),
            "k8s_api": os.getenv("KUBERNETES_SERVICE_HOST"),
        },
    }


def render(info: dict) -> str:
    d, o = info["declared"], info["observed"]
    meta = o["cloud_metadata"]
    if isinstance(meta, dict):
        where = f"{meta['cloud']} / {meta.get('region') or meta.get('gke_location') or meta.get('zone')}"
        detail = ", ".join(f"{k}={v}" for k, v in meta.items() if k != "cloud" and v)
    else:
        where, detail = "unknown (metadata endpoint blocked)", ""
    lines = [
        "=" * 72,
        f"WHEREAMI  data plane: {d['dataplane']}   pillar: {d['pillar']}",
        "=" * 72,
        f"declared  : cloud={d['cloud']} region={d['region']}",
        f"observed  : {where}",
        f"metadata  : {detail}",
        f"egress ip : {o['egress_ip']}",
        f"pod       : {o['pod']}  (namespace {o['namespace']}, k8s api {o['k8s_api']})",
        f"repo path : pillars/{info['repo_path']['pillar_dir']}/{info['repo_path']['team_dir']}",
        "=" * 72,
    ]
    return "\n".join(lines)
