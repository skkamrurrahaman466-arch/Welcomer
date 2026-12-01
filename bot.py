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
        emb.set_footer(text=f"User ID: {member.id} • {g.name} Welcomer V100" + (" [
