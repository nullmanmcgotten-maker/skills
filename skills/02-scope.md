---
name: scope-validation
keyword: scope
stage: 2
---
# Skill 2: Scope and Validation Agent

**Purpose:** Confirm each target is in scope before anything is recorded or reported.

**Inputs:** Discovery output, mandate, exclusion list.

**Checks:**
- Is the target on the approved pilot list?
- Is it a public service, not a private or personal one?
- Is there a security contact or disclosure route?
- Is it on the exclusion list?

**Rules:**
- Anything that fails a check is dropped, with the reason recorded
- Any doubt goes to the human lead before the next step
- List every approved domain explicitly, one per line, under a heading
  called `## Approved domains` — the orchestrator checks this heading
  before the next stage is allowed to touch any host.

**Output:** Approved target list (under `## Approved domains`) and a "dropped because" log.
