import datetime
import json
import os
import re
import asyncio
import discord
from discord import ui
from typing import Optional
from discord.ext import commands

DATA_FILE = "yatisoul_mod_data.json"
TIME_REGEX = re.compile(r"^(\d+)(s|sec|m|min|h|hr|d|day|days)$", re.IGNORECASE)

# Cohesive Yatisoul UI Palette
COLOR_PRIMARY = 0x5865F2   # Discord Blurple
COLOR_SUCCESS = 0x2ECC71   # Emerald Green
COLOR_WARN = 0xF39C12      # Amber
COLOR_DANGER = 0xE74C3C    # Crimson Red
COLOR_GOLD = 0xF1C40F      # Gold
COLOR_NEUTRAL = 0x2B2D31   # Dark Slate


def load_data() -> dict:
    if not os.path.exists(DATA_FILE):
        return {
            "warnings": {},    # user_id -> list of {reason, mod_id, timestamp}
            "mod_logs": {},    # target_user_id -> list of {action, reason, mod_id, duration, timestamp}
            "staff_stats": {}, # mod_id -> {warns, mutes, bans, kicks}
        }
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_data(data: dict) -> None:
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def utc_now_str() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def make_embed(
    title: str,
    description: Optional[str] = None,
    color: int = COLOR_PRIMARY,
    guild: Optional[discord.Guild] = None,
) -> discord.Embed:
    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.datetime.now(datetime.timezone.utc),
    )
    footer_text = f"{guild.name} • Moderation System" if guild else "Yatisoul Community • Moderation System"
    footer_icon = guild.icon.url if (guild and guild.icon) else None
    embed.set_footer(text=footer_text, icon_url=footer_icon)
    return embed


def parse_duration(raw: str) -> Optional[datetime.timedelta]:
    match = TIME_REGEX.match(raw.strip())
    if not match:
        return None
    amount = int(match.group(1))
    unit = match.group(2).lower()
    if amount <= 0:
        return None
    if unit in ("s", "sec"):
        delta = datetime.timedelta(seconds=amount)
    elif unit in ("m", "min"):
        delta = datetime.timedelta(minutes=amount)
    elif unit in ("h", "hr"):
        delta = datetime.timedelta(hours=amount)
    elif unit in ("d", "day", "days"):
        delta = datetime.timedelta(days=amount)
    else:
        return None
    if delta > datetime.timedelta(days=28):
        return None
    return delta


def find_role(guild: discord.Guild, name: str) -> Optional[discord.Role]:
    target = name.strip().lower()
    return discord.utils.find(lambda r: r.name.lower() == target, guild.roles)


def has_role(member: discord.Member, name: str) -> bool:
    return find_role(member.guild, name) in member.roles


def is_mod_or_higher(member: discord.Member) -> bool:
    return (
        member.guild_permissions.administrator
        or has_role(member, "Moderator")
        or has_role(member, "Head Moderator")
        or has_role(member, "Administrator")
        or has_role(member, "President")
    )


def is_head_mod_or_higher(member: discord.Member) -> bool:
    return (
        member.guild_permissions.administrator
        or has_role(member, "Head Moderator")
        or has_role(member, "Administrator")
        or has_role(member, "President")
    )


def is_admin_or_higher(member: discord.Member) -> bool:
    return (
        member.guild_permissions.administrator
        or has_role(member, "Administrator")
        or has_role(member, "President")
    )


def record_action(
    target_id: int,
    mod_id: int,
    action: str,
    reason: str,
    duration: str = "N/A",
    stat_key: Optional[str] = None,
) -> None:
    data = load_data()
    t_key = str(target_id)
    m_key = str(mod_id)

    data["mod_logs"].setdefault(t_key, []).append(
        {
            "action": action,
            "reason": reason,
            "mod_id": mod_id,
            "duration": duration,
            "timestamp": utc_now_str(),
        }
    )

    if stat_key:
        stats = data["staff_stats"].setdefault(
            m_key, {"warns": 0, "mutes": 0, "bans": 0, "kicks": 0}
        )
        stats[stat_key] = stats.get(stat_key, 0) + 1

    save_data(data)


# -------------------- TICKET MODALS & VIEWS --------------------


