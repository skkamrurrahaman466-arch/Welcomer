# =====================================================================
# ADVANCED WELCOMER BOT — V100 EDITION (24/7 ALL-IN-ONE ENGINE)
# Features:
#   • Dynamic Custom PNG Welcome Cards (auto-enabled if Pillow is
#     installed; clean aesthetic embed fallback with zero crashes!)
#   • Real-Time Invite Tracker (detects exact inviter, tracks total,
#     left & fake-alt invites + /invites & /invite_leaderboard)
#   • Alt-Account & Join-Raid Shield (flags young accounts, detects
#     raid spikes, auto-applies optional Quarantine Role + Mod Alerts)
#   • Human & Bot Auto-Roles + Smart Rejoin Role Memory (restores
#     safe non-admin roles if a member leaves & comes back!)
#   • Interactive Welcome Buttons ("👋 Wave Hello" live counter,
#     clickable Rules & Group/Verify links)
#   • Custom Welcome DM Packet, Goodbye Stay-Duration Tracker,
#     Nitro Booster Celebrator & Server Milestone Announcements
#   • Live Variable Engine: {mention}, {user}, {server}, {count},
#     {ordinal}, {inviter}, {inviter_count}, {created_rel}
# Requirements: discord.py, aiohttp  (Optional: pillow for PNG cards)
# Env Var: BOT_TOKEN
# =====================================================================
import asyncio
import datetime
import io
import json
import os
import time
import aiohttp
from aiohttp import web
import discord
from discord.ext import commands

# Optional Pillow engine for custom rendered PNG Welcome Cards
try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    PIL_AVAILABLE = True
except Exception:
    PIL_AVAILABLE = False

TOKEN = os.getenv("BOT_TOKEN", "").strip().strip('"').strip("'")
DB_FILE = "welcomer_v100_db.json"
START_TIME, BOT_STATUS = time.time(), "Starting..."

# Runtime caches (invite snapshots, raid spike windows, wave trackers)
INVITE_CACHE: dict[int, dict[str, int]] = {}          # {guild_id: {code: uses}}
JOIN_TIMESTAMPS: dict[int, list[float]] = {}          # {guild_id: [ts, ...]}
WAVE_TRACKER: dict[int, set[int]] = {}                # {msg_id: {user_ids}}
MILESTONES = {25, 50, 100, 150, 200, 250, 300, 400, 500, 750, 1000, 1500, 2000, 2500, 5000, 10000}


# =====================================================================
# 1. PERSISTENT DATABASE & VARIABLE FORMATTING HELPERS
# =====================================================================
def load_db() -> dict:
    """Loads persisted server welcome configs, invite stats & saved roles."""
    try:
        return json.load(open(DB_FILE, encoding="utf-8")) if os.path.exists(DB_FILE) else {}
    except Exception:
        return {}


def save_db() -> None:
    """Safely writes bot database to disk."""
    try:
        json.dump(DB, open(DB_FILE, "w", encoding="utf-8"), indent=2)
    except Exception:
        pass


DB = load_db()


def gcfg(gid: int) -> dict:
    """Returns or initializes the V100 Welcomer config for a Discord server."""
    return DB.setdefault(
        str(gid),
        {
            "welcome_ch": 0,
            "goodbye_ch": 0,
            "log_ch": 0,
            "boost_ch": 0,
            "human_roles": [],
            "bot_role": 0,
            "quarantine_role": 0,
            "restore_roles": True,
            "use_card_image": True,
            "accent_hex": "F5B800",
            "title": "✦ WELCOME TO {server} ✦",
            "message": (
                "Welcome {mention}! You are our **{ordinal}** member.\n"
                "╭・🎟️ **Invited By:** {inviter} (`{inviter_count}` invites)\n"
                "┃・📅 **Account Created:** {created_rel}\n"
                "╰・📌 Tap **👋 Wave Hello** below to greet them!"
            ),
            "goodbye_msg": "🚪 **{user}** left **{server}**. Stayed for `{duration}` • Members remaining: `{count}`.",
            "banner_url": "",
            "dm_enabled": True,
            "dm_message": "👋 Welcome to **{server}**, {user}! Read the rules, verify your account, and enjoy your stay!",
            "rules_url": "",
            "group_url": "",
            "min_age_days": 7,
            "raid_threshold": 6,
            "raid_window_sec": 12,
            "raid_mode": False,
            "total_welcomed": 0,
            "invite_stats": {},       # {inviter_id: {"regular": 0, "left": 0, "fake": 0}}
            "invited_by": {},         # {member_id: {"inviter": uid, "fake": bool}}
            "saved_roles": {},        # {member_id: [role_id, ...]}
        },
    )


