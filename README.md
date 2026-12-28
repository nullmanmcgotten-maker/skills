# SecFlow Telegram agent

This project runs the existing SecFlow agent pipeline through Telegram. Agent
work happens in the background, and the complete result is sent back to the
Telegram chat rather than being scraped from the terminal.

## Setup

```bash
bash setup.sh
```

Edit `.env` and add:

- `TELEGRAM_BOT_TOKEN`: the token from Bot Father.
- At least one of `GOOGLE_API_KEY`, `MISTRAL_API_KEY`, `OPENROUTER_API_KEY`, or
  `GROQ_API_KEY`.

No other credential is required. `AI_PROVIDER=auto` selects the first configured
provider for `/agent`; you can instead choose `google`, `mistral`, `openrouter`,
or `groq`. `AI_MODEL` is an optional model override. The optional
`ADMIN_CHAT_ID` can pre-authorize a chat, but normally the first `/start`
registers the admin chat and user. Keep the bot token and `.env` private.

Start the bot:

```bash
.venv/bin/python bot.py
```

Then send `/start` in Telegram and use `/help`.

## Telegram commands

```text
/agent <task>                         General AI task
/discover [task]                      Start discovery
/scope <run_id> [task]                Validate a discovery run
/signal <run_id> <domain> [task]      Run the passive signal stage
/disclose <run_id> [task]             Run the disclosure stage
/status                               Recent runs
/audit <group>                        Audit trail for a run group
```

Stage results include **Approve** and **Reject** buttons. Approving discovery
starts scope automatically; approving scope asks for the domain needed by the
signal stage; approving signal starts disclosure automatically. The existing
code-level approved-domain check still applies to signal runs.

Generated artifacts and `audit.db` are stored in `runs/` and the project directory.
Set `SECFLOW_HOME` in `.env` to use a different data directory. The extensionless
`secflow` file remains available as a CLI compatibility entry point, but the
Telegram bot is the intended interface.
