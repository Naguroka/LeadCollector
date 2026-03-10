from __future__ import annotations

import argparse
import asyncio
import logging
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from .config import SettingsLoader, SettingsError
from .lead_service import collect_leads


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the Discord lead collection bot")
    parser.add_argument(
        "--settings",
        default="settings.ini",
        help="Path to the settings.ini file",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable debug logging",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("lead-collector-bot")

    try:
        settings = SettingsLoader(args.settings).load()
    except (FileNotFoundError, SettingsError) as error:
        logger.error("%s", error)
        return 1

    if not settings.discord or not settings.discord.token:
        logger.error("Discord settings missing: ensure [discord] token is set in settings.ini")
        return 1

    intents = discord.Intents.default()
    bot = commands.Bot(command_prefix=commands.when_mentioned, intents=intents)

    def _normalize_topic(raw: str | None) -> str:
        if raw is None:
            return "the planned topics"
        cleaned = raw.strip()
        return cleaned or "the planned topics"

    def _resolve_meeting_times(
        time_raw: str,
        ampm_raw: str,
    ) -> tuple[datetime, datetime, str, str]:
        if not time_raw:
            raise ValueError("time cannot be empty")

        cleaned_ampm = ampm_raw.strip().lower()
        if cleaned_ampm not in {"am", "pm"}:
            raise ValueError("ampm must be either 'am' or 'pm'")

        cleaned_time = time_raw.strip().lower().strip("\"")
        cleaned_time = cleaned_time.replace(" ", "")
        if not cleaned_time:
            raise ValueError("time cannot be empty")

        if ":" in cleaned_time:
            hour_part, minute_part = cleaned_time.split(":", 1)
        else:
            hour_part, minute_part = cleaned_time, "0"

        try:
            hour_12 = int(hour_part)
            minute = int(minute_part)
        except ValueError as exc:
            raise ValueError("time must be numeric, e.g. '7' or '5:30'") from exc

        if hour_12 < 1 or hour_12 > 12:
            raise ValueError("hour must be between 1 and 12")
        if minute < 0 or minute > 59:
            raise ValueError("minutes must be between 0 and 59")

        hour_24 = hour_12 % 12
        if cleaned_ampm == "pm":
            hour_24 += 12

        now_local = datetime.now().astimezone()
        meeting_local = now_local.replace(hour=hour_24, minute=minute, second=0, microsecond=0)
        if meeting_local <= now_local:
            meeting_local += timedelta(days=1)

        meeting_utc = meeting_local.astimezone(timezone.utc)
        display_hour = 12 if hour_12 % 12 == 0 else hour_12
        display_time = f"{display_hour}:{minute:02d} {cleaned_ampm.upper()}"

        reference_date = now_local.date()
        meeting_date = meeting_local.date()
        if meeting_date == reference_date:
            day_phrase = "today"
        elif meeting_date == reference_date + timedelta(days=1):
            day_phrase = "tomorrow"
        else:
            day_phrase = f"on {meeting_local.strftime('%A, %B %d')}"

        return meeting_local, meeting_utc, display_time, day_phrase

    class MeetingState:
        def __init__(
            self,
            *,
            meeting_local: datetime,
            meeting_utc: datetime,
            display_time: str,
            day_phrase: str,
            reminder_minutes: int,
            topic: str,
            channel_id: int | None,
        ) -> None:
            self.meeting_local = meeting_local
            self.meeting_utc = meeting_utc
            self.display_time = display_time
            self.day_phrase = day_phrase
            self.reminder_minutes = reminder_minutes
            self.topic = topic
            self.channel_id = channel_id
            self.attendees: dict[int, str] = {}
            self.lock = asyncio.Lock()
            self.message: discord.Message | None = None
            self.view: MeetingRSVPView | None = None
            self.rsvp_open = True

        def topic_sentence(self) -> str:
            topic_clean = self.topic.strip()
            if topic_clean.endswith((".", "!", "?")):
                return topic_clean
            return f"{topic_clean}."

        def build_message(self) -> str:
            timestamp = int(self.meeting_utc.timestamp())
            topic_sentence = self.topic_sentence()
            call_to_action = (
                "Make sure to RSVP with the button below."
                if self.rsvp_open
                else "RSVPs are now closed because the meeting is starting."
            )
            header = (
                f"Hello, there will be a meeting at <t:{timestamp}:t> {self.day_phrase}! "
                f"We will be going over {topic_sentence} {call_to_action} "
                "Here's a list of current attendees:"
            )
            if self.attendees:
                attendee_block = "\n".join(f"- **{name}**" for name in self.attendees.values())
            else:
                attendee_block = "_No attendees yet. Be the first to RSVP!_"
            return f"{header}\n{attendee_block}"

    class MeetingRSVPView(discord.ui.View):
        def __init__(self, state: MeetingState) -> None:
            super().__init__(timeout=None)
            self.state = state
            self.state.view = self

        @discord.ui.button(label="RSVP", style=discord.ButtonStyle.primary)
        async def rsvp_button(  # type: ignore[override]
            self,
            interaction: discord.Interaction,
            button: discord.ui.Button,
        ) -> None:
            del button
            status = "closed"
            new_content: str | None = None
            async with self.state.lock:
                if not self.state.rsvp_open:
                    status = "closed"
                elif interaction.user.id in self.state.attendees:
                    status = "already"
                else:
                    display_name = getattr(interaction.user, "display_name", interaction.user.name)
                    self.state.attendees[interaction.user.id] = display_name
                    new_content = self.state.build_message()
                    status = "added"

            if status == "closed":
                await interaction.response.send_message(
                    "RSVPs are closed because the meeting is starting.",
                    ephemeral=True,
                )
                return
            if status == "already":
                await interaction.response.send_message(
                    "You're already on the attendee list!",
                    ephemeral=True,
                )
                return

            assert new_content is not None
            try:
                await interaction.response.edit_message(content=new_content, view=self)
            except discord.HTTPException as error:
                logger.warning("Failed to update meeting message after RSVP: %s", error)
                await interaction.response.send_message(
                    "RSVP recorded, but I couldn't update the message.",
                    ephemeral=True,
                )
                return

            await interaction.followup.send(
                f"Added you to the attendee list, {interaction.user.mention}!",
                ephemeral=True,
            )

    async def _close_rsvp(state: MeetingState) -> None:
        async with state.lock:
            if not state.rsvp_open:
                return
            state.rsvp_open = False
            view = state.view
            if view is not None:
                view.disable_all_items()
            updated_content = state.build_message()
            message = state.message
        if message is None:
            return
        try:
            await message.edit(content=updated_content, view=view)
        except discord.HTTPException as error:
            logger.warning("Failed to disable RSVP button when meeting started: %s", error)

    async def _send_meeting_notification(state: MeetingState, *, is_reminder: bool) -> None:
        try:
            if is_reminder:
                target_time = state.meeting_utc - timedelta(minutes=state.reminder_minutes)
                descriptor = state.reminder_minutes
            else:
                target_time = state.meeting_utc
                descriptor = None

            now_utc = datetime.now(timezone.utc)
            if target_time > now_utc:
                await discord.utils.sleep_until(target_time)

            if not is_reminder:
                await _close_rsvp(state)

            async with state.lock:
                attendee_ids = list(state.attendees.keys())
                attendee_names = list(state.attendees.values())
                topic_sentence = state.topic_sentence()

            channel: discord.abc.Messageable | None = None
            if state.message and state.message.channel:
                channel = state.message.channel
            if channel is None and state.channel_id is not None:
                channel = bot.get_channel(state.channel_id)  # type: ignore[assignment]
                if channel is None:
                    try:
                        channel = await bot.fetch_channel(state.channel_id)  # type: ignore[assignment]
                    except (discord.Forbidden, discord.HTTPException, discord.NotFound):
                        channel = None

            if channel is None:
                logger.warning("Unable to resolve channel for meeting notifications.")
                return

            timestamp = int(state.meeting_utc.timestamp())
            meeting_line = f"Meeting time: <t:{timestamp}:F>"

            if attendee_ids:
                mentions = " ".join(f"<@{member_id}>" for member_id in attendee_ids)
                if is_reminder:
                    minutes = descriptor or 0
                    plural = "s" if minutes != 1 else ""
                    heading = f"{mentions}\nReminder: the meeting starts in {minutes} minute{plural}!"
                else:
                    heading = f"{mentions}\nThe meeting is starting now!"
            else:
                if is_reminder:
                    minutes = descriptor or 0
                    plural = "s" if minutes != 1 else ""
                    heading = (
                        f"Reminder: the meeting starts in {minutes} minute{plural}, but no one has RSVP'd yet."
                    )
                else:
                    heading = "The meeting is starting now, but no one has RSVP'd yet."

            attendee_summary = "\n".join(f"- **{name}**" for name in attendee_names) if attendee_names else "- _No confirmed attendees._"
            details = (
                f"{heading}\n{meeting_line}\nWe will be going over {topic_sentence}"
                f"\nCurrent attendees:\n{attendee_summary}"
            )
            await channel.send(details)
        except Exception:  # pylint: disable=broad-except
            logger.exception("Failed to send meeting notification.")

    def _schedule_meeting_notifications(state: MeetingState) -> None:
        if state.reminder_minutes > 0:
            asyncio.create_task(_send_meeting_notification(state, is_reminder=True))
        asyncio.create_task(_send_meeting_notification(state, is_reminder=False))

    @bot.event
    async def setup_hook() -> None:
        try:
            if settings.discord and settings.discord.guild_id:
                guild = discord.Object(id=settings.discord.guild_id)
                await bot.tree.sync(guild=guild)
                logger.info("Synced slash commands to guild %s", settings.discord.guild_id)
            else:
                await bot.tree.sync()
                logger.info("Synced slash commands globally (may take up to 1 hour)")
        except discord.Forbidden as error:
            logger.warning(
                "Unable to sync commands to guild %s (%s); falling back to global sync."
                " Ensure the bot has 'applications.commands' scope and access.",
                settings.discord.guild_id,
                error,
            )
            await bot.tree.sync()
        except discord.HTTPException as error:
            logger.error("Failed to sync application commands: %s", error)

    @bot.event
    async def on_ready() -> None:
        logger.info("Logged in as %s (ID: %s)", bot.user, bot.user.id if bot.user else "unknown")

    @bot.tree.command(name="complead", description="Collect leads for the given business term")
    @app_commands.describe(
        request="Business type or name to search for",
        zips="Worksheet name containing locations to target",
    )
    async def complead(
        interaction: discord.Interaction,
        request: str,
        zips: str | None = None,
    ) -> None:
        await interaction.response.defer(thinking=True)
        sheet_url = settings.google_sheets.spreadsheet_url

        def _run_collection() -> tuple[int, str | None, str]:
            collector_logger = logging.getLogger("lead-collector")
            collector_logger.setLevel(logging.DEBUG if args.verbose else logging.INFO)
            result = collect_leads(request, settings, collector_logger, zip_sheet=zips)
            return result.count, result.worksheet_title, result.location_sheet

        try:
            lead_count, worksheet_title, location_sheet = await asyncio.to_thread(_run_collection)
        except Exception as error:  # pylint: disable=broad-except
            logger.exception("Lead collection failed: %s", error)
            await interaction.followup.send(
                f"Lead collection failed: {error}",
                ephemeral=True,
            )
            return

        if lead_count == 0:
            await interaction.followup.send(
                f"No leads found for '{request}' using location sheet '{location_sheet}'."
                " The spreadsheet was not modified.",
                ephemeral=False,
            )
            return

        plural = "lead" if lead_count == 1 else "leads"
        worksheet_note = f" (tab '{worksheet_title}')" if worksheet_title else ""
        await interaction.followup.send(
            f"Collected {lead_count} {plural}{worksheet_note} using location sheet '{location_sheet}'"
            f" and updated the sheet. {sheet_url}",
            ephemeral=False,
        )

    @bot.tree.command(name="meet", description="Schedule a meeting with RSVP and reminders")
    @app_commands.describe(
        time="Meeting start time in 12-hour format (e.g. 7, 5:30)",
        ampm="Whether the meeting time is AM or PM",
        reminder="Minutes before the meeting to send a reminder",
        content="Brief description of the meeting",
    )
    @app_commands.choices(
        ampm=[
            app_commands.Choice(name="AM", value="am"),
            app_commands.Choice(name="PM", value="pm"),
        ]
    )
    async def meet(  # type: ignore[override]
        interaction: discord.Interaction,
        time: str,
        ampm: app_commands.Choice[str],
        reminder: app_commands.Range[int, 0, 1440] = 0,
        content: str | None = None,
    ) -> None:
        try:
            meeting_local, meeting_utc, display_time, day_phrase = _resolve_meeting_times(time, ampm.value)
        except ValueError as error:
            await interaction.response.send_message(f"Unable to schedule meeting: {error}", ephemeral=True)
            return

        topic = _normalize_topic(content)
        state = MeetingState(
            meeting_local=meeting_local,
            meeting_utc=meeting_utc,
            display_time=display_time,
            day_phrase=day_phrase,
            reminder_minutes=reminder,
            topic=topic,
            channel_id=interaction.channel_id,
        )
        view = MeetingRSVPView(state)
        message_body = state.build_message()
        await interaction.response.send_message(message_body, view=view)

        try:
            state.message = await interaction.original_response()
        except discord.HTTPException as error:
            logger.warning("Failed to capture meeting message reference: %s", error)
            state.message = None

        _schedule_meeting_notifications(state)

    bot.run(settings.discord.token)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