def ordinal(n: int) -> str:
    """Formats integers cleanly as 1st, 2nd, 3rd, 4th, 100th."""
    if 11 <= (n % 100) <= 13:
        return f"{n:,}th"
    return f"{n:,}" + {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def parse_hex_color(hex_str: str) -> discord.Color:
    """Parses a 6-char hex string into a discord.Color safely."""
    clean = (hex_str or "F5B800").strip().lstrip("#")
    try:
        return discord.Color(int(clean[:6], 16))
    except Exception:
        return discord.Color.gold()


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    clean = (hex_str or "F5B800").strip().lstrip("#")
    try:
        v = int(clean[:6], 16)
        return ((v >> 16) & 255, (v >> 8) & 255, v & 255)
    except Exception:
        return (245, 184, 0)


def format_duration(delta: datetime.timedelta) -> str:
    """Formats a timedelta into a readable stay length like '12d 4h 18m'."""
    secs = max(0, int(delta.total_seconds()))
    days, rem = divmod(secs, 86400)
    hrs, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hrs}h {mins}m"
    if hrs > 0:
        return f"{hrs}h {mins}m"
    return f"{mins}m {secs}s"


def render_vars(template: str, member: discord.Member, inviter_str: str = "Direct / Vanity", inviter_cnt: int = 0, duration: str = "") -> str:
    """Replaces all dynamic placeholders in welcome/goodbye/DM templates."""
    g = member.guild
    cnt = g.member_count or len(g.members)
    ts = int(member.created_at.timestamp())
    repl = {
        "{mention}": member.mention,
        "{user}": member.display_name,
        "{username}": member.name,
        "{id}": str(member.id),
        "{server}": g.name,
        "{count}": f"{cnt:,}",
        "{ordinal}": ordinal(cnt),
        "{inviter}": inviter_str,
        "{inviter_count}": str(inviter_cnt),
        "{created_rel}": f"<t:{ts}:R>",
        "{duration}": duration,
    }
    out = template
    for k, v in repl.items():
        out = out.replace(k, v)
    return out


# =====================================================================
# 2. 24/7 RENDER KEEP-ALIVE WEB SERVER & SELF-PINGER
# =====================================================================
async def run_web():
    """Binds to PORT and serves /health so Render/uptime monitors keep the bot online 24/7."""
    app = web.Application()
    fn = lambda r: web.Response(text=f"Welcomer V100 Bot | Up:{int((time.time()-START_TIME)//60)}m | PIL:{PIL_AVAILABLE} | {BOT_STATUS}")
    app.router.add_get("/", fn)
    app.router.add_get("/health", fn)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 10000))).start()


async def self_ping():
    await asyncio.sleep(25)
    url = os.environ.get("RENDER_EXTERNAL_URL") or f"http://127.0.0.1:{os.environ.get('PORT', 10000)}/"
    async with aiohttp.ClientSession() as s:
        while True:
            try:
                async with s.get(url, timeout=10):
                    pass
            except Exception:
                pass
            await asyncio.sleep(240)


# =====================================================================
# 3. DYNAMIC PNG WELCOME CARD RENDERER (PILLOW + AUTOMATIC FALLBACK)
# =====================================================================
def _load_font(size: int):
    """Tries common Linux/Windows fonts and falls back gracefully to Pillow default."""
    candidates = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "arialbd.ttf",
        "DejaVuSans-Bold.ttf",
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