class TicketControlView(discord.ui.View):
    def __init__(self, opener_id: int, staff_role_name: str, ticket_type: str):
        super().__init__(timeout=None)
        self.opener_id = opener_id
        self.staff_role_name = staff_role_name
        self.ticket_type = ticket_type
        self.claimed_by: Optional[int] = None

    def _is_authorized_staff(self, member: discord.Member) -> bool:
        if member.guild_permissions.administrator:
            return True
        if self.staff_role_name.lower() == "administrator":
            return is_admin_or_higher(member)
        return is_mod_or_higher(member)

    @discord.ui.button(
        label="Claim Ticket",
        emoji="🎟️",
        style=discord.ButtonStyle.success,
        custom_id="ticket_claim",
    )
    async def claim_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        if not isinstance(member, discord.Member) or not self._is_authorized_staff(member):
            await interaction.response.send_message(
                embed=make_embed(
                    "Access Denied",
                    f"Only **{self.staff_role_name}** staff can claim this ticket.",
                    COLOR_DANGER,
                    interaction.guild,
                ),
                ephemeral=True,
            )
            return

        if self.claimed_by is not None:
            await interaction.response.send_message(
                embed=make_embed(
                    "Already Claimed",
                    f"This ticket is already claimed by <@{self.claimed_by}>.",
                    COLOR_WARN,
                    interaction.guild,
                ),
                ephemeral=True,
            )
            return

        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            return

        self.claimed_by = member.id

        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, manage_channels=True
            ),
        }
        opener = interaction.guild.get_member(self.opener_id)
        if opener:
            overwrites[opener] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )
        overwrites[member] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True, manage_messages=True
        )

        for target, ow in channel.overwrites.items():
            if isinstance(target, discord.Role) and target.permissions.administrator:
                overwrites[target] = ow

        await channel.edit(overwrites=overwrites)
        await interaction.response.send_message(
            embed=make_embed(
                "🎟️ Ticket Claimed",
                f"Claimed by {member.mention}.\nThis channel is now private to {member.mention} and <@{self.opener_id}>.",
                COLOR_SUCCESS,
                interaction.guild,
            )
        )

    @discord.ui.button(
        label="Unclaim Ticket",
        emoji="🔓",
        style=discord.ButtonStyle.secondary,
        custom_id="ticket_unclaim",
    )
    async def unclaim_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        if not isinstance(member, discord.Member) or not self._is_authorized_staff(member):
            await interaction.response.send_message(
                embed=make_embed(
                    "Access Denied",
                    f"Only **{self.staff_role_name}** staff can unclaim this ticket.",
                    COLOR_DANGER,
                    interaction.guild,
                ),
                ephemeral=True,
            )
            return

        if self.claimed_by is None:
            await interaction.response.send_message(
                embed=make_embed("Not Claimed", "This ticket is not currently claimed.", COLOR_WARN, interaction.guild),
                ephemeral=True,
            )
            return

        if self.claimed_by != member.id and not member.guild_permissions.administrator:
            await interaction.response.send_message(
                embed=make_embed(
                    "Not Your Claim",
                    f"Only <@{self.claimed_by}> (or an Administrator) can unclaim this ticket.",
                    COLOR_DANGER,
                    interaction.guild,
                ),
                ephemeral=True,
            )
            return

        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            return

        self.claimed_by = None
        staff_role = find_role(interaction.guild, self.staff_role_name)

        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, manage_channels=True
            ),
        }
        opener = interaction.guild.get_member(self.opener_id)
        if opener:
            overwrites[opener] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )
        if staff_role:
            overwrites[staff_role] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )

        await channel.edit(overwrites=overwrites)
        await interaction.response.send_message(
            embed=make_embed(
                "🔓 Ticket Unclaimed",
                f"Released by {member.mention}. Open again to **{self.staff_role_name}**.",
                COLOR_PRIMARY,
                interaction.guild,
            )
        )

    @discord.ui.button(
        label="Close Ticket",
        emoji="🔒",
        style=discord.ButtonStyle.danger,
        custom_id="ticket_close",
    )
    async def close_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        if not isinstance(member, discord.Member) or (
            not self._is_authorized_staff(member) and member.id != self.opener_id
        ):
            await interaction.response.send_message(
                embed=make_embed(
                    "Access Denied",
                    "You do not have permission to close this ticket.",
                    COLOR_DANGER,
                    interaction.guild,
                ),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=make_embed("🔒 Closing Ticket", "This ticket will be deleted in **3 seconds**...", COLOR_DANGER, interaction.guild)
        )
        await discord.utils.sleep_until(discord.utils.utcnow() + datetime.timedelta(seconds=3))
        if isinstance(interaction.channel, discord.TextChannel):
            await interaction.channel.delete(reason=f"Ticket closed by {member}")


class SupportModal(discord.ui.Modal, title="Yatisoul Support Request"):
    reported_user = discord.ui.TextInput(
        label="Which user are you reporting?",
        placeholder="Username, @mention, or User ID (or N/A)",
        required=True,
        max_length=150,
    )
    issue_description = discord.ui.TextInput(
        label="Describe your issue",
        style=discord.TextStyle.paragraph,
        placeholder="Provide full details and any helpful context...",
        required=True,
        max_length=1500,
    )

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        user = interaction.user
        if not guild or not isinstance(user, discord.Member):
            return

        mod_role = find_role(guild, "Moderator")
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
        }
        if mod_role:
            overwrites[mod_role] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )

        clean_name = re.sub(r"[^a-zA-Z0-9_-]", "", user.name.lower())[:20] or "user"
        channel = await guild.create_text_channel(
            name=f"support-{clean_name}",
            overwrites=overwrites,
            reason=f"Support ticket opened by {user}",
        )

        embed = make_embed("📩 Support Ticket", "A new support ticket has been opened.", COLOR_PRIMARY, guild)
        embed.add_field(name="Opened By", value=f"{user.mention} (`{user.id}`)", inline=False)
        embed.add_field(name="Reported User", value=f"`{self.reported_user.value}`", inline=False)
        embed.add_field(name="Issue Description", value=self.issue_description.value, inline=False)

        ping_text = mod_role.mention if mod_role else "@Moderator"
        view = TicketControlView(opener_id=user.id, staff_role_name="Moderator", ticket_type="support")
        await channel.send(content=f"{ping_text} — A moderator can claim this ticket below.", embed=embed, view=view)
        await interaction.response.send_message(
            embed=make_embed("✅ Ticket Created", f"Your support ticket is ready: {channel.mention}", COLOR_SUCCESS, guild),
            ephemeral=True,
        )


class RoleRequestModal(discord.ui.Modal, title="Yatisoul Role Request"):
    requested_role = discord.ui.TextInput(
        label="Which role are you requesting?",
        placeholder="Enter the exact role name",
        required=True,
        max_length=120,
    )
    reason = discord.ui.TextInput(
        label="Why are you requesting it?",
        style=discord.TextStyle.paragraph,
        placeholder="Explain why you are requesting this role...",
        required=True,
        max_length=1500,
    )

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        user = interaction.user
        if not guild or not isinstance(user, discord.Member):
            return

        admin_role = find_role(guild, "Administrator")
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
        }
        if admin_role:
            overwrites[admin_role] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            )

        clean_name = re.sub(r"[^a-zA-Z0-9_-]", "", user.name.lower())[:20] or "user"
        channel = await guild.create_text_channel(
            name=f"role-{clean_name}",
            overwrites=overwrites,
            reason=f"Role request opened by {user}",
        )

        embed = make_embed("🎭 Role Request Ticket", "A new role request has been submitted.", COLOR_GOLD, guild)
        embed.add_field(name="Requested By", value=f"{user.mention} (`{user.id}`)", inline=False)
        embed.add_field(name="Role Requested", value=f"**{self.requested_role.value}**", inline=False)
        embed.add_field(name="Reason", value=self.reason.value, inline=False)

        ping_text = admin_role.mention if admin_role else "@Administrator"
        view = TicketControlView(opener_id=user.id, staff_role_name="Administrator", ticket_type="role")
        await channel.send(content=f"{ping_text} — An administrator can claim this role request below.", embed=embed, view=view)
        await interaction.response.send_message(
            embed=make_embed("✅ Role Request Created", f"Your role request ticket is ready: {channel.mention}", COLOR_SUCCESS, guild),
            ephemeral=True,
        )


class SupportPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Request Support",
        emoji="🛠️",
        style=discord.ButtonStyle.primary,
        custom_id="panel_request_support",
    )
    async def request_support(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(SupportModal())


class RolePanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Request Role",
        emoji="🎭",
        style=discord.ButtonStyle.primary,
        custom_id="panel_request_role",
    )
    async def request_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(RoleRequestModal())


# -------------------- BOT DEFINITION --------------------

class YatisoulBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        super().__init__(command_prefix="$", intents=intents, help_command=None)

    async def setup_hook(self) -> None:
        self.add_view(SupportPanelView())
        self.add_view(RolePanelView())
        # Register your new persistent MM views here too:
        self.add_view(MMPanelView())
        self.add_view(MMInfoView())
        self.add_view(DoneView())
        self.add_view(ClaimTicketView())


bot = YatisoulBot()


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")
    


@bot.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send(embed=make_embed("Permission Denied", "You don't have permission to use this command.", COLOR_DANGER, ctx.guild))
    elif isinstance(error, commands.MemberNotFound):
        await ctx.send(embed=make_embed("Member Not Found", "Could not find that member in this server.", COLOR_DANGER, ctx.guild))
    elif isinstance(error, commands.UserNotFound):
        await ctx.send(embed=make_embed("User Not Found", "Could not find that user.", COLOR_DANGER, ctx.guild))
    elif isinstance(error, commands.RoleNotFound):
        await ctx.send(embed=make_embed("Role Not Found", "Could not find that role.", COLOR_DANGER, ctx.guild))
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(embed=make_embed("Missing Argument", f"Missing required argument: `{error.param.name}`.", COLOR_WARN, ctx.guild))
    elif isinstance(error, commands.BadArgument):
        await ctx.send(embed=make_embed("Invalid Argument", "Please check the command format and try again.", COLOR_WARN, ctx.guild))
    elif isinstance(error, commands.CheckFailure):
        await ctx.send(embed=make_embed("Access Denied", "You do not have the required role hierarchy or permission.", COLOR_DANGER, ctx.guild))
    else:
        raise error


# -------------------- PANEL SETUP COMMANDS --------------------


@bot.command(name="supportpanel")
@commands.has_permissions(manage_channels=True)
async def support_panel(ctx: commands.Context):
    embed = make_embed(
        "🛠️ Yatisoul Community • Support Panel",
        "Need assistance or want to report a member?\nClick **Request Support** below to submit a form and open a private ticket with our moderation team.",
        COLOR_PRIMARY,
        ctx.guild,
    )
    embed.add_field(name="How It Works", value="1. Click **Request Support**\n2. Fill out who you're reporting & your issue\n3. A **Moderator** will claim your private ticket", inline=False)
    await ctx.send(embed=embed, view=SupportPanelView())


@bot.command(name="rolepanel")
@commands.has_permissions(manage_channels=True)
async def role_panel(ctx: commands.Context):
    embed = make_embed(
        "🎭 Yatisoul Community • Role Request Panel",
        "Looking to request a role?\nClick **Request Role** below, answer both questions, and an **Administrator** will review your request.",
        COLOR_GOLD,
        ctx.guild,
    )
    embed.add_field(name="How It Works", value="1. Click **Request Role**\n2. Enter the role & your reason\n3. An **Administrator** will claim and review your ticket", inline=False)
    await ctx.send(embed=embed, view=RolePanelView())


# -------------------- MODERATION COMMANDS --------------------


