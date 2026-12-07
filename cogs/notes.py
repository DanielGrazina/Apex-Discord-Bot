from datetime import datetime, timezone
import discord
from discord import app_commands
from discord.ext import commands
import database as db
from config import AUTO_DELETE_SECONDS, NOTES_CHANNEL_ID, OWNER_ROLE_NAME
from utils import has_owner_role, schedule_auto_delete

CATEGORY_EMOJIS = {
    "General": "📌",
    "Work": "💼",
    "School": "📚",
    "Personal": "👤",
    "F1": "🏎️",
}

CATEGORY_COLORS = {
    "General": discord.Color.from_rgb(255, 183, 77),
    "Work": discord.Color.from_rgb(52, 152, 219),
    "School": discord.Color.from_rgb(46, 204, 113),
    "Personal": discord.Color.from_rgb(155, 89, 182),
    "F1": discord.Color.red(),
}


def create_note_embed(note: dict, detailed: bool = False) -> discord.Embed:
    category = note.get("category") or "General"
    color = CATEGORY_COLORS.get(category, discord.Color.from_rgb(255, 183, 77))
    embed = discord.Embed(
        title=f"📝 #{note['id']} — {note['title']}",
        color=color,
        timestamp=datetime.now(timezone.utc),
    )

    content = note["content"]
    if not detailed and len(content) > 200:
        content = content[:200] + "..."
    embed.description = content

    if note.get("attachment_url"):
        embed.set_image(url=note["attachment_url"])

    embed.add_field(name="👤 Author", value=note["author_name"], inline=True)
    embed.add_field(name="📅 Created", value=note["created_at"], inline=True)
    if note.get("edited_at"):
        embed.add_field(name="✏️ Edited", value=note["edited_at"], inline=True)

    embed.set_footer(text=f"ID: {note['id']} · {CATEGORY_EMOJIS.get(category, '📌')} {category}")
    return embed