async def generate_welcome_card(member: discord.Member, accent_hex: str, inviter_label: str) -> discord.File | None:
    """Renders a sleek 960x320 dark-tactical welcome PNG with glowing circular avatar."""
    if not PIL_AVAILABLE:
        return None
    try:
        avatar_bytes = await member.display_avatar.with_size(256).with_format("png").read()
    except Exception:
        return None

    def _draw() -> bytes:
        w, h = 960, 320
        accent = hex_to_rgb(accent_hex)
        img = Image.new("RGBA", (w, h), (18, 20, 26, 255))
        draw = ImageDraw.Draw(img)

        # Sleek gradient stripes & tactical border frame
        for y in range(h):
            shade = int(16 + (y / h) * 14)
            draw.line([(0, y), (w, y)], fill=(shade, shade + 2, shade + 7, 255))

        # Diagonal accent hazard bars in top-right corner
        for offset in (0, 42):
            pts = [(w - 190 + offset, 0), (w - 162 + offset, 0), (w - 220 + offset, 110), (w - 248 + offset, 110)]
            draw.polygon(pts, fill=(accent[0], accent[1], accent[2], 210))

        # Inner dark glass card + accent bar
        draw.rounded_rectangle([(20, 20), (w - 20, h - 20)], radius=22, fill=(26, 29, 36, 235), outline=(60, 66, 80, 255), width=2)
        draw.rounded_rectangle([(20, 20), (32, h - 20)], radius=6, fill=(accent[0], accent[1], accent[2], 255))

        # Circular Avatar with glowing accent ring
        av = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA").resize((190, 190), Image.Resampling.LANCZOS)
        mask = Image.new("L", (190, 190), 0)
        ImageDraw.Draw(mask).ellipse([(0, 0), (190, 190)], fill=255)
        av_circle = ImageOps.fit(av, (190, 190))
        av_circle.putalpha(mask)

        ring_box = [(64, 58), (268, 262)]
        draw.ellipse(ring_box, fill=(accent[0], accent[1], accent[2], 255))
        img.paste(av_circle, (71, 65), av_circle)

        # Typography
        f_top = _load_font(22)
        f_name = _load_font(42)
        f_sub = _load_font(24)
        f_meta = _load_font(19)

        g_name = member.guild.name.upper()[:32]
        u_name = member.display_name[:22]
        m_cnt = member.guild.member_count or len(member.guild.members)

        draw.text((295, 62), f"WELCOME TO {g_name}", font=f_top, fill=(accent[0], accent[1], accent[2], 255))
        draw.text((295, 102), u_name, font=f_name, fill=(246, 248, 252, 255))
        draw.text((295, 166), f"Member #{m_cnt:,}  •  @{member.name}", font=f_sub, fill=(176, 184, 198, 255))
        draw.line([(295, 212), (w - 58, 212)], fill=(58, 64, 76, 255), width=2)
        draw.text((295, 228), f"Invited By: {inviter_label[:34]}", font=f_meta, fill=(140, 214, 162, 255))

        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="PNG")
        return buf.getvalue()

    try:
        png_bytes = await asyncio.to_thread(_draw)
        return discord.File(io.BytesIO(png_bytes), filename="welcome_card.png")
    except Exception:
        return None


# =====================================================================
# 4. LIVE INVITE TRACKING ENGINE
# =====================================================================
async def refresh_guild_invites(guild: discord.Guild) -> None:
    """Snapshots all current server invite codes & uses for accurate join attribution."""
    try:
        invs = await guild.invites()
        INVITE_CACHE[guild.id] = {inv.code: (inv.uses or 0) for inv in invs}
    except Exception:
        pass


async def detect_inviter(member: discord.Member) -> tuple[discord.User | None, str, int]:
    """Compares live invite uses against cache to find exactly who invited the new member."""
    g = member.guild
    old_map = INVITE_CACHE.get(g.id, {})
    inviter = None
    try:
        new_invs = await g.invites()
        for inv in new_invs:
            prev_uses = old_map.get(inv.code, 0)
            if (inv.uses or 0) > prev_uses:
                inviter = inv.inviter
                break
        INVITE_CACHE[g.id] = {inv.code: (inv.uses or 0) for inv in new_invs}
    except Exception:
        pass

    c = gcfg(g.id)
    if not inviter:
        return None, "Direct / Vanity Link", 0

    acc_days = (discord.utils.utcnow() - member.created_at).days
    is_fake = acc_days < int(c.get("min_age_days", 7))
    st = c["invite_stats"].setdefault(str(inviter.id), {"regular": 0, "left": 0, "fake": 0})
    if is_fake:
        st["fake"] += 1
    else:
        st["regular"] += 1
    c["invited_by"][str(member.id)] = {"inviter": inviter.id, "fake": is_fake}
    save_db()

    net_total = max(0, st["regular"] - st["left"])
    return inviter, inviter.mention, net_total


# =====================================================================
# 5. INTERACTIVE WELCOME VIEW ("WAVE HELLO" LIVE COUNTER + QUICK LINKS)
# =====================================================================
class WelcomeInteractView(discord.ui.View):
    """Persistent interactive buttons attached to every V100 welcome message."""

    def __init__(self, rules_url: str = "", group_url: str = ""):
        super().__init__(timeout=None)
        if rules_url and rules_url.startswith(("http://", "https://")):
            self.add_item(discord.ui.Button(label="Read Rules", style=discord.ButtonStyle.link, emoji="📜", url=rules_url, row=0))
        if group_url and group_url.startswith(("http://", "https://")):
            self.add_item(discord.ui.Button(label="Official Group", style=discord.ButtonStyle.link, emoji="🌐", url=group_url, row=0))

    @discord.ui.button(label="Wave Hello (0)", style=discord.ButtonStyle.success, emoji="👋", custom_id="wv100:wave", row=0)
    async def b_wave(self, i: discord.Interaction, b: discord.ui.Button):
        wavers = WAVE_TRACKER.setdefault(i.message.id, set())
        if i.user.id in wavers:
            return await i.response.send_message("👋 You already waved hello to them!", ephemeral=True)
        wavers.add(i.user.id)
        b.label = f"Wave Hello ({len(wavers)})"
        await i.response.edit_message(view=self)
        await i.followup.send(f"👋 **{i.user.display_name}** waved hello to our newest member!", ephemeral=False)