@bot.command(name="note")
async def note_cmd(ctx: commands.Context, member: discord.Member, *, reason: str = "No reason provided"):
    if not isinstance(ctx.author, discord.Member) or not is_mod_or_higher(ctx.author):
        await ctx.send(embed=make_embed("Access Denied", "Only **Moderator** or higher can use `$note`.", COLOR_DANGER, ctx.guild))
        return

    try:
        dm_embed = make_embed("📝 Moderation Note", f"You have been **noted** in **{ctx.guild.name}**.", COLOR_PRIMARY, ctx.guild)
        dm_embed.add_field(name="Reason", value=reason, inline=False)
        await member.send(embed=dm_embed)
        dm_status = "Sent via DM"
    except discord.Forbidden:
        dm_status = "DM closed"

    record_action(member.id, ctx.author.id, "NOTE", reason)
    embed = make_embed("📝 Member Noted", None, COLOR_PRIMARY, ctx.guild)
    embed.add_field(name="User", value=f"{member.mention} (`{member.id}`)", inline=True)
    embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
    embed.add_field(name="DM Status", value=dm_status, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    await ctx.send(embed=embed)


@bot.command(name="warn")
async def warn_cmd(ctx: commands.Context, member: discord.Member, *, reason: str = "No reason provided"):
    if not isinstance(ctx.author, discord.Member) or not is_mod_or_higher(ctx.author):
        await ctx.send(embed=make_embed("Access Denied", "Only **Moderator** or higher can use `$warn`.", COLOR_DANGER, ctx.guild))
        return

    data = load_data()
    w_list = data["warnings"].setdefault(str(member.id), [])
    w_list.append({"reason": reason, "mod_id": ctx.author.id, "timestamp": utc_now_str()})
    save_data(data)

    record_action(member.id, ctx.author.id, "WARN", reason, stat_key="warns")

    try:
        dm_embed = make_embed("⚠️ Warning Issued", f"You have been **warned** in **{ctx.guild.name}**.", COLOR_WARN, ctx.guild)
        dm_embed.add_field(name="Reason", value=reason, inline=False)
        dm_embed.add_field(name="Total Warnings", value=str(len(w_list)), inline=False)
        await member.send(embed=dm_embed)
        dm_status = "Sent via DM"
    except discord.Forbidden:
        dm_status = "DM closed"

    embed = make_embed("⚠️ Member Warned", None, COLOR_WARN, ctx.guild)
    embed.add_field(name="User", value=f"{member.mention} (`{member.id}`)", inline=True)
    embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
    embed.add_field(name="Warnings", value=str(len(w_list)), inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    embed.set_footer(text=f"{ctx.guild.name} • {dm_status}")
    await ctx.send(embed=embed)


@bot.command(name="unwarn")
async def unwarn_cmd(ctx: commands.Context, member: discord.Member, index: Optional[int] = None):
    if not isinstance(ctx.author, discord.Member) or not is_mod_or_higher(ctx.author):
        await ctx.send(embed=make_embed("Access Denied", "Only **Moderator** or higher can use `$unwarn`.", COLOR_DANGER, ctx.guild))
        return

    data = load_data()
    w_list = data["warnings"].get(str(member.id), [])
    if not w_list:
        await ctx.send(embed=make_embed("No Warnings", f"{member.mention} has no active warnings.", COLOR_NEUTRAL, ctx.guild))
        return

    if index is None:
        removed = w_list.pop()
    else:
        if index < 1 or index > len(w_list):
            await ctx.send(embed=make_embed("Invalid Index", f"Choose a warning number between `1` and `{len(w_list)}`.", COLOR_WARN, ctx.guild))
            return
        removed = w_list.pop(index - 1)

    save_data(data)
    record_action(member.id, ctx.author.id, "UNWARN", f"Removed warning: {removed['reason']}")

    embed = make_embed("✅ Warning Removed", None, COLOR_SUCCESS, ctx.guild)
    embed.add_field(name="User", value=member.mention, inline=True)
    embed.add_field(name="Remaining Warnings", value=str(len(w_list)), inline=True)
    embed.add_field(name="Removed Reason", value=removed["reason"], inline=False)
    await ctx.send(embed=embed)


@bot.command(name="warnings")
async def warnings_cmd(ctx: commands.Context, member: discord.Member):
    data = load_data()
    w_list = data["warnings"].get(str(member.id), [])
    if not w_list:
        await ctx.send(embed=make_embed("⚠️ Warnings", f"{member.mention} has **0** warnings.", COLOR_SUCCESS, ctx.guild))
        return

    embed = make_embed(f"⚠️ Warnings • {member}", f"Total active warnings: **{len(w_list)}**", COLOR_WARN, ctx.guild)
    embed.set_thumbnail(url=member.display_avatar.url)
    for idx, w in enumerate(w_list, start=1):
        mod = ctx.guild.get_member(w["mod_id"])
        mod_text = mod.mention if mod else f"`{w['mod_id']}`"
        embed.add_field(
            name=f"#{idx} • {w['timestamp']}",
            value=f"**Reason:** {w['reason']}\n**By:** {mod_text}",
            inline=False,
        )
    await ctx.send(embed=embed)


@bot.command(name="mute")
async def mute_cmd(ctx: commands.Context, member: discord.Member, duration: str, *, reason: str = "No reason provided"):
    if not isinstance(ctx.author, discord.Member) or not is_mod_or_higher(ctx.author):
        await ctx.send(embed=make_embed("Access Denied", "Only **Moderator** or higher can use `$mute`.", COLOR_DANGER, ctx.guild))
        return

    delta = parse_duration(duration)
    if not delta:
        await ctx.send(embed=make_embed("Invalid Duration", "Use formats like `1s`, `15min`, `1hr`, `14day` (max 28 days).", COLOR_WARN, ctx.guild))
        return

    until = discord.utils.utcnow() + delta
    await member.timeout(until, reason=f"{reason} (by {ctx.author})")
    record_action(member.id, ctx.author.id, "MUTE", reason, duration=duration, stat_key="mutes")

    embed = make_embed("🔇 Member Muted", None, COLOR_DANGER, ctx.guild)
    embed.add_field(name="User", value=f"{member.mention} (`{member.id}`)", inline=True)
    embed.add_field(name="Duration", value=f"`{duration}`", inline=True)
    embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    await ctx.send(embed=embed)


@bot.command(name="unmute")
async def unmute_cmd(ctx: commands.Context, member: discord.Member, *, reason: str = "Unmuted by staff"):
    if not isinstance(ctx.author, discord.Member) or not is_mod_or_higher(ctx.author):
        await ctx.send(embed=make_embed("Access Denied", "Only **Moderator** or higher can use `$unmute`.", COLOR_DANGER, ctx.guild))
        return

    await member.timeout(None, reason=f"{reason} (by {ctx.author})")
    record_action(member.id, ctx.author.id, "UNMUTE", reason)

    embed = make_embed("🔊 Member Unmuted", None, COLOR_SUCCESS, ctx.guild)
    embed.add_field(name="User", value=member.mention, inline=True)
    embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    await ctx.send(embed=embed)


@bot.command(name="jail")
async def jail_cmd(ctx: commands.Context, member: discord.Member, *, reason: str = "No reason provided"):
    if not isinstance(ctx.author, discord.Member) or not is_mod_or_higher(ctx.author):
        await ctx.send(embed=make_embed("Access Denied", "Only **Moderator** or higher can use `$jail`.", COLOR_DANGER, ctx.guild))
        return

    jail_role = find_role(ctx.guild, "jail") or find_role(ctx.guild, "jailed")
    if not jail_role:
        await ctx.send(embed=make_embed("Role Missing", "Could not find a role named `jail`.", COLOR_DANGER, ctx.guild))
        return

    await member.add_roles(jail_role, reason=f"{reason} (by {ctx.author})")
    record_action(member.id, ctx.author.id, "JAIL", reason)

    embed = make_embed("⛓️ Member Jailed", None, COLOR_DANGER, ctx.guild)
    embed.add_field(name="User", value=f"{member.mention} (`{member.id}`)", inline=True)
    embed.add_field(name="Role Applied", value=jail_role.mention, inline=True)
    embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    await ctx.send(embed=embed)


@bot.command(name="unjail")
async def unjail_cmd(ctx: commands.Context, member: discord.Member, *, reason: str = "Released from jail"):
    if not isinstance(ctx.author, discord.Member) or not is_mod_or_higher(ctx.author):
        await ctx.send(embed=make_embed("Access Denied", "Only **Moderator** or higher can use `$unjail`.", COLOR_DANGER, ctx.guild))
        return

    jailed_role = find_role(ctx.guild, "jailed") or find_role(ctx.guild, "jail")
    if not jailed_role:
        await ctx.send(embed=make_embed("Role Missing", "Could not find a role named `jailed` or `jail`.", COLOR_DANGER, ctx.guild))
        return

    await member.remove_roles(jailed_role, reason=f"{reason} (by {ctx.author})")
    record_action(member.id, ctx.author.id, "UNJAIL", reason)

    embed = make_embed("🔓 Member Unjailed", None, COLOR_SUCCESS, ctx.guild)
    embed.add_field(name="User", value=member.mention, inline=True)
    embed.add_field(name="Role Removed", value=f"`{jailed_role.name}`", inline=True)
    embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    await ctx.send(embed=embed)


@bot.command(name="kick")
async def kick_cmd(ctx: commands.Context, member: discord.Member, *, reason: str = "No reason provided"):
    if not isinstance(ctx.author, discord.Member) or not is_head_mod_or_higher(ctx.author):
        await ctx.send(embed=make_embed("Access Denied", "Only **Head Moderator** or higher can use `$kick`.", COLOR_DANGER, ctx.guild))
        return

    await member.kick(reason=f"{reason} (by {ctx.author})")
    record_action(member.id, ctx.author.id, "KICK", reason, stat_key="kicks")

    embed = make_embed("👢 Member Kicked", None, COLOR_DANGER, ctx.guild)
    embed.add_field(name="User", value=f"{member} (`{member.id}`)", inline=True)
    embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    await ctx.send(embed=embed)


@bot.command(name="ban")
async def ban_cmd(ctx: commands.Context, member: discord.Member, *, reason: str = "No reason provided"):
    if not isinstance(ctx.author, discord.Member) or not is_admin_or_higher(ctx.author):
        await ctx.send(embed=make_embed("Access Denied", "Only **Administrator** or higher can use `$ban`.", COLOR_DANGER, ctx.guild))
        return

    await member.ban(reason=f"{reason} (by {ctx.author})")
    record_action(member.id, ctx.author.id, "BAN", reason, stat_key="bans")

    embed = make_embed("🔨 Member Banned", None, COLOR_DANGER, ctx.guild)
    embed.add_field(name="User", value=f"{member} (`{member.id}`)", inline=True)
    embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    await ctx.send(embed=embed)


@bot.command(name="unban")
async def unban_cmd(ctx: commands.Context, user_id: int, *, reason: str = "Unbanned by staff"):
    if not isinstance(ctx.author, discord.Member) or not is_admin_or_higher(ctx.author):
        await ctx.send(embed=make_embed("Access Denied", "Only **Administrator** or higher can use `$unban`.", COLOR_DANGER, ctx.guild))
        return

    user = await bot.fetch_user(user_id)
    await ctx.guild.unban(user, reason=f"{reason} (by {ctx.author})")
    record_action(user.id, ctx.author.id, "UNBAN", reason)

    embed = make_embed("✅ User Unbanned", None, COLOR_SUCCESS, ctx.guild)
    embed.add_field(name="User", value=f"{user} (`{user.id}`)", inline=True)
    embed.add_field(name="Moderator", value=ctx.author.mention, inline=True)
    embed.add_field(name="Reason", value=reason, inline=False)
    await ctx.send(embed=embed)


# -------------------- PROMOTE / DEMOTE HIERARCHY --------------------


def _can_manage_target_role(actor: discord.Member, target_role: discord.Role) -> tuple[bool, str]:
    if actor.guild.owner_id == actor.id:
        if target_role >= actor.guild.me.top_role:
            return False, "That role is higher than or equal to my highest role."
        return True, ""

    role_lower = target_role.name.lower()

    if has_role(actor, "President"):
        if role_lower == "administrator":
            return True, ""
        return False, "As **President**, you can only promote/demote the **Administrator** role."

    if has_role(actor, "Administrator") or actor.guild_permissions.administrator:
        if role_lower == "moderator":
            return True, ""
        return False, "As **Administrator**, you can only promote/demote the **Moderator** role."

    return False, "You do not have permission to promote or demote roles."


@bot.command(name="promo")
async def promo_cmd(ctx: commands.Context, member: discord.Member, *, role: discord.Role):
    if not isinstance(ctx.author, discord.Member):
        return
    allowed, msg = _can_manage_target_role(ctx.author, role)
    if not allowed:
        await ctx.send(embed=make_embed("Hierarchy Restricted", msg, COLOR_DANGER, ctx.guild))
        return

    await member.add_roles(role, reason=f"Promoted by {ctx.author}")
    record_action(member.id, ctx.author.id, "PROMOTE", f"Granted role {role.name}")

    embed = make_embed("⬆️ Member Promoted", None, COLOR_SUCCESS, ctx.guild)
    embed.add_field(name="User", value=member.mention, inline=True)
    embed.add_field(name="Role Added", value=role.mention, inline=True)
    embed.add_field(name="By", value=ctx.author.mention, inline=True)
    await ctx.send(embed=embed)


@bot.command(name="demo")
async def demo_cmd(ctx: commands.Context, member: discord.Member, *, role: discord.Role):
    if not isinstance(ctx.author, discord.Member):
        return
    allowed, msg = _can_manage_target_role(ctx.author, role)
    if not allowed:
        await ctx.send(embed=make_embed("Hierarchy Restricted", msg, COLOR_DANGER, ctx.guild))
        return

    await member.remove_roles(role, reason=f"Demoted by {ctx.author}")
    record_action(member.id, ctx.author.id, "DEMOTE", f"Removed role {role.name}")

    embed = make_embed("⬇️ Member Demoted", None, COLOR_WARN, ctx.guild)
    embed.add_field(name="User", value=member.mention, inline=True)
    embed.add_field(name="Role Removed", value=role.mention, inline=True)
    embed.add_field(name="By", value=ctx.author.mention, inline=True)
    await ctx.send(embed=embed)


# -------------------- LOGS, INFO, RULES & HOWMOD --------------------


@bot.command(name="logs")
async def logs_cmd(ctx: commands.Context, user: discord.User):
    data = load_data()
    entries = data["mod_logs"].get(str(user.id), [])
    if not entries:
        await ctx.send(embed=make_embed("📋 Moderation Logs", f"No moderation logs found for **{user}**.", COLOR_NEUTRAL, ctx.guild))
        return

    embed = make_embed(f"📋 Moderation Logs • {user}", f"Showing recent actions for `{user.id}`", COLOR_NEUTRAL, ctx.guild)
    embed.set_thumbnail(url=user.display_avatar.url)
    for idx, entry in enumerate(entries[-15:], start=1):
        mod = ctx.guild.get_member(entry["mod_id"]) if ctx.guild else None
        mod_display = mod.mention if mod else f"`{entry['mod_id']}`"
        dur_line = f"\n**Duration:** `{entry['duration']}`" if entry.get("duration") and entry["duration"] != "N/A" else ""
        embed.add_field(
            name=f"{idx}. {entry['action']} • {entry['timestamp']}",
            value=f"**Moderator:** {mod_display}\n**Reason:** {entry['reason']}{dur_line}",
            inline=False,
        )
    await ctx.send(embed=embed)


@bot.command(name="mylog")
async def mylog_cmd(ctx: commands.Context, member: Optional[discord.Member] = None):
    target = member or ctx.author
    data = load_data()
    stats = data["staff_stats"].get(str(target.id), {"warns": 0, "mutes": 0, "bans": 0, "kicks": 0})

    embed = make_embed(f"📊 Moderator Stats • {target}", "Recorded moderation actions", COLOR_PRIMARY, ctx.guild)
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.add_field(name="⚠️ Warns", value=f"**{stats.get('warns', 0)}**", inline=True)
    embed.add_field(name="🔇 Mutes", value=f"**{stats.get('mutes', 0)}**", inline=True)
    embed.add_field(name="👢 Kicks", value=f"**{stats.get('kicks', 0)}**", inline=True)
    embed.add_field(name="🔨 Bans", value=f"**{stats.get('bans', 0)}**", inline=True)
    await ctx.send(embed=embed)


@bot.command(name="w")
async def whois_cmd(ctx: commands.Context, member: Optional[discord.Member] = None):
    target = member or ctx.author
    roles = [r.mention for r in reversed(target.roles) if r != ctx.guild.default_role]
    roles_text = ", ".join(roles) if roles else "No server roles"

    joined_str = target.joined_at.strftime("%Y-%m-%d %H:%M UTC") if target.joined_at else "Unknown"
    created_str = target.created_at.strftime("%Y-%m-%d %H:%M UTC")

    embed = make_embed(f"👤 Profile • {target}", None, COLOR_PRIMARY, ctx.guild)
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.add_field(name="📅 Account Created", value=f"`{created_str}`", inline=False)
    embed.add_field(name="📥 Joined Server", value=f"`{joined_str}`", inline=False)
    embed.add_field(name=f"🎭 Server Roles ({len(roles)})", value=roles_text, inline=False)
    await ctx.send(embed=embed)


@bot.command(name="rules")
async def rules_cmd(ctx: commands.Context):
    embed = make_embed(
        "📜 Yatisoul Community • Server Rules",
        "Welcome to **Yatisoul Community**! Please read and follow these rules so everyone has a safe and enjoyable experience.",
        COLOR_SUCCESS,
        ctx.guild,
    )
    embed.add_field(
        name="1. Respect & Conduct",
        value="• No hate speech, slurs, harassment, bullying, or excessive profanity.\n• Treat all members and staff with respect.",
        inline=False,
    )
    embed.add_field(
        name="2. Chat & Channel Etiquette",
        value="• No spam, flood, mass pinging, or unsolicited self-promotion/DMs.\n• Keep messages in their proper channels (trade only in trading channels).",
        inline=False,
    )
    embed.add_field(
        name="3. Blox Fruits & Trading Rules",
        value=(
            "• **No scamming, sharking, or fake proofs** — scammers face permanent bans.\n"
            "• **No cross-trading** or **unapproved middlemen (MM)**.\n"
            "• Double-check all trades carefully before confirming."
        ),
        inline=False,
    )
    embed.add_field(
        name="4. Discord TOS & Safety",
        value="• Abide by Discord's Terms of Service and Community Guidelines.\n• No NSFW, doxxing, or malicious/suspicious links.",
        inline=False,
    )
    await ctx.send(embed=embed)


@bot.command(name="howmod")
async def howmod_cmd(ctx: commands.Context):
    embed = make_embed(
        "🛡️ Yatisoul Community • Moderation Guide",
        "Standard procedure for handling rule violations across the server.",
        COLOR_DANGER,
        ctx.guild,
    )
    embed.add_field(
        name="Standard Mistakes (Misuse Channel, Spam, Bad Words)",
        value=(
            "1. **First offense:** `$note`\n"
            "2. **Repeats:** `$warn`\n"
            "3. **Still repeats:** **15min** mute (`$mute @user 15min ...`)\n"
            "4. **Repeats again:** **Double** the mute timer (`30min` → `1hr` → `2hr`...)"
        ),
        inline=False,
    )
    embed.add_field(
        name="Serious Mistakes (Unapproved MM, Cross-Trade, Scam)",
        value="• **14d mute** (`$mute @user 14day ...`) + **jail** (`$jail @user ...`).",
        inline=False,
    )
    embed.add_field(
        name="Bot Spamming",
        value="• Direct **jail** (`$jail @user ...`).",
        inline=False,
    )
    embed.add_field(
        name="Disrespecting Staff",
        value="• **First / mild disrespect:** **10 min** timeout (`$mute @user 10min ...`).\n• **Continued / heavy disrespect:** Inform **higher ups**.",
        inline=False,
    )
    await ctx.send(embed=embed)


CONFIG = {
    "MM_TEAM_ROLE_NAME": "MM TEAM",
    "YES_ROLE_NAME": "yatisoul fan",
    "JAIL_ROLE_NAME": "jailed",
    "TICKET_CATEGORY_NAME": "MM Tickets",
}

pending_trades: dict[int, int] = {}


class TradeDetailsModal(ui.Modal, title="Middleman Trade Request"):
    giving = ui.TextInput(
        label="What are YOU giving? (Trader 1)",
        placeholder="e.g., Perm Dragon / 2,500 Robux / Limited Item",
        style=discord.TextStyle.paragraph,
        required=True,
    )
    receiving = ui.TextInput(
        label="What are YOU receiving? (From Trader 2)",
        placeholder="e.g., $20 LTC / UPI / Gamepass / Fruits",
        style=discord.TextStyle.paragraph,
        required=True,
    )

    def __init__(self, trader2_id: int):
        super().__init__()
        self.trader2_id = trader2_id

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild
        trader1 = interaction.user
        mm_role = discord.utils.get(guild.roles, name=CONFIG["MM_TEAM_ROLE_NAME"])
        if not mm_role:
            await interaction.followup.send(
                f"Configuration Error: Role **{CONFIG['MM_TEAM_ROLE_NAME']}** was not found.",
                ephemeral=True,
            )
            return

        category = discord.utils.get(guild.categories, name=CONFIG["TICKET_CATEGORY_NAME"])
        if not category:
            category = await guild.create_category(CONFIG["TICKET_CATEGORY_NAME"])

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            trader1: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
            discord.Object(id=self.trader2_id): discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
            mm_role: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
            ),
        }

        safe_name = re.sub(r"[^a-z0-9-]", "", trader1.name.lower()) or str(trader1.id)
        ticket_channel = await guild.create_text_channel(
            name=f"mm-{safe_name}",
            category=category,
            topic=f"T1:{trader1.id} | T2:{self.trader2_id}",
            overwrites=overwrites,
        )

        embed = discord.Embed(
            title="🛡️ Official Middleman Escrow Ticket",
            description=(
                "Welcome to your private trade room. Please wait for an available member of the "
                f"**{CONFIG['MM_TEAM_ROLE_NAME']}** to claim this ticket.\n\n"
                "⚠️ *Never drop items or send payments until a Middleman has claimed and confirmed.*"
            ),
            color=0x2ECC71,
        )
        embed.add_field(name="👤 Trader 1 (Requester)", value=trader1.mention, inline=True)
        embed.add_field(name="👤 Trader 2 (Partner)", value=f"<@{self.trader2_id}>", inline=True)
        embed.add_field(name="\u200b", value="\u200b", inline=True)
        embed.add_field(
            name="📤 Trader 1 is Giving",
            value=f"```{self.giving.value}```",
            inline=False,
        )
        embed.add_field(
            name="📥 Trader 1 is Receiving",
            value=f"```{self.receiving.value}```",
            inline=False,
        )
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        embed.set_footer(text=f"{guild.name} • Verified Escrow System")

        await ticket_channel.send(
            content=f"{mm_role.mention} | {trader1.mention} <@{self.trader2_id}>",
            embed=embed,
            view=ClaimTicketView(),
        )

        await interaction.followup.send(
            f"✅ Your private Middleman ticket is ready: {ticket_channel.mention}",
            ephemeral=True,
        )


