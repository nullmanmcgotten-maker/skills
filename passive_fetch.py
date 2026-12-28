#!/usr/bin/env python3
"""Passive, read-only helpers for the `signal` stage.

Everything here does exactly what an ordinary browser or `curl` request does:
one HTTPS GET to the homepage, reading the certificate a server already
presents during a normal TLS handshake, or a public, unauthenticated API
lookup (crt.sh). Nothing here opens extra ports, brute-forces anything,
submits forms, or crawls past the homepage.
"""
import datetime
import json
import socket
import ssl

import httpx

SECURITY_HEADERS = [
    "strict-transport-security",
    "content-security-policy",
    "x-frame-options",
    "x-content-type-options",
    "referrer-policy",
    "permissions-policy",
]


def crtsh_subdomains(domain: str, timeout: float = 15.0) -> list:
    """Public certificate-transparency lookup. No contact with the target at all."""
    url = f"https://crt.sh/?q=%25.{domain}&output=json"
    try:
        r = httpx.get(url, timeout=timeout)
        r.raise_for_status()
        rows = r.json()
    except Exception as exc:  # noqa: BLE001 - surfaced to the model as data, not raised
        return [f"[crt.sh lookup failed: {exc}]"]
    names = set()
    for row in rows:
        for n in row.get("name_value", "").split("\n"):
            names.add(n.strip().lstrip("*."))
    return sorted(names)


def tls_cert_info(hostname: str, port: int = 443, timeout: float = 10.0) -> dict:
    """Reads the certificate the server already presents during the normal TLS
    handshake - the same thing a browser padlock shows. No scanning of other ports."""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((hostname, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=hostname) as tls:
                cert = tls.getpeercert()
        return {
            "subject": dict(x[0] for x in cert.get("subject", ())),
            "issuer": dict(x[0] for x in cert.get("issuer", ())),
            "not_before": cert.get("notBefore"),
            "not_after": cert.get("notAfter"),
            "san": [v for (k, v) in cert.get("subjectAltName", ()) if k == "DNS"],
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def homepage_headers(url: str, timeout: float = 15.0) -> dict:
    """One normal GET request to the homepage - exactly like opening it in a browser."""
    try:
        r = httpx.get(
            url,
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (passive-signal-check)"},
        )
        present = {h: r.headers.get(h) for h in SECURITY_HEADERS if h in r.headers}
        missing = [h for h in SECURITY_HEADERS if h not in r.headers]
        return {
            "status_code": r.status_code,
            "final_url": str(r.url),
            "headers_present": present,
            "headers_missing": missing,
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def passive_snapshot(host: str, target_url: str) -> str:
    """Builds the one Markdown block fed to the signal-stage model: everything in
    it came from a public CT log or a single normal page load - one request each."""
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    subs = crtsh_subdomains(host)
    cert = tls_cert_info(host)
    hdrs = homepage_headers(target_url)
    sub_lines = "\n".join(f"- {s}" for s in subs[:50]) or "- (none found)"
    return (
        f"### Passive snapshot for {host} (fetched {now} UTC)\n\n"
        f"**crt.sh subdomains ({len(subs)} found, showing up to 50):**\n{sub_lines}\n\n"
        f"**TLS certificate (from the normal handshake):**\n"
        f"```json\n{json.dumps(cert, indent=2)}\n```\n\n"
        f"**Homepage response (one GET request):**\n"
        f"```json\n{json.dumps(hdrs, indent=2)}\n```\n"
    )