# =====================================================================
# 6. CORE WELCOME, GOODBYE, BOOST & SECURITY DISPATCHER
# =====================================================================
async def send_welcome_packet(member: discord.Member, is_test: bool = False, override_ch: discord.TextChannel = None) -> None:
    """Runs full V100 welcome flow: Alt/Raid Check, Auto-Roles, PNG Card, Embed, DM & Milestones."""
    g = member.guild
    c = gcfg(g.id)
    w_ch = override_ch or g.get_channel(c.get("welcome_ch", 0))
    log_ch = g.get_channel(c.get("log_ch", 0))

    # 1. Account Age & Join-Raid Spike Detection
    acc_days = (discord.utils.utcnow() - member.created_at).days
    is_young_alt = (not member.bot) and acc_days < int(c.get("min_age_days", 7))
    now = time.time()

    if not is_test and not member.bot:
        win = max(5, int(c.get("raid_window_sec", 12)))
        ts_list = [t for t in JOIN_TIMESTAMPS.get(g.id, []) if now - t <= win]
        ts_list.append(now)
        JOIN_TIMESTAMPS[g.id] = ts_list
        if len(ts_list) >= int(c.get("raid_threshold", 6)) and not c.get("raid_mode"):
            c["raid_mode"] = True
            save_db()
            if log_ch:
                try:
                    await log_ch.send(
                        embed=discord.Embed(
                            title="🚨 V100 RAID SHIELD TRIGGERED!",
                            description=(
                                f"Detected **`{len(ts_list)}` joins in `{win}s`**!\n"
                                f"🛡️ **Raid Mode is now ACTIVE** — new joins will receive the Quarantine Role (if set).\n"
                                f"Run `/welcome_security raid_mode:False` once the raid is over."
                            ),
                            color=discord.Color.red(),
                            timestamp=discord.utils.utcnow(),
                        )
                    )
                except Exception:
                    pass

    # 2. Live Invite Attribution
    if is_test:
        inviter_obj, inviter_str, inv_cnt = member, member.mention, 12
        inv_plain = member.display_name
    else:
        inviter_obj, inviter_str, inv_cnt = await detect_inviter(member)
        inv_plain = inviter_obj.display_name if inviter_obj else "Direct / Vanity"

    # 3. Auto-Roles + Smart Rejoin Role Restoration (Skipped if Quarantined/Raid Mode)
    roles_note = ""
    if not is_test:
        to_add: list[discord.Role] = []
        q_role = g.get_role(c.get("quarantine_role", 0))

        if (c.get("raid_mode") or is_young_alt) and q_role and q_role < g.me.top_role:
            to_add.append(q_role)
            roles_note = f"🛡️ Quarantined ({q_role.mention})"
        elif member.bot:
            br = g.get_role(c.get("bot_role", 0))
            if br and br < g.me.top_role:
                to_add.append(br)
        else:
            for rid in c.get("human_roles", []):
                r = g.get_role(rid)
                if r and r < g.me.top_role:
                    to_add.append(r)
            # Rejoin Role Memory: restore safe non-admin roles automatically!
            if c.get("restore_roles", True):
                saved_ids = c["saved_roles"].pop(str(member.id), [])
                restored_cnt = 0
                for rid in saved_ids:
                    r = g.get_role(rid)
                    if r and r < g.me.top_role and not r.permissions.administrator and not r.permissions.manage_guild and not r.managed:
                        if r not in to_add:
                            to_add.append(r)
                            restored_cnt += 1
                if restored_cnt:
                    roles_note = f"♻️ Restored `{restored_cnt}` previous role(s)!"
                save_db()

        if to_add:
            try:
                await member.add_roles(*to_add, reason="Welcomer V100 Auto-Role / Rejoin Restore")
            except Exception:
                pass

    # 4. Log Security Alert if Young Alt Joined
    if is_young_alt and log_ch and not is_test:
        try:
            await log_ch.send(
                embed=discord.Embed(
                    title="⚠️ New Alt-Account Flagged on Join",
                    description=(
                        f"👤 **User:** {member.mention} (`{member.id}`)\n"
                        f"📅 **Account Age:** **`{acc_days} day(s)`** *(Threshold: `{c['min_age_days']}d`)*\n"
                        f"🎟️ **Invited By:** {inviter_str}\n"
                        f"🛡️ **Action:** {roles_note or 'Logged for Staff Review'}"
                    ),
                    color=discord.Color.orange(),
                    timestamp=discord.utils.utcnow(),
                )
            )
        except Exception:
            pass

    # 5. Build & Post Welcome Card + Embed + Interactive Buttons
    if w_ch:
        col = parse_hex_color(c.get("accent_hex", "F5B800"))
        title_txt = render_vars(c["title"], member, inviter_str, inv_cnt)
        body_txt = render_vars(c["message"], member, inviter_str, inv_cnt)
        if roles_note:
            body_txt += f"\n\n{roles_note}"

        emb = discord.Embed(title=title_txt[:250], description=body_txt[:3800], color=col, timestamp=discord.utils.utcnow())
        emb.set_author(name=f"{member.display_name} (@{member.name})", icon_url=member.display_avatar.url)
        emb.set_thumbnail(url=member.display_avatar.url)
        emb.set_footer(text=f"User ID: {member.id} • {g.name} Welcomer V100" + (" [TEST PREVIEW]" if is_test else ""))

        card_file = None
        if c.get("use_card_image", True):
            card_file = await generate_welcome_card(member, c.get("accent_hex", "F5B800"), inv_plain)
            if card_file:
                emb.set_image(url="attachment://welcome_card.png")
            elif c.get("banner_url"):
                emb.set_image(url=c["banner_url"])
        elif c.get("banner_url"):
            emb.set_image(url=c["banner_url"])

        view = WelcomeInteractView(c.get("rules_url", ""), c.get("group_url", ""))
        try:
            if card_file:
                await w_ch.send(content=member.mention, embed=emb, file=card_file, view=view)
            else:
                await w_ch.send(content=member.mention, embed=emb, view=view)
        except Exception as e:
            print(f"Welcome send error: {e}")

    if not is_test:
        c["total_welcomed"] = int(c.get("total_welcomed", 0)) + 1
        save_db()

    # 6. Optional Custom Welcome DM Packet
    if c.get("dm_enabled", True) and not member.bot and not is_test:
        dm_txt = render_vars(c["dm_message"], member, inviter_str, inv_cnt)
        dm_emb = discord.Embed(
            title=f"👋 Welcome to {g.name}!",
            description=dm_txt[:2000],
            color=parse_hex_color(c.get("accent_hex", "F5B800")),
        )
        if g.icon:
            dm_emb.set_thumbnail(url=g.icon.url)
        dm_view = discord.ui.View()
        if c.get("rules_url", "").startswith(("http://", "https://")):
            dm_view.add_item(discord.ui.Button(label="Official Rules", style=discord.ButtonStyle.link, emoji="📜", url=c["rules_url"]))
        if c.get("group_url", "").startswith(("http://", "https://")):
            dm_view.add_item(discord.ui.Button(label="Official Group", style=discord.ButtonStyle.link, emoji="🌐", url=c["group_url"]))
        try:
            await member.send(embed=dm_emb, view=dm_view if len(dm_view.children) > 0 else None)
        except Exception:
            pass

    # 7. Milestone Celebration Check (50, 100, 250, 500, 1000...)
    m_cnt = g.member_count or len(g.members)
    if not is_test and w_ch and m_cnt in MILESTONES:
        try:
            await w_ch.send(
                embed=discord.Embed(
                    title=f"🎉 SERVER MILESTONE REACHED — {m_cnt:,} MEMBERS!",
                    description=f"Huge shoutout to {member.mention} for making **{g.name}** hit **`{m_cnt:,}`** members! 🚀",
                    color=discord.Color.brand_green(),
                )
            )
        except Exception:
            pass