class TraderSelectView(ui.View):
    def __init__(self):
        super().__init__(timeout=120)

    @ui.select(
        cls=ui.UserSelect,
        placeholder="🔍 Search and select your trading partner in this server...",
        min_values=1,
        max_values=1,
    )
    async def select_partner(self, interaction: discord.Interaction, select: ui.UserSelect):
        partner = select.values[0]
        if partner.id == interaction.user.id:
            await interaction.response.send_message(
                "❌ You cannot select yourself as your trading partner.", ephemeral=True
            )
            return

        pending_trades[interaction.user.id] = partner.id
        await interaction.response.send_modal(TradeDetailsModal(trader2_id=partner.id))


class ClaimTicketView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="Claim Ticket",
        emoji="🙋‍♂️",
        style=discord.ButtonStyle.success,
        custom_id="btn_claim_ticket",
    )
    async def claim_ticket(self, interaction: discord.Interaction, button: ui.Button):
        guild = interaction.guild
        mm_role = discord.utils.get(guild.roles, name=CONFIG["MM_TEAM_ROLE_NAME"])

        if not mm_role or mm_role not in interaction.user.roles:
            await interaction.response.send_message(
                f"❌ Only verified members with **{CONFIG['MM_TEAM_ROLE_NAME']}** can claim this ticket.",
                ephemeral=True,
            )
            return

        topic = interaction.channel.topic or ""
        t1_match = re.search(r"T1:(\d+)", topic)
        t2_match = re.search(r"T2:(\d+)", topic)
        if not t1_match or not t2_match:
            await interaction.response.send_message(
                "❌ Could not verify Trader 1 and Trader 2 in this ticket.", ephemeral=True
            )
            return

        t1_id = int(t1_match.group(1))
        t2_id = int(t2_match.group(1))
        claimer = interaction.user

        strict_overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            discord.Object(id=t1_id): discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
            discord.Object(id=t2_id): discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
            claimer: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
            guild.me: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
            ),
        }
        await interaction.channel.edit(overwrites=strict_overwrites)

        button.disabled = True
        button.label = f"Claimed by {claimer.display_name}"
        button.style = discord.ButtonStyle.secondary
        await interaction.response.edit_message(view=self)
        await interaction.followup.send(
            f"🔒 **Ticket Locked & Claimed!**\n"
            f"Your Middleman is {claimer.mention}. Only <@{t1_id}>, <@{t2_id}>, and {claimer.mention} can view and type here."
        )


