#!/usr/bin/env python3
"""Telegram interface for the SecFlow agent.

Run ``python bot.py`` after adding credentials to .env.  Agent work runs in a
worker thread so a slow provider does not block Telegram updates.  Complete
outputs are sent back to the originating chat, including long outputs split at
Telegram's message limit.
"""

import asyncio
import datetime
import os
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from agent import run_agent
from secflow import execute_stage, get_db, get_stage_config


DEFAULT_INPUT = "Proceed using the active mandate and inputs."
MESSAGE_LIMIT = 3900
_BACKGROUND_TASKS: set[asyncio.Task] = set()

HELP_TEXT = """SecFlow agent commands:
/agent <task> — run a general AI task
/discover [task] — start public discovery
/scope <run_id> [task] — validate an approved discovery run
/signal <run_id> <domain> [task] — run the passive signal stage
/disclose <run_id> [task] — draft the disclosure stage
/status — show recent runs
/audit <group> — send an audit trail

Stage runs include Approve and Reject buttons. Approving a stage can start the
next non-signal stage automatically. The signal stage needs an approved domain.

Use /start first if the bot asks you to register this chat."""


def _get_setting(key: str) -> str | None:
    conn = get_db()
    try:
        row = conn.execute("SELECT value FROM bot_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None
    finally:
        conn.close()


def _set_setting(key: str, value: str) -> None:
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO bot_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()


def _env_admin_chat_id() -> int | None:
    value = os.environ.get("ADMIN_CHAT_ID", "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _is_authorized(chat_id: int, user_id: int) -> bool:
    stored_chat = _get_setting("admin_chat_id")
    stored_user = _get_setting("admin_user_id")
    try:
        admin_chat = int(stored_chat) if stored_chat else _env_admin_chat_id()
        admin_user = int(stored_user) if stored_user else None
    except (TypeError, ValueError):
        return False
    if admin_chat is None or chat_id != admin_chat:
        return False
    return admin_user is None or user_id == admin_user


async def _authorize(update: Update) -> bool:
    chat = update.effective_chat
    user = update.effective_user
    if chat and user and _is_authorized(chat.id, user.id):
        return True
    if update.effective_message:
        await update.effective_message.reply_text(
            "❌ This chat is not authorized. Use /start to register the admin chat."
        )
    return False


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Register the first chat, or verify an already registered admin."""
    chat = update.effective_chat
    user = update.effective_user
    if not chat or not user or not update.effective_message:
        return

    stored_chat = _get_setting("admin_chat_id")
    if stored_chat is None:
        configured_chat = _env_admin_chat_id()
        if configured_chat is not None and chat.id != configured_chat:
            await update.effective_message.reply_text("❌ This chat is not the configured admin chat.")
            return
        _set_setting("admin_chat_id", str(chat.id))
        _set_setting("admin_user_id", str(user.id))
    elif not _is_authorized(chat.id, user.id):
        await update.effective_message.reply_text("❌ This chat is not authorized.")
        return
    elif _get_setting("admin_user_id") is None:
        _set_setting("admin_user_id", str(user.id))

    await update.effective_message.reply_text(
        "✅ SecFlow is connected and this chat is registered as admin.\n\n" + HELP_TEXT
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await _authorize(update) and update.effective_message:
        await update.effective_message.reply_text(HELP_TEXT)


def _schedule(coroutine: Any) -> None:
    task = asyncio.create_task(coroutine)
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)


def split_message(text: str, limit: int = MESSAGE_LIMIT) -> list[str]:
    """Split text into Telegram-safe chunks, preferring line boundaries."""
    if limit < 1:
        raise ValueError("Message limit must be positive")
    chunks = []
    remaining = text
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(remaining[:cut])
        remaining = remaining[cut:]
    chunks.append(remaining)
    return chunks


async def _send_error(bot: Any, chat_id: int, prefix: str, error: Exception) -> None:
    try:
        await bot.send_message(chat_id=chat_id, text=f"❌ {prefix}: {error}")
    except Exception:
        # A Telegram network error should not turn into an unhandled background
        # task exception.  The original error is still shown when possible.
        pass


async def _send_text_result(bot: Any, chat_id: int, header: str, output: str) -> None:
    chunks = split_message(header + output)
    for chunk in chunks:
        await bot.send_message(chat_id=chat_id, text=chunk)


def _approval_keyboard(run_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[
            InlineKeyboardButton("✅ Approve", callback_data=f"approve:{run_id}"),
            InlineKeyboardButton("❌ Reject", callback_data=f"reject:{run_id}"),
        ]]
    )


async def _send_stage_result(bot: Any, chat_id: int, result: dict) -> None:
    run_id = result["run_id"]
    header = (
        f"✅ Agent run #{run_id} complete\n"
        f"Stage: {result['stage']}\n"
        f"Model: {result['provider_model']}\n"
        "Status: PENDING — review the result and use the buttons below.\n\n"
    )
    chunks = split_message(header + result["output"])
    for index, chunk in enumerate(chunks):
        await bot.send_message(
            chat_id=chat_id,
            text=chunk,
            reply_markup=_approval_keyboard(run_id) if index == 0 else None,
        )


async def _run_general(chat_id: int, bot: Any, prompt: str) -> None:
    try:
        result = await asyncio.to_thread(run_agent, prompt)
    except Exception as exc:  # provider and configuration errors belong in chat
        await _send_error(bot, chat_id, "Agent task failed", exc)
        return
    await _send_text_result(
        bot,
        chat_id,
        f"🤖 Agent result ({result['provider']} / {result['model']})\n\n",
        result["output"],
    )


async def _run_stage(
    chat_id: int,
    bot: Any,
    stage: str,
    user_input: str,
    from_run: int | None = None,
    group: str | None = None,
    host: str | None = None,
) -> None:
    try:
        result = await asyncio.to_thread(
            execute_stage, stage, user_input, from_run, group, host
        )
    except Exception as exc:  # keep failures out of the terminal-only workflow
        await _send_error(bot, chat_id, f"{stage} stage failed", exc)
        return
    await _send_stage_result(bot, chat_id, result)


async def agent_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _authorize(update) or not update.effective_message:
        return
    prompt = " ".join(context.args or []).strip()
    if not prompt:
        await update.effective_message.reply_text("Usage: /agent <task>")
        return
    await update.effective_message.reply_text("⏳ Running your agent task…")
    _schedule(_run_general(update.effective_chat.id, context.bot, prompt))


async def _stage_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE, stage: str
) -> None:
    if not await _authorize(update) or not update.effective_message:
        return
    args = list(context.args or [])
    from_run = None
    host = None

    if stage in ("scope", "disclose"):
        if not args:
            await update.effective_message.reply_text(f"Usage: /{stage} <run_id> [task]")
            return
        try:
            from_run = int(args.pop(0))
        except ValueError:
            await update.effective_message.reply_text("The run ID must be a number.")
            return
    elif stage == "signal":
        if len(args) < 2:
            await update.effective_message.reply_text(
                "Usage: /signal <run_id> <domain> [task]"
            )
            return
        try:
            from_run = int(args.pop(0))
        except ValueError:
            await update.effective_message.reply_text("The run ID must be a number.")
            return
        host = args.pop(0)

    user_input = " ".join(args).strip() or DEFAULT_INPUT
    await update.effective_message.reply_text(f"⏳ Starting the {stage} stage…")
    _schedule(
        _run_stage(
            update.effective_chat.id,
            context.bot,
            stage,
            user_input,
            from_run=from_run,
            host=host,
        )
    )


async def discover_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _stage_command(update, context, "discover")


async def scope_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _stage_command(update, context, "scope")


async def signal_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _stage_command(update, context, "signal")


async def disclose_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _stage_command(update, context, "disclose")


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _authorize(update) or not update.effective_message:
        return
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT id, stage, provider_model, status, created_at "
            "FROM runs ORDER BY id DESC LIMIT 15"
        ).fetchall()
    finally:
        conn.close()
    if not rows:
        text = "No agent runs yet. Use /agent or /discover."
    else:
        text = "Recent agent runs:\n" + "\n".join(
            f"#{row['id']} | {row['stage']} | {row['status']} | {row['provider_model']}"
            for row in rows
        )
    await update.effective_message.reply_text(text)


async def audit_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _authorize(update) or not update.effective_message:
        return
    if not context.args:
        await update.effective_message.reply_text("Usage: /audit <group>")
        return
    group = " ".join(context.args)
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM runs WHERE run_group = ? ORDER BY id ASC", (group,)
        ).fetchall()
    finally:
        conn.close()
    if not rows:
        await update.effective_message.reply_text(f"No runs found for group '{group}'.")
        return
    report = [f"Audit trail: {group}\n"]
    for row in rows:
        report.append(
            f"Run #{row['id']} — {row['stage'].upper()} ({row['status']})\n"
            f"Model: {row['provider_model']}\n"
            f"Created: {row['created_at']}\nApproved: {row['approved_at']}\n\n"
            f"{row['output_md']}\n---"
        )
    await _send_text_result(context.bot, update.effective_chat.id, "", "\n\n".join(report))


async def handle_gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle Approve/Reject buttons without hiding the original result."""
    query = update.callback_query
    if query is None:
        return
    chat = update.effective_chat
    user = update.effective_user
    if not chat or not user or not _is_authorized(chat.id, user.id):
        await query.answer("Unauthorized user.", show_alert=True)
        return

    try:
        action, run_id_text = query.data.split(":", 1)
        run_id = int(run_id_text)
    except (AttributeError, ValueError):
        await query.answer("Invalid approval request.", show_alert=True)
        return
    if action not in ("approve", "reject"):
        await query.answer("Invalid approval request.", show_alert=True)
        return

    conn = get_db()
    try:
        run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    finally:
        conn.close()
    if not run:
        await query.answer("Run ID not found.", show_alert=True)
        return
    if run["status"] != "PENDING":
        await query.answer("This run has already been reviewed.", show_alert=True)
        return

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    status = "APPROVED" if action == "approve" else "REJECTED"
    conn = get_db()
    try:
        cursor = conn.execute(
            "UPDATE runs SET status = ?, approved_at = ? WHERE id = ? AND status = 'PENDING'",
            (status, now, run_id),
        )
        conn.commit()
        updated = cursor.rowcount
    finally:
        conn.close()
    if updated != 1:
        await query.answer("This run has already been reviewed.", show_alert=True)
        return

    await query.answer()
    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except Exception:
        pass

    if action == "reject":
        await context.bot.send_message(
            chat_id=chat.id,
            text=f"❌ Run #{run_id} ({run['stage']}) rejected. The chain is halted.",
        )
        return

    next_stage = get_stage_config(run["stage"]).get("next_stage")
    if not next_stage:
        await context.bot.send_message(
            chat_id=chat.id,
            text=f"✅ Final stage run #{run_id} ({run['stage']}) approved.",
        )
    elif next_stage == "signal":
        await context.bot.send_message(
            chat_id=chat.id,
            text=(
                f"✅ Run #{run_id} approved. The signal stage needs a host; use "
                f"/signal {run_id} <domain> [task]."
            ),
        )
    else:
        await context.bot.send_message(
            chat_id=chat.id,
            text=f"✅ Run #{run_id} approved. Starting {next_stage}…",
        )
        _schedule(
            _run_stage(
                chat.id,
                context.bot,
                next_stage,
                DEFAULT_INPUT,
                from_run=run_id,
                group=run["run_group"],
            )
        )


def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in .env before starting the Telegram bot.")

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("agent", agent_command))
    app.add_handler(CommandHandler("discover", discover_command))
    app.add_handler(CommandHandler("scope", scope_command))
    app.add_handler(CommandHandler("signal", signal_command))
    app.add_handler(CommandHandler("disclose", disclose_command))
    app.add_handler(CommandHandler("status", status_command))
    app.add_handler(CommandHandler("audit", audit_command))
    app.add_handler(CallbackQueryHandler(handle_gate))
    app.run_polling()


if __name__ == "__main__":
    main()