# =====================================================================
# 7. BOT CORE & LIVE EVENT LISTENERS
# =====================================================================
class WelcomerV100Bot(commands.Bot):
    def __init__(self, mem_i: bool = True):
        intents = discord.Intents.default()
        intents.members = mem_i
        super().__init__(command_prefix="!", intents=intents, help_command=None)
        self._synced = False

    async def setup_hook(self):
        self.add_view(WelcomeInteractView())
        if not self._synced:
            try:
                await self.tree.sync()
                self._synced = True
            except Exception as e:
                print(f"Sync notice: {e}")

    async def on_ready(self):
        global BOT_STATUS
        BOT_STATUS = f"ONLINE as {self.user}"
        print(f"✅ Advanced Welcomer V100 ONLINE as {self.user} (PNG Cards: {PIL_AVAILABLE})")
        for g in self.guilds:
            asyncio.create_task(refresh_guild_invites(g))
        try:
            await self.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name="New Arrivals ✦ V100"))
        except Exception:
            pass

    async def on_invite_create(self, invite: discord.Invite):
        if invite.guild:
            await refresh_guild_invites(invite.guild)

    async def on_invite_delete(self, invite: discord.Invite):
        if invite.guild:
            await refresh_guild_invites(invite.guild)

    async def on_member_join(self, member: discord.Member):
        await send_welcome_packet(member, is_test=False)

    async def on_member_remove(self, member: discord.Member):
        """Saves safe roles for Rejoin Memory, updates Invite Left stats & posts Goodbye card."""
        g = member.guild
        c = gcfg(g.id)

        if not member.bot and c.get("restore_roles", True):
            safe_ids = [
                r.id for r in member.roles
                if not r.is_default() and not r.managed and not r.permissions.administrator and not r.permissions.manage_guild
            ]
            if safe_ids:
                c["saved_roles"][str(member.id)] = safe_ids[:15]

        rec = c["invited_by"].pop(str(member.id), None)
        if rec and not rec.get("fake"):
            inv_id = str(rec["inviter"])
            if inv_id in c["invite_stats"]:
                c["invite_stats"][inv_id]["left"] = int(c["invite_stats"][inv_id].get("left", 0)) + 1
        save_db()

        gb_ch = g.get_channel(c.get("goodbye_ch", 0))
        if gb_ch:
            dur = format_duration(discord.utils.utcnow() - member.joined_at) if member.joined_at else "Unknown"
            txt = render_vars(c["goodbye_msg"], member, duration=dur)
            emb = discord.Embed(description=txt, color=discord.Color.dark_grey(), timestamp=discord.utils.utcnow())
            emb.set_author(name=f"{member.display_name} left the server", icon_url=member.display_avatar.url)
            try:
                await gb_ch.send(embed=emb)
            except Exception:
                pass

    async def on_member_update(self, before: discord.Member, after: discord.Member):
        """Celebrates new Nitro Server Boosters automatically!"""
        if before.premium_since is None and after.premium_since is not None:
            g = after.guild
            c = gcfg(g.id)
            b_ch = g.get_channel(c.get("boost_ch", 0)) or g.get_channel(c.get("welcome_ch", 0))
            if b_ch:
                emb = discord.Embed(
                    title="💎 NEW SERVER BOOST — THANK YOU!",
                    description=(
                        f"{after.mention} just boosted **{g.name}**!\n"
                        f"🚀 **Total Boosts:** `{g.premium_subscription_count}` • 🏆 **Server Level:** `Tier {g.premium_tier}`"
                    ),
                    color=discord.Color.from_rgb(244, 127, 255),
                    timestamp=discord.utils.utcnow(),
                )
                emb.set_thumbnail(url=after.display_avatar.url)
                try:
                    await b_ch.send(content=after.mention, embed=emb)
                except Exception:
                    pass


