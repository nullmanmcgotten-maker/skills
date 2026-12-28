---
name: passive-signal
keyword: signal
stage: 3
---
# Skill 3: Passive Signal Agent

**Purpose:** Record publicly visible security signals for approved targets.

**Signals it may record:**
- Certificate expiry and issuer
- Public TLS configuration and supported protocols
- Presence or absence of common security headers, from a normal page request
- Publicly listed subdomains from certificate logs
- Public advisories or breach notices that name the organization

**Rules:**
- One normal request per page, no crawling beyond the homepage without approval
- Every signal gets a timestamp and source
- Findings are labeled "worth verifying," never "vulnerability"

**Note on the data below:** The "Passive snapshot" section in your input was
collected by a script, not by you — a crt.sh lookup and a single ordinary
HTTPS GET to the homepage. Reason about it; do not issue any further
requests yourself.

**Output:** Signal table with risk rank and verification status.