def create_notes_list_embed(
    notes_list: list[dict], page: int, total: int, per_page: int = 10
) -> discord.Embed:
    total_pages = max(1, (total + per_page - 1) // per_page)
    embed = discord.Embed(
        title="📒 Notes",
        description=(
            f"───────────────────────\n"
            f"**{total}** saved note(s) · Page **{page + 1}**/{total_pages}\n"
            f"───────────────────────"
        ),
        color=discord.Color.from_rgb(255, 183, 77),
        timestamp=datetime.now(timezone.utc),
    )

    if not notes_list:
        embed.add_field(name="📭 Empty", value="No saved notes yet.", inline=False)
    else:
        for n in notes_list:
            preview = n["content"]
            if len(preview) > 80:
                preview = preview[:80] + "..."
            pin_prefix = "📌 " if n.get("pinned") else ""
            embed.add_field(
                name=f"{pin_prefix}📝 #{n['id']} — {n['title']}",
                value=f"{preview}\n*by {n['author_name']} · {n['created_at']}*",
                inline=False,
            )

    embed.set_footer(text="Use /note [id] to view a full note")
    return embed


async def _publish_note_to_channel(bot: commands.Bot, note_data: dict) -> None:
    if not NOTES_CHANNEL_ID:
        return
    try:
        channel = bot.get_channel(int(NOTES_CHANNEL_ID))
        if channel:
            msg = await channel.send(embed=create_note_embed(note_data, detailed=True))
            await db.update_note_message_id(note_data["id"], msg.id)
    except Exception as exc:
        print(f"[Notes] Failed to publish note to channel: {exc}")


class NotesListView(discord.ui.View):
    def __init__(self, page: int = 0, per_page: int = 10, total: int = 0):
        super().__init__(timeout=AUTO_DELETE_SECONDS)
        self.page = page
        self.per_page = per_page
        self.total = total
        self.message: discord.Message | None = None

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.delete()
            except discord.NotFound:
                pass

    async def _update(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        notes_data, self.total = await db.get_notes(
            limit=self.per_page, offset=self.page * self.per_page
        )
        embed = create_notes_list_embed(notes_data, self.page, self.total, self.per_page)
        await interaction.edit_original_response(embed=embed, view=self)

    @discord.ui.button(label="⬅️", style=discord.ButtonStyle.primary)
    async def prev_page(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.page > 0:
            self.page -= 1
            await self._update(interaction)
        else:
            await interaction.response.defer()

    @discord.ui.button(label="➡️", style=discord.ButtonStyle.primary)
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        total_pages = max(1, (self.total + self.per_page - 1) // self.per_page)
        if self.page < total_pages - 1:
            self.page += 1
            await self._update(interaction)
        else:
            await interaction.response.defer()


class NoteModal(discord.ui.Modal, title="📝 New Note"):
    title_input = discord.ui.TextInput(
        label="Title",
        placeholder="e.g., Python lecture summary",
        required=True,
        max_length=100,
    )
    content_input = discord.ui.TextInput(
        label="Content",
        style=discord.TextStyle.paragraph,
        placeholder="Write the note content here...",
        required=True,
        max_length=4000,
    )
    category_input = discord.ui.TextInput(
        label="Category (General/Work/School/Personal/F1)",
        placeholder="General",
        required=False,
        default="General",
        max_length=20,
    )

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        raw_cat = self.category_input.value.strip() if self.category_input.value else "General"
        category = raw_cat.upper() if raw_cat.upper() == "F1" else raw_cat.capitalize()
        if category not in CATEGORY_EMOJIS:
            category = "General"

        note_id = await db.add_note(
            self.title_input.value,
            self.content_input.value,
            interaction.user.id,
            interaction.user.display_name,
            category=category,
        )
        note_data = await db.get_note(note_id)
        if note_data:
            await _publish_note_to_channel(self.bot, note_data)

        emoji = CATEGORY_EMOJIS.get(category, "📌")
        await interaction.followup.send(
            f"✅ Note **#{note_id} — {self.title_input.value}** added! {emoji} {category}"
        )


class NotesCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="note_new", description=f"Create a new note via form (requires {OWNER_ROLE_NAME} role)")
    async def note_new(self, interaction: discord.Interaction) -> None:
        if not has_owner_role(interaction):
            await interaction.response.send_message(
                f"❌ You need the **{OWNER_ROLE_NAME}** role to use this command.", ephemeral=True
            )
            return
        await interaction.response.send_modal(NoteModal(self.bot))

    @app_commands.command(name="note_add", description=f"Add a new note inline (requires {OWNER_ROLE_NAME} role)")
    @app_commands.describe(title="Note title", content="Note content")
    async def note_add(self, interaction: discord.Interaction, title: str, content: str) -> None:
        if not has_owner_role(interaction):
            await interaction.response.send_message(
                f"❌ You need the **{OWNER_ROLE_NAME}** role to use this command.", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)

        note_id = await db.add_note(
            title, content, interaction.user.id, interaction.user.display_name, category="General"
        )
        note_data = await db.get_note(note_id)
        if note_data:
            await _publish_note_to_channel(self.bot, note_data)

        await interaction.followup.send(f"✅ Note **#{note_id} — {title}** added!")

    @app_commands.command(
        name="note_add_file",
        description=f"Add a note with a file attachment (requires {OWNER_ROLE_NAME} role)",
    )
    @app_commands.describe(title="Note title", content="Note content", file="File to attach")
    async def note_add_file(
        self, interaction: discord.Interaction, title: str, content: str, file: discord.Attachment
    ) -> None:
        if not has_owner_role(interaction):
            await interaction.response.send_message(
                f"❌ You need the **{OWNER_ROLE_NAME}** role to use this command.", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)

        note_id = await db.add_note(
            title,
            content,
            interaction.user.id,
            interaction.user.display_name,
            attachment_url=file.url,
            category="General",
        )
        note_data = await db.get_note(note_id)
        if note_data:
            await _publish_note_to_channel(self.bot, note_data)

        await interaction.followup.send(f"✅ Note **#{note_id} — {title}** added with attachment!")

    @app_commands.command(name="notes", description="List all saved notes")
    async def notes(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        notes_data, total = await db.get_notes(limit=10, offset=0)
        embed = create_notes_list_embed(notes_data, 0, total)
        view = NotesListView(page=0, total=total)
        msg = await interaction.followup.send(embed=embed, view=view)
        view.message = msg

    @app_commands.command(name="notes_category", description="Filter notes by category")
    @app_commands.describe(category="Category to filter by")
    @app_commands.choices(
        category=[
            app_commands.Choice(name="📌 General", value="General"),
            app_commands.Choice(name="💼 Work", value="Work"),
            app_commands.Choice(name="📚 School", value="School"),
            app_commands.Choice(name="👤 Personal", value="Personal"),
            app_commands.Choice(name="🏎️ F1", value="F1"),
        ]
    )
    async def notes_category(
        self, interaction: discord.Interaction, category: app_commands.Choice[str]
    ) -> None:
        await interaction.response.defer()
        rows = await db.get_notes_by_category(category.value, limit=20)

        emoji = CATEGORY_EMOJIS.get(category.value, "📌")
        color = CATEGORY_COLORS.get(category.value, discord.Color.from_rgb(255, 183, 77))
        embed = discord.Embed(
            title=f"{emoji} Notes — {category.value}",
            description=f"**{len(rows)}** note(s) found",
            color=color,
        )
        if not rows:
            embed.add_field(
                name="📭 Empty", value=f"No notes in **{category.value}**.", inline=False
            )
        else:
            for n in rows[:10]:
                preview = n["content"]
                if len(preview) > 80:
                    preview = preview[:80] + "..."
                embed.add_field(
                    name=f"📝 #{n['id']} — {n['title']}",
                    value=f"{preview}\n*by {n['author_name']} · {n['created_at']}*",
                    inline=False,
                )

        embed.set_footer(text="⏳ Auto-deletes in 5 min")
        msg = await interaction.followup.send(embed=embed)
        schedule_auto_delete(msg)

    @app_commands.command(name="note", description="View a specific note by ID")
    @app_commands.describe(note_id="Note ID")
    async def note_view(self, interaction: discord.Interaction, note_id: int) -> None:
        await interaction.response.defer()
        note_data = await db.get_note(note_id)
        if not note_data:
            await interaction.followup.send(f"❌ Note **#{note_id}** not found.", ephemeral=True)
            return
        msg = await interaction.followup.send(embed=create_note_embed(note_data, detailed=True))
        schedule_auto_delete(msg)

    @app_commands.command(name="note_delete", description=f"Delete a note (requires {OWNER_ROLE_NAME} role)")
    @app_commands.describe(note_id="ID of the note to delete")
    async def note_delete(self, interaction: discord.Interaction, note_id: int) -> None:
        if not has_owner_role(interaction):
            await interaction.response.send_message(
                f"❌ You need the **{OWNER_ROLE_NAME}** role to use this command.", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)

        note_data = await db.get_note(note_id)
        if note_data and note_data.get("message_id") and NOTES_CHANNEL_ID:
            try:
                channel = self.bot.get_channel(int(NOTES_CHANNEL_ID))
                if channel:
                    old_msg = await channel.fetch_message(note_data["message_id"])
                    await old_msg.delete()
            except Exception:
                pass

        if await db.delete_note(note_id):
            await interaction.followup.send(f"🗑️ Note **#{note_id}** deleted!")
        else:
            await interaction.followup.send(f"❌ Note **#{note_id}** not found.")

    @app_commands.command(name="note_edit", description=f"Edit an existing note (requires {OWNER_ROLE_NAME} role)")
    @app_commands.describe(
        note_id="Note ID", new_title="New title (optional)", new_content="New content (optional)"
    )
    async def note_edit(
        self,
        interaction: discord.Interaction,
        note_id: int,
        new_title: str | None = None,
        new_content: str | None = None,
    ) -> None:
        if not has_owner_role(interaction):
            await interaction.response.send_message(
                f"❌ You need the **{OWNER_ROLE_NAME}** role to use this command.", ephemeral=True
            )
            return

        if not new_title and not new_content:
            await interaction.response.send_message(
                "❌ Provide at least a new title or new content.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        if await db.edit_note(note_id, new_content=new_content, new_title=new_title):
            note_data = await db.get_note(note_id)
            if note_data and note_data.get("message_id") and NOTES_CHANNEL_ID:
                try:
                    channel = self.bot.get_channel(int(NOTES_CHANNEL_ID))
                    if channel:
                        old_msg = await channel.fetch_message(note_data["message_id"])
                        await old_msg.edit(embed=create_note_embed(note_data, detailed=True))
                except Exception:
                    pass
            await interaction.followup.send(f"✏️ Note **#{note_id}** updated!")
        else:
            await interaction.followup.send(f"❌ Note **#{note_id}** not found.")

    @app_commands.command(name="note_pin", description=f"Pin or unpin a note (requires {OWNER_ROLE_NAME} role)")
    @app_commands.describe(note_id="Note ID")
    async def note_pin(self, interaction: discord.Interaction, note_id: int) -> None:
        if not has_owner_role(interaction):
            await interaction.response.send_message(
                f"❌ You need the **{OWNER_ROLE_NAME}** role to use this command.", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)

        pinned_state = await db.toggle_note_pin(note_id)
        if pinned_state is None:
            await interaction.followup.send(f"❌ Note **#{note_id}** not found.")
        elif pinned_state:
            await interaction.followup.send(f"📌 Note **#{note_id}** pinned!")
        else:
            await interaction.followup.send(f"📌 Note **#{note_id}** unpinned!")

    @app_commands.command(name="note_search", description="Search notes by title or content")
    @app_commands.describe(query="Search term")
    async def note_search(self, interaction: discord.Interaction, query: str) -> None:
        await interaction.response.defer()
        results = await db.search_notes(query)

        if not results:
            await interaction.followup.send(f"🔍 No results found for **\"{query}\"**.", ephemeral=True)
            return

        embed = discord.Embed(
            title=f"🔍 Search: \"{query}\"",
            description=f"**{len(results)}** result(s) found",
            color=discord.Color.from_rgb(255, 183, 77),
        )
        for n in results[:10]:
            preview = n["content"]
            if len(preview) > 80:
                preview = preview[:80] + "..."
            embed.add_field(
                name=f"📝 #{n['id']} — {n['title']}",
                value=f"{preview}\n*by {n['author_name']} · {n['created_at']}*",
                inline=False,
            )

        embed.set_footer(text="Use /note [id] to view full note │ ⏳ Auto-deletes in 5 min")
        msg = await interaction.followup.send(embed=embed)
        schedule_auto_delete(msg)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(NotesCog(bot))