class MMPanelView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="Request MM",
        emoji="🛡️",
        style=discord.ButtonStyle.primary,
        custom_id="btn_request_mm",
    )
    async def request_mm(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            "Select **Trader 2** (the user you are trading with) from the dropdown below:",
            view=TraderSelectView(),
            ephemeral=True,
        )


class MMInfoView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(
        label="Understood",
        emoji="✅",
        style=discord.ButtonStyle.success,
        custom_id="btn_mm_understood",
    )
    async def understood(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            f"✅ {interaction.user.mention} has clicked **Understood** and agrees to the Middleman process."
        )

    @ui.button(
        label="Not Understood",
        emoji="❌",
        style=discord.ButtonStyle.danger,
        custom_id="btn_mm_not_understood",
    )
    async def not_understood(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            f"❌ {interaction.user.mention} has clicked **Not Understood** — Middleman, please explain the steps clearly."
        )


class DoneView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="Yes", style=discord.ButtonStyle.success, custom_id="btn_done_yes")
    async def choose_yes(self, interaction: discord.Interaction, button: ui.Button):
        yes_role = discord.utils.get(interaction.guild.roles, name=CONFIG["YES_ROLE_NAME"])
        if not yes_role:
            await interaction.response.send_message(
                f"Role **{CONFIG['YES_ROLE_NAME']}** does not exist.", ephemeral=True
            )
            return

        await interaction.user.add_roles(yes_role, reason="Chose Yes on $done")
        await interaction.response.send_message(
            f"{interaction.user.mention} chose **Yes** and received the **{CONFIG['YES_ROLE_NAME']}** role."
        )

    @ui.button(label="Jail", style=discord.ButtonStyle.danger, custom_id="btn_done_jail")
    async def choose_jail(self, interaction: discord.Interaction, button: ui.Button):
        guild = interaction.guild
        jail_role = discord.utils.get(guild.roles, name=CONFIG["JAIL_ROLE_NAME"])
        if not jail_role:
            await interaction.response.send_message(
                f"Role **{CONFIG['JAIL_ROLE_NAME']}** does not exist.", ephemeral=True
            )
            return

        member = interaction.user
        bot_top = guild.me.top_role.position
        keep_roles = [
            role
            for role in member.roles
            if role.is_default() or role.managed or role.position >= bot_top
        ]
        if jail_role.position < bot_top:
            keep_roles.append(jail_role)

        await member.edit(roles=keep_roles, reason="Chose Jail on $done")
        await interaction.response.send_message(
            f"{interaction.user.mention} chose **Jail**. All removable roles were stripped and **{CONFIG['JAIL_ROLE_NAME']}** was applied."
    )
        

class MiddlemanCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="mmpanel")
    async def mmpanel(self, ctx: commands.Context):
        icon_url = ctx.guild.icon.url if ctx.guild and ctx.guild.icon else None

        embed = discord.Embed(
            title="🛡️ OFFICIAL MIDDLEMAN SERVICE",
            description=(
                "Trading high-value items, accounts, or currency? Protect yourself from scammers "
                "by using our **Verified Middleman Escrow System**.\n\n"
                "Click the **Request MM** button below to be assigned a top-notch Middleman "
                "who is strictly vetted and **verified by the Head of Security**."
            ),
            color=0x5865F2,
        )
        embed.add_field(
            name="⚡ How to Request",
            value=(
                "**1.** Click **Request MM** below\n"
                "**2.** Search & select your trading partner\n"
                "**3.** Fill out what you're giving & receiving\n"
                "**4.** Get placed in a locked, private ticket"
            ),
            inline=True,
        )
        embed.add_field(
            name="🔒 Why Use Our MM?",
            value=(
                "• **100% Vetted Staff** by Head of Security\n"
                "• **Private Locked Channels** (Traders + MM only)\n"
                "• **Zero Scam Guarantee** during handover"
            ),
            inline=True,
        )
        embed.add_field(
            name="⚠️ Important Reminder",
            value="Always verify the Middleman's role inside your ticket before handing over any items.",
            inline=False,
        )

        if icon_url:
            embed.set_thumbnail(url=icon_url)
            embed.set_footer(
                text=f"{ctx.guild.name} • Verified by Head of Security",
                icon_url=icon_url,
            )

        await ctx.send(embed=embed, view=MMPanelView())

    @commands.command(name="mminfo")
    async def mminfo(self, ctx: commands.Context):
        icon_url = ctx.guild.icon.url if ctx.guild and ctx.guild.icon else None

        embed = discord.Embed(
            title="📖 HOW MIDDLEMAN (MM) ESCROW WORKS",
            description=(
                "A **Middleman (MM)** acts as a trusted, neutral third party who holds the items "
                "until both traders fulfill their side of the deal. Read every step carefully before trading:"
            ),
            color=0x3498DB,
        )
        embed.add_field(
            name="1️⃣ Step 1 — Trader 1 Hands Over Items to the MM",
            value=(
                "**Trader 1** trades the agreed items/assets to the **Middleman** first. "
                "The Middleman inspects, verifies, and safely holds them in escrow so Trader 1 cannot pull back."
            ),
            inline=False,
        )
        embed.add_field(
            name="2️⃣ Step 2 — Trader 2 Sends Payment to Trader 1",
            value=(
                "Once the Middleman confirms in chat that the items are secured, **Trader 2** sends "
                "the agreed payment (cash, crypto, Robux, or trade) directly to **Trader 1**."
            ),
            inline=False,
        )
        embed.add_field(
            name="3️⃣ Step 3 — Middleman Delivers Items to Trader 2",
            value=(
                "After **Trader 1** confirms they have received the full payment, the **Middleman** "
                "releases the held items to **Trader 2**, completing the trade safely."
            ),
            inline=False,
        )
        embed.add_field(
            name="💰 Middleman Service Fee (2% — Negotiable)",
            value=(
                "• Our Middlemen require a standard **2% service fee** for securing the trade.\n"
                "• **Negotiable:** You can negotiate the fee percentage or who pays it directly with your Middleman before starting."
            ),
            inline=False,
        )
        embed.add_field(
            name="👇 Confirmation Required",
            value="Both traders must click **Understood** or **Not Understood** below so everyone in the ticket can see.",
            inline=False,
        )

        if icon_url:
            embed.set_thumbnail(url=icon_url)
            embed.set_footer(text=f"{ctx.guild.name} • Escrow Guide", icon_url=icon_url)

        await ctx.send(embed=embed, view=MMInfoView())

    @commands.command(name="done")
    async def done(self, ctx: commands.Context):
        embed = discord.Embed(
            title="⚠️ Trade Completion Check",
            description=(
                "U may have been scammed, if u choose yes u can get staff role and earn with us, "
                "if u choose no u stay jailed."
            ),
            color=0xED4245,
        )
        await ctx.send(embed=embed, view=DoneView())

    @commands.command(name="close")
    async def close(self, ctx: commands.Context):
        if not ctx.channel.name.startswith("mm-"):
            await ctx.send("❌ This command can only be used inside an active MM ticket.")
            return

        await ctx.send("🔒 Closing and deleting this ticket in 3 seconds...")
        await asyncio.sleep(3)
        await ctx.channel.delete(reason=f"Closed by {ctx.author}")




if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("DISCORD_TOKEN environment variable is not set.")
    bot.run(token)
