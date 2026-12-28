#!/usr/bin/env python3
"""SecFlow agent pipeline.

The same execution function is used by the CLI and the Telegram bot.  The bot
calls it in a worker thread and sends the returned Markdown to Telegram; it
does not need to scrape terminal output.
"""

import argparse
import datetime
import os
import sqlite3

import httpx
import yaml

from app_config import BASE, ensure_directories, input_path, resource_path
from passive_fetch import passive_snapshot
from provider_utils import provider_error_message


class StageError(RuntimeError):
    """An agent error that can be shown safely in a chat or CLI."""


def get_db() -> sqlite3.Connection:
    """Open the audit database and create its schema when necessary."""
    ensure_directories()
    conn = sqlite3.connect(BASE / "audit.db", timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_group TEXT,
            stage TEXT,
            provider_model TEXT,
            input_text TEXT,
            output_md TEXT,
            status TEXT,
            created_at TEXT,
            approved_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS bot_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def get_stage_config(stage: str) -> dict:
    """Load one stage's provider and workflow configuration."""
    try:
        stages = yaml.safe_load(resource_path("providers.yaml").read_text()) or {}
        return stages[stage]
    except (FileNotFoundError, KeyError, yaml.YAMLError) as exc:
        raise StageError(f"Unknown or invalid agent stage '{stage}'.") from exc


def extract_approved_domains(scope_output_md: str) -> list[str]:
    """Read only the explicitly approved domain section from a scope run."""
    domains, in_section = [], False
    for line in scope_output_md.splitlines():
        if line.strip().lower().startswith("## approved domains"):
            in_section = True
            continue
        if in_section:
            if line.strip().startswith("#"):
                break
            cleaned = line.strip().lstrip("-*0123456789. `").strip("` ")
            if cleaned:
                domains.append(cleaned.lower())
    return domains


def _read_input(filename: str) -> str:
    path = input_path(filename)
    return path.read_text() if path else ""


def execute_stage(
    stage: str,
    user_input: str,
    from_run: int | None = None,
    group: str | None = None,
    host: str | None = None,
) -> dict:
    """Execute one stage and return its result instead of printing it.

    The returned ``output`` is the complete agent response.  The caller decides
    how to deliver it (Telegram, CLI, or another interface).
    """
    conn = get_db()
    try:
        config = get_stage_config(stage)
        prev = None

        # A stage that needs earlier output must reference an approved run of
        # exactly the required stage.  This check is deliberately code-level,
        # rather than relying on the model to follow the workflow.
        if config["requires_prev_stage"]:
            if from_run is None:
                raise StageError(
                    f"Stage '{stage}' requires --from-run <ID> from an approved "
                    f"'{config['requires_prev_stage']}' run."
                )
            prev = conn.execute("SELECT * FROM runs WHERE id = ?", (from_run,)).fetchone()
            if not prev or prev["stage"] != config["requires_prev_stage"]:
                raise StageError(
                    f"Run #{from_run} is not a valid '{config['requires_prev_stage']}' run."
                )
            if prev["status"] != "APPROVED":
                raise StageError(
                    f"Run #{from_run} is '{prev['status']}'. Approve it in Telegram first."
                )
            group = prev["run_group"]
            user_input = (
                f"### Approved output from run #{from_run} ({prev['stage']}):\n"
                f"{prev['output_md']}\n\n### Additional context:\n{user_input}"
            )

        # The signal stage has an additional host allow-list check.  Never
        # turn a missing scope list into an allow-all rule.
        if stage == "signal":
            if not host:
                raise StageError("The signal stage requires a host: /signal <run_id> <domain> [task].")
            approved = extract_approved_domains(prev["output_md"]) if prev else []
            if host.lower() not in approved:
                raise StageError(
                    f"'{host}' is not listed under '## Approved domains' in run #{from_run}. "
                    f"Approved hosts: {', '.join(approved) or '(none found)'}"
                )

        api_key = os.environ.get(config["api_key_env"], "").strip()
        if not api_key:
            raise StageError(
                f"Missing {config['api_key_env']}. Add it to .env before running '{stage}'."
            )

        if stage == "signal" and config.get("passive_fetch"):
            snapshot = passive_snapshot(host, f"https://{host}")
            user_input = f"{snapshot}\n\n{user_input}"

        group = group or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
        try:
            skill_md = resource_path(config["skill_file"]).read_text()
        except FileNotFoundError as exc:
            raise StageError(str(exc)) from exc

        system_prompt = (
            f"{skill_md}\n\n## Active mandate\n{_read_input('mandate.md')}"
            f"\n\n## Exclusion list\n{_read_input('exclusions.md')}"
        )

        try:
            response = httpx.post(
                f"{config['base_url'].rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": config["model"],
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_input},
                    ],
                    "temperature": 0.2,
                },
                timeout=120,
            )
            response.raise_for_status()
            output_md = response.json()["choices"][0]["message"]["content"]
        except httpx.HTTPStatusError as exc:
            detail = provider_error_message(exc.response)
            raise StageError(
                f"The {stage} provider request failed (HTTP {exc.response.status_code}): {detail}"
            ) from exc
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise StageError(f"The {stage} provider request failed: {exc}") from exc

        if not isinstance(output_md, str) or not output_md.strip():
            raise StageError(f"The {stage} provider returned an empty response.")

        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        cursor = conn.execute(
            "INSERT INTO runs "
            "(run_group, stage, provider_model, input_text, output_md, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'PENDING', ?)",
            (group, stage, config["model"], user_input, output_md, now),
        )
        conn.commit()
        run_id = cursor.lastrowid

        out_path = BASE / "runs" / f"run-{run_id:03d}-{stage}.md"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_md)

        return {
            "run_id": run_id,
            "run_group": group,
            "stage": stage,
            "provider_model": config["model"],
            "output": output_md,
            "path": str(out_path),
            "status": "PENDING",
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="secflow")
    sub = parser.add_subparsers(dest="cmd", required=True)

    for keyword in ("discover", "scope", "signal", "disclose"):
        stage_parser = sub.add_parser(keyword)
        stage_parser.add_argument("-i", "--input", default="Proceed using the active mandate and inputs.")
        stage_parser.add_argument("--from-run", type=int, help="approved previous-stage run ID")
        stage_parser.add_argument("-g", "--group", help="audit group label")
        if keyword == "signal":
            stage_parser.add_argument("--host", help="domain on the approved scope list")

    sub.add_parser("status")
    audit_parser = sub.add_parser("audit")
    audit_parser.add_argument("-g", "--group", required=True)
    args = parser.parse_args()

    if args.cmd in ("discover", "scope", "signal", "disclose"):
        try:
            result = execute_stage(
                args.cmd,
                args.input,
                args.from_run,
                args.group,
                host=getattr(args, "host", None),
            )
        except StageError as exc:
            parser.exit(1, f"Error: {exc}\n")
        # The Telegram bot delivers result["output"] to the chat.  Keep the
        # compatibility CLI from duplicating agent output on the terminal.
        print(f"Run #{result['run_id']} saved to {result['path']}")
        return

    conn = get_db()
    try:
        if args.cmd == "status":
            rows = conn.execute(
                "SELECT id, run_group, stage, provider_model, status, created_at "
                "FROM runs ORDER BY id DESC LIMIT 15"
            ).fetchall()
            for row in rows:
                print(
                    f"#{row['id']:03d} | {row['run_group']} | {row['stage']:<8} | "
                    f"{row['status']} | {row['provider_model']}"
                )
        elif args.cmd == "audit":
            rows = conn.execute(
                "SELECT * FROM runs WHERE run_group = ? ORDER BY id ASC", (args.group,)
            ).fetchall()
            report = [f"# Audit trail: {args.group}\n"]
            for row in rows:
                report.append(
                    f"## Run #{row['id']} — {row['stage'].upper()} ({row['status']})\n"
                    f"- **Model:** {row['provider_model']}\n"
                    f"- **Created:** {row['created_at']}\n"
                    f"- **Approved:** {row['approved_at']}\n\n{row['output_md']}\n---\n"
                )
            audit_file = BASE / "runs" / f"AUDIT-{args.group}.md"
            audit_file.parent.mkdir(parents=True, exist_ok=True)
            audit_file.write_text("\n".join(report))
            print(f"Audit exported to {audit_file}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