# =====================================================================
# 8. SLASH COMMANDS (COMPLETE V100 CONTROL SUITE)
# =====================================================================
def reg_cmds(bot: WelcomerV100Bot):
    @bot.tree.command(name="welcome_setup", description="Set Welcome Channel, Goodbye Channel, Security Logs, Boost Channel & Accent Color")
    async def s_setup(
        i: discord.Interaction,
        welcome_channel: discord.TextChannel,
        goodbye_channel: discord.TextChannel = None,
        log_channel: discord.TextChannel = None,
        boost_channel: discord.TextChannel = None,
        accent_hex: str = "F5B800",
    ):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        c = gcfg(i.guild.id)
        c.update({
            "welcome_ch": welcome_channel.id,
            "goodbye_ch": goodbye_channel.id if goodbye_channel else 0,
            "log_ch": log_channel.id if log_channel else 0,
            "boost_ch": boost_channel.id if boost_channel else welcome_channel.id,
            "accent_hex": accent_hex.strip().lstrip("#")[:6] or "F5B800",
        })
        save_db()
        await refresh_guild_invites(i.guild)
        await i.response.send_message(
            f"✅ **Welcomer V100 Configured!**\n"
            f"👋 **Welcome:** {welcome_channel.mention} • 🚪 **Goodbye:** {goodbye_channel.mention if goodbye_channel else '*Off*'}\n"
            f"🛡️ **Alt/Raid Logs:** {log_channel.mention if log_channel else '*Off*'} • 💎 **Boosts:** {(boost_channel or welcome_channel).mention}\n"
            f"🎨 **PNG Banner Cards:** `{'ENABLED 🟢' if PIL_AVAILABLE else 'Embed Mode (add pillow to requirements.txt for PNG cards)'}`\n\n"
            f"👉 Run **`/welcome_test`** right now to preview your live welcome card!",
            ephemeral=True,
        )

    @bot.tree.command(name="welcome_customize", description="Customize title, message, DM packet, banner image, Rules URL & Group URL")
    async def s_cust(
        i: discord.Interaction,
        title: str = None,
        message: str = None,
        dm_enabled: bool = None,
        dm_message: str = None,
        rules_url: str = None,
        group_url: str = None,
        banner_url: str = None,
        use_png_card: bool = None,
    ):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        c = gcfg(i.guild.id)
        if title is not None:
            c["title"] = title[:180]
        if message is not None:
            c["message"] = message.replace("\\n", "\n")[:1500]
        if dm_enabled is not None:
            c["dm_enabled"] = dm_enabled
        if dm_message is not None:
            c["dm_message"] = dm_message.replace("\\n", "\n")[:1200]
        if rules_url is not None:
            c["rules_url"] = rules_url.strip()
        if group_url is not None:
            c["group_url"] = group_url.strip()
        if banner_url is not None:
            c["banner_url"] = banner_url.strip()
        if use_png_card is not None:
            c["use_card_image"] = use_png_card
        save_db()
        await i.response.send_message(
            "✅ **Welcomer V100 Design Updated!**\n"
            "Available placeholders: `{mention}`, `{user}`, `{server}`, `{count}`, `{ordinal}`, `{inviter}`, `{inviter_count}`, `{created_rel}`\n"
            "👉 Test it live with **`/welcome_test`**!",
            ephemeral=True,
        )

    @bot.tree.command(name="welcome_autorole", description="Set Human Auto-Roles (up to 3), Bot Auto-Role & Rejoin Role Restoration")
    async def s_ar(
        i: discord.Interaction,
        human_role_1: discord.Role = None,
        human_role_2: discord.Role = None,
        human_role_3: discord.Role = None,
        bot_role: discord.Role = None,
        restore_roles_on_rejoin: bool = True,
    ):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        c = gcfg(i.guild.id)
        c["human_roles"] = [r.id for r in (human_role_1, human_role_2, human_role_3) if r]
        c["bot_role"] = bot_role.id if bot_role else 0
        c["restore_roles"] = restore_roles_on_rejoin
        save_db()
        h_str = ", ".join(f"<@&{rid}>" for rid in c["human_roles"]) or "*None*"
        await i.response.send_message(
            f"✅ **Auto-Role Engine Updated!**\n"
            f"👤 **Human Auto-Roles:** {h_str}\n"
            f"🤖 **Bot Auto-Role:** {bot_role.mention if bot_role else '*None*'}\n"
            f"♻️ **Rejoin Role Memory:** `{'ON 🟢' if restore_roles_on_rejoin else 'OFF 🔴'}`\n"
            f"*(Make sure my Bot Role sits ABOVE these roles in Server Settings ➔ Roles!)*",
            ephemeral=True,
        )

    @bot.tree.command(name="welcome_security", description="Configure Alt-Account Age Shield, Raid-Spike Threshold & Quarantine Role")
    async def s_sec(
        i: discord.Interaction,
        min_account_age_days: int = 7,
        raid_joins_threshold: int = 6,
        quarantine_role: discord.Role = None,
        raid_mode: bool = None,
    ):
        if not i.user.guild_permissions.administrator:
            return await i.response.send_message("❌ Administrators only.", ephemeral=True)
        c = gcfg(i.guild.id)
        c["min_age_days"] = max(0, min(min_account_age_days, 365))
        c["raid_threshold"] = max(3, min(raid_joins_threshold, 50))
        if quarantine_role is not None:
            c["quarantine_role"] = quarantine_role.id
        if raid_mode is not None:
            c["raid_mode"] = raid_mode
        save_db()
        q_str = f"<@&{c['quarantine_role']}>" if c["quarantine_role"] else "*None*"
        await i.response.send_message(
            f"🛡️ **V100 Security Shield Updated!**\n"
            f"👶 **Alt Flag Threshold:** `< {c['min_age_days']} day(s)`\n"
            f"🚨 **Raid Spike Trigger:** `{c['raid_threshold']}` joins in `{c['raid_window_sec']}s`\n"
            f"🔒 **Quarantine Role:** {q_str}\n"
            f"⚡ **Raid Mode Currently:** `{'ACTIVE 🔴' if c['raid_mode'] else 'NORMAL 🟢'}`",
            ephemeral=True,
        )

    @bot.tree.command(name="welcome_test", description="Send a live preview of your V100 Welcome Card & Buttons right now")
    async def s_test(i: discord.Interaction):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        await i.response.defer(ephemeral=True)
        await send_welcome_packet(i.user, is_test=True, override_ch=i.channel)
        await i.followup.send("✅ Live V100 welcome preview posted in this channel!", ephemeral=True)

    @bot.tree.command(name="invites", description="Check invite stats (Regular, Left & Fake Alts) for yourself or a member")
    async def s_inv(i: discord.Interaction, member: discord.Member = None):
        target = member or i.user
        st = gcfg(i.guild.id)["invite_stats"].get(str(target.id), {"regular": 0, "left": 0, "fake": 0})
        net = max(0, st["regular"] - st["left"])
        emb = discord.Embed(
            title=f"🎟️ Invite Analytics — {target.display_name}",
            description=(
                f"🏆 **Total Active Invites:** **`{net}`**\n"
                f"╰ ✅ Regular: `{st['regular']}` • 🚪 Left: `{st['left']}` • ⚠️ Fake/Alts: `{st['fake']}`"
            ),
            color=parse_hex_color(gcfg(i.guild.id).get("accent_hex", "F5B800")),
        )
        emb.set_thumbnail(url=target.display_avatar.url)
        await i.response.send_message(embed=emb)

    @bot.tree.command(name="invite_leaderboard", description="Show the Top 10 Server Inviters Leaderboard")
    async def s_lb(i: discord.Interaction):
        stats = gcfg(i.guild.id)["invite_stats"]
        ranked = sorted(
            ((uid, max(0, d["regular"] - d["left"]), d["regular"], d["left"]) for uid, d in stats.items()),
            key=lambda x: x[1],
            reverse=True,
        )[:10]
        if not ranked:
            return await i.response.send_message("📊 No tracked invites yet!", ephemeral=True)
        lines = [f"**#{idx}** <@{uid}> — **`{net}`** invites *(+{reg} joined, -{lft} left)*" for idx, (uid, net, reg, lft) in enumerate(ranked, 1)]
        await i.response.send_message(embed=discord.Embed(title=f"🏆 {i.guild.name} — Top Inviters", description="\n".join(lines), color=discord.Color.gold()))

    @bot.tree.command(name="welcome_dashboard", description="Inspect your full Welcomer V100 settings & live stats")
    async def s_dash(i: discord.Interaction):
        if not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("❌ Manage Server / Admin required.", ephemeral=True)
        c = gcfg(i.guild.id)
        w_str = f"<#{c['welcome_ch']}>" if c["welcome_ch"] else "*Not set*"
        gb_str = f"<#{c['goodbye_ch']}>" if c["goodbye_ch"] else "*Off*"
        l_str = f"<#{c['log_ch']}>" if c["log_ch"] else "*Off*"
        b_str = f"<#{c['boost_ch']}>" if c["boost_ch"] else "*Welcome Ch*"
        emb = discord.Embed(
            title=f"⚙️ {i.guild.name} — WELCOMER V100 DASHBOARD",
            description=(
                f"👋 **Welcome:** {w_str} • 🚪 **Goodbye:** {gb_str}\n"
                f"🛡️ **Logs:** {l_str} • 💎 **Boosts:** {b_str}\n"
                f"🎨 **PNG Cards:** `{'ON 🟢' if (c['use_card_image'] and PIL_AVAILABLE) else 'Embed Mode'}` • "
                f"💌 **DM Packet:** `{'ON 🟢' if c['dm_enabled'] else 'OFF 🔴'}`\n"
                f"♻️ **Rejoin Role Restore:** `{'ON 🟢' if c['restore_roles'] else 'OFF 🔴'}` • "
                f"🚨 **Raid Mode:** `{'ACTIVE 🔴' if c['raid_mode'] else 'NORMAL 🟢'}`\n"
                f"📈 **Total Welcomed:** `{c['total_welcomed']:,}` • 🎟️ **Cached Invites:** `{len(INVITE_CACHE.get(i.guild.id, {}))}`"
            ),
            color=parse_hex_color(c.get("accent_hex", "F5B800")),
        )
        await i.response.send_message(embed=emb, ephemeral=True)


# =====================================================================
# 9. MAIN ENTRYPOINT (24/7 + 429 AUTO-RETRY)
# =====================================================================
async def main():
    global BOT_STATUS
    await run_web()
    asyncio.create_task(self_ping())
    if not TOKEN:
        BOT_STATUS = "MISSING BOT_TOKEN"
        print("❌ ERROR: Add BOT_TOKEN in Environment Variables!")
        while True:
            await asyncio.sleep(3600)
    mem_i, w = True, 90
    while True:
        bot = WelcomerV100Bot(mem_i)
        reg_cmds(bot)
        try:
            await bot.start(TOKEN)
            break
        except discord.PrivilegedIntentsRequired:
            print("⚠️ Enable SERVER MEMBERS INTENT in Discord Developer Portal -> Bot so joins & autoroles trigger!")
            await bot.close()
            mem_i = False
        except discord.HTTPException as e:
            await bot.close()
            if e.status == 429:
                BOT_STATUS = f"429 wait {w}s"
                await asyncio.sleep(w)
                w = min(w + 60, 300)
            else:
                await asyncio.sleep(60)
        except Exception as e:
            await bot.close()
            BOT_STATUS = f"Retry ({type(e).__name__})"
            await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())
    
