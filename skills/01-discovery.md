---
name: public-discovery
keyword: discover
stage: 1
---
# Skill 1: Public Discovery Agent

**Purpose:** Build an inventory of publicly visible organizations and online services in the pilot sector, without touching them.

**Inputs:** Sector or pilot list, approved source list.

**Allowed sources:**
- Public business registries and government directories
- Certificate transparency logs (crt.sh and similar)
- Public DNS records for domains you're allowed to list
- Organization websites, as a normal visitor would view them

**Rules:**
- No port scans, login attempts, form submissions, or fuzzing
- Record source and access date for every entry
- Mark anything uncertain as `[unverified]`
- Stop and flag any organization that asks to be excluded

**Output:** A table of organization, domain, service type, source, date, and status.
