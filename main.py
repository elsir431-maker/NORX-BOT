import os
import asyncio
import re
import time
import random
import sqlite3
import logging
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

# =========================
# NORX BOT - Secure baseline
# =========================
TOKEN = os.getenv("DISCORD_BOT_TOKEN", "").strip()
GUILD_ID = int(os.getenv("DISCORD_GUILD_ID", "0") or "0")
DB_PATH = os.getenv("NORX_DB_PATH", "norx.sqlite3")
XP_MIN = 1
XP_MAX = 5
XP_PER_LEVEL = 100
XP_COOLDOWN_SECONDS = 60
MAX_REPLY_LENGTH = 1500
MAX_TICKET_NAME_LENGTH = 80

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger("norx")

def db():
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS settings(
            guild_id INTEGER PRIMARY KEY,
            currency_enabled INTEGER NOT NULL DEFAULT 1,
            currency_name TEXT NOT NULL DEFAULT 'Coins',
            currency_symbol TEXT NOT NULL DEFAULT '🪙',
            welcome_channel_id INTEGER,
            welcome_text TEXT NOT NULL DEFAULT 'أهلاً {user} نورت السيرفر!',
            ticket_category_id INTEGER,
            ticket_support_role_id INTEGER
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS members(
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            xp INTEGER NOT NULL DEFAULT 0,
            level INTEGER NOT NULL DEFAULT 0,
            coins INTEGER NOT NULL DEFAULT 0,
            last_xp REAL NOT NULL DEFAULT 0,
            PRIMARY KEY(guild_id,user_id)
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS replies(
            guild_id INTEGER NOT NULL,
            trigger TEXT NOT NULL,
            response TEXT NOT NULL,
            PRIMARY KEY(guild_id,trigger)
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS tickets(
            channel_id INTEGER PRIMARY KEY,
            guild_id INTEGER NOT NULL,
            opener_id INTEGER NOT NULL,
            opened_at REAL NOT NULL
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS shop(
            guild_id INTEGER NOT NULL,
            item_name TEXT NOT NULL,
            role_id INTEGER NOT NULL,
            price INTEGER NOT NULL CHECK(price >= 0),
            PRIMARY KEY(guild_id,item_name)
        )""")

def get_settings(guild_id: int):
    with db() as con:
        con.execute("INSERT OR IGNORE INTO settings(guild_id) VALUES(?)", (guild_id,))
        return con.execute("SELECT * FROM settings WHERE guild_id=?", (guild_id,)).fetchone()

def get_member_row(guild_id: int, user_id: int):
    with db() as con:
        con.execute(
            "INSERT OR IGNORE INTO members(guild_id,user_id) VALUES(?,?)",
            (guild_id, user_id)
        )
        return con.execute(
            "SELECT * FROM members WHERE guild_id=? AND user_id=?",
            (guild_id, user_id)
        ).fetchone()

def is_admin(interaction: discord.Interaction) -> bool:
    return bool(interaction.guild and interaction.user.guild_permissions.manage_guild)

def admin_check():
    async def predicate(interaction: discord.Interaction):
        if not is_admin(interaction):
            raise app_commands.CheckFailure("هذا الأمر يتطلب صلاحية إدارة السيرفر.")
        return True
    return app_commands.check(predicate)

class TicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="فتح تذكرة",
        style=discord.ButtonStyle.primary,
        custom_id="norx:ticket:create",
        emoji="🎫"
    )
    async def create_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return await interaction.response.send_message("استخدم الزر داخل السيرفر.", ephemeral=True)

        existing = None
        with db() as con:
            row = con.execute(
                "SELECT channel_id FROM tickets WHERE guild_id=? AND opener_id=?",
                (interaction.guild.id, interaction.user.id)
            ).fetchone()
            if row:
                existing = interaction.guild.get_channel(row["channel_id"])

        if existing:
            return await interaction.response.send_message(
                f"لديك تذكرة مفتوحة بالفعل: {existing.mention}", ephemeral=True
            )

        settings = get_settings(interaction.guild.id)
        category = interaction.guild.get_channel(settings["ticket_category_id"]) if settings["ticket_category_id"] else None
        support_role = interaction.guild.get_role(settings["ticket_support_role_id"]) if settings["ticket_support_role_id"] else None

        safe_name = re.sub(r"[^a-zA-Z0-9\u0600-\u06FF-]", "-", interaction.user.display_name.lower()).strip("-")
        channel_name = ("ticket-" + safe_name)[:MAX_TICKET_NAME_LENGTH]
        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            interaction.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True, read_message_history=True),
        }
        if support_role:
            overwrites[support_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

        try:
            channel = await interaction.guild.create_text_channel(
                name=channel_name or f"ticket-{interaction.user.id}",
                category=category if isinstance(category, discord.CategoryChannel) else None,
                overwrites=overwrites,
                reason=f"NORX ticket opened by {interaction.user.id}"
            )
            with db() as con:
                con.execute(
                    "INSERT INTO tickets(channel_id,guild_id,opener_id,opened_at) VALUES(?,?,?,?)",
                    (channel.id, interaction.guild.id, interaction.user.id, time.time())
                )
            await channel.send(
                f"مرحباً {interaction.user.mention}، اشرح طلبك هنا.\n"
                "لإغلاق التذكرة استخدم `/ticket_close`.",
                allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False)
            )
            await interaction.response.send_message(f"تم فتح تذكرتك: {channel.mention}", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message(
                "صلاحيات البوت لا تسمح بإنشاء القناة. امنحه Manage Channels.", ephemeral=True
            )
        except discord.HTTPException:
            await interaction.response.send_message("تعذر إنشاء التذكرة حالياً. حاول لاحقاً.", ephemeral=True)

class NORXBot(commands.Bot):
    async def setup_hook(self):
        init_db()
        self.add_view(TicketView())
        try:
            if GUILD_ID:
                guild = discord.Object(id=GUILD_ID)
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
            else:
                synced = await self.tree.sync()
            log.info("Synced %s slash commands", len(synced))
        except Exception:
            log.exception("Slash command sync failed")

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.message_content = True
bot = NORXBot(command_prefix="!", intents=intents, help_command=None)

@bot.event
async def on_ready():
    log.info("NORX online as %s (%s)", bot.user, bot.user.id)

@bot.event
async def on_member_join(member: discord.Member):
    settings = get_settings(member.guild.id)
    channel_id = settings["welcome_channel_id"]
    if not channel_id:
        return
    channel = member.guild.get_channel(channel_id)
    if not isinstance(channel, discord.TextChannel):
        return
    message = settings["welcome_text"].replace("{user}", member.mention).replace("{server}", member.guild.name)
    try:
        await channel.send(
            message[:1900],
            allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False)
        )
    except discord.HTTPException:
        log.warning("Could not send welcome message in guild %s", member.guild.id)

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    now = time.time()
    row = get_member_row(message.guild.id, message.author.id)
    if now - row["last_xp"] >= XP_COOLDOWN_SECONDS:
        gain = random.randint(XP_MIN, XP_MAX)
        new_xp = row["xp"] + gain
        new_level = new_xp // XP_PER_LEVEL
        leveled_up = new_level > row["level"]
        settings = get_settings(message.guild.id)
        coin_gain = (new_level - row["level"]) * 10 if settings["currency_enabled"] else 0
        with db() as con:
            con.execute(
                "UPDATE members SET xp=?, level=?, coins=coins+?, last_xp=? WHERE guild_id=? AND user_id=?",
                (new_xp, new_level, coin_gain, now, message.guild.id, message.author.id)
            )
        if leveled_up:
            try:
                text = f"🎉 {message.author.mention} وصلت للمستوى **{new_level}**!"
                if coin_gain:
                    text += f" وحصلت على **{coin_gain}** {settings['currency_symbol']}"
                await message.channel.send(
                    text,
                    allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False)
                )
            except discord.HTTPException:
                pass

    content = message.content.strip().casefold()
    if content:
        with db() as con:
            reply = con.execute(
                "SELECT response FROM replies WHERE guild_id=? AND lower(trigger)=?",
                (message.guild.id, content)
            ).fetchone()
        if reply:
            try:
                await message.channel.send(
                    reply["response"][:MAX_REPLY_LENGTH],
                    allowed_mentions=discord.AllowedMentions.none()
                )
            except discord.HTTPException:
                pass
    await bot.process_commands(message)

@bot.tree.command(name="ping", description="عرض سرعة استجابة NORX")
async def ping(interaction: discord.Interaction):
    await interaction.response.send_message(f"🏓 {round(bot.latency * 1000)}ms", ephemeral=True)

@bot.tree.command(name="level", description="عرض مستواك وخبرتك")
@app_commands.describe(member="العضو المراد عرض مستواه")
async def level(interaction: discord.Interaction, member: Optional[discord.Member] = None):
    if not interaction.guild:
        return await interaction.response.send_message("هذا الأمر داخل السيرفر فقط.", ephemeral=True)
    target = member or interaction.user
    row = get_member_row(interaction.guild.id, target.id)
    current = row["xp"] % XP_PER_LEVEL
    await interaction.response.send_message(
        f"**{target.display_name}**\nالمستوى: **{row['level']}**\nالخبرة: **{current}/{XP_PER_LEVEL}**",
        ephemeral=True
    )

@bot.tree.command(name="leaderboard", description="أفضل 10 أعضاء حسب المستوى")
async def leaderboard(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("هذا الأمر داخل السيرفر فقط.", ephemeral=True)
    with db() as con:
        rows = con.execute(
            "SELECT user_id,level,xp FROM members WHERE guild_id=? ORDER BY level DESC,xp DESC LIMIT 10",
            (interaction.guild.id,)
        ).fetchall()
    if not rows:
        return await interaction.response.send_message("لا توجد بيانات بعد.", ephemeral=True)
    lines = []
    for i, r in enumerate(rows, 1):
        member = interaction.guild.get_member(r["user_id"])
        label = member.display_name if member else f"عضو {r['user_id']}"
        lines.append(f"`{i}.` **{discord.utils.escape_markdown(label)}** — مستوى {r['level']}")
    await interaction.response.send_message("🏆 **لوحة المتصدرين**\n" + "\n".join(lines))

@bot.tree.command(name="balance", description="عرض رصيد العملات")
async def balance(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("هذا الأمر داخل السيرفر فقط.", ephemeral=True)
    settings = get_settings(interaction.guild.id)
    if not settings["currency_enabled"]:
        return await interaction.response.send_message("نظام العملات معطّل في هذا السيرفر.", ephemeral=True)
    row = get_member_row(interaction.guild.id, interaction.user.id)
    await interaction.response.send_message(
        f"رصيدك: **{row['coins']} {settings['currency_symbol']} {settings['currency_name']}**",
        ephemeral=True
    )

@bot.tree.command(name="currency_toggle", description="تشغيل أو إيقاف نظام العملات")
@admin_check()
@app_commands.describe(enabled="True للتشغيل، False للإيقاف")
async def currency_toggle(interaction: discord.Interaction, enabled: bool):
    settings = get_settings(interaction.guild.id)
    with db() as con:
        con.execute("UPDATE settings SET currency_enabled=? WHERE guild_id=?",
                    (1 if enabled else 0, interaction.guild.id))
    state = "تم تشغيل" if enabled else "تم إيقاف"
    await interaction.response.send_message(f"{state} نظام العملات.", ephemeral=True)

@bot.tree.command(name="currency_name", description="تغيير اسم ورمز العملة")
@admin_check()
@app_commands.describe(name="اسم العملة", symbol="رمز العملة مثل 🪙")
async def currency_name(interaction: discord.Interaction, name: str, symbol: str):
    if not 1 <= len(name) <= 24 or not 1 <= len(symbol) <= 8:
        return await interaction.response.send_message("الاسم أو الرمز طويل/غير صالح.", ephemeral=True)
    with db() as con:
        con.execute("UPDATE settings SET currency_name=?,currency_symbol=? WHERE guild_id=?",
                    (name, symbol, interaction.guild.id))
    await interaction.response.send_message("تم تحديث اسم ورمز العملة.", ephemeral=True)

@bot.tree.command(name="coins", description="إضافة أو خصم عملات لعضو")
@admin_check()
@app_commands.describe(member="العضو", amount="عدد العملات؛ استخدم رقماً موجباً للإضافة وسالباً للخصم")
async def coins(interaction: discord.Interaction, member: discord.Member, amount: int):
    settings = get_settings(interaction.guild.id)
    if not settings["currency_enabled"]:
        return await interaction.response.send_message("نظام العملات معطّل حالياً.", ephemeral=True)
    if amount == 0 or abs(amount) > 1_000_000:
        return await interaction.response.send_message("المبلغ يجب أن يكون بين -1,000,000 و1,000,000 وألا يساوي صفراً.", ephemeral=True)
    row = get_member_row(interaction.guild.id, member.id)
    new_balance = max(0, row["coins"] + amount)
    with db() as con:
        con.execute("UPDATE members SET coins=? WHERE guild_id=? AND user_id=?",
                    (new_balance, interaction.guild.id, member.id))
    await interaction.response.send_message(f"الرصيد الجديد لـ {member.mention}: **{new_balance} {settings['currency_symbol']}**", ephemeral=True)

@bot.tree.command(name="welcome_set", description="تحديد قناة ونص الترحيب")
@admin_check()
@app_commands.describe(channel="قناة الترحيب", message="استخدم {user} للعضو و{server} لاسم السيرفر")
async def welcome_set(interaction: discord.Interaction, channel: discord.TextChannel, message: str):
    if not 1 <= len(message) <= 1800:
        return await interaction.response.send_message("رسالة الترحيب يجب أن تكون بين 1 و1800 حرف.", ephemeral=True)
    with db() as con:
        con.execute("UPDATE settings SET welcome_channel_id=?,welcome_text=? WHERE guild_id=?",
                    (channel.id, message, interaction.guild.id))
    await interaction.response.send_message("تم حفظ إعدادات الترحيب.", ephemeral=True)

@bot.tree.command(name="ticket_setup", description="إرسال لوحة فتح التذاكر")
@admin_check()
@app_commands.describe(channel="القناة التي ستظهر فيها لوحة التذاكر", category="فئة قنوات التذاكر", support_role="رتبة فريق الدعم (اختياري)")
async def ticket_setup(interaction: discord.Interaction, channel: discord.TextChannel,
                       category: Optional[discord.CategoryChannel] = None,
                       support_role: Optional[discord.Role] = None):
    with db() as con:
        con.execute("UPDATE settings SET ticket_category_id=?,ticket_support_role_id=? WHERE guild_id=?",
                    (category.id if category else None, support_role.id if support_role else None, interaction.guild.id))
    try:
        await channel.send(
            embed=discord.Embed(
                title="🎫 الدعم الفني | NORX",
                description="اضغط الزر بالأسفل لفتح تذكرة خاصة مع فريق الدعم.",
                color=discord.Color.from_rgb(35, 145, 235)
            ),
            view=TicketView()
        )
        await interaction.response.send_message("تم نشر لوحة التذاكر وحفظ الإعدادات.", ephemeral=True)
    except discord.Forbidden:
        await interaction.response.send_message("البوت لا يملك صلاحية إرسال الرسائل أو تضمينات الروابط في هذه القناة.", ephemeral=True)

@bot.tree.command(name="ticket_close", description="إغلاق التذكرة الحالية")
async def ticket_close(interaction: discord.Interaction):
    if not interaction.guild or not isinstance(interaction.channel, discord.TextChannel):
        return await interaction.response.send_message("هذا الأمر داخل قناة تذكرة.", ephemeral=True)
    with db() as con:
        row = con.execute("SELECT opener_id FROM tickets WHERE channel_id=?", (interaction.channel.id,)).fetchone()
    if not row:
        return await interaction.response.send_message("هذه القناة ليست تذكرة مسجلة.", ephemeral=True)
    if interaction.user.id != row["opener_id"] and not interaction.user.guild_permissions.manage_channels:
        return await interaction.response.send_message("فقط صاحب التذكرة أو المشرف يستطيع إغلاقها.", ephemeral=True)
    await interaction.response.send_message("سيتم إغلاق التذكرة خلال 5 ثوانٍ.")
    await asyncio.sleep(5)
    with db() as con:
        con.execute("DELETE FROM tickets WHERE channel_id=?", (interaction.channel.id,))
    try:
        await interaction.channel.delete(reason=f"Ticket closed by {interaction.user.id}")
    except discord.Forbidden:
        log.warning("Missing permission to delete ticket channel %s", interaction.channel.id)

@bot.tree.command(name="reply_add", description="إضافة رد تلقائي لعبارة محددة")
@admin_check()
@app_commands.describe(trigger="الكلمة أو العبارة المطابقة تماماً", response="الرد الذي سيرسله البوت")
async def reply_add(interaction: discord.Interaction, trigger: str, response: str):
    trigger = trigger.strip()
    response = response.strip()
    if not 1 <= len(trigger) <= 80 or not 1 <= len(response) <= MAX_REPLY_LENGTH:
        return await interaction.response.send_message("تحقق من طول العبارة والرد.", ephemeral=True)
    with db() as con:
        con.execute("INSERT OR REPLACE INTO replies(guild_id,trigger,response) VALUES(?,?,?)",
                    (interaction.guild.id, trigger, response))
    await interaction.response.send_message("تمت إضافة الرد التلقائي.", ephemeral=True)

@bot.tree.command(name="reply_remove", description="حذف رد تلقائي")
@admin_check()
@app_commands.describe(trigger="العبارة التي تريد حذف ردها")
async def reply_remove(interaction: discord.Interaction, trigger: str):
    with db() as con:
        cur = con.execute("DELETE FROM replies WHERE guild_id=? AND lower(trigger)=?",
                          (interaction.guild.id, trigger.strip().casefold()))
    await interaction.response.send_message("تم حذف الرد." if cur.rowcount else "لم أجد هذه العبارة.", ephemeral=True)

@bot.tree.command(name="shop_add", description="إضافة رتبة إلى المتجر")
@admin_check()
@app_commands.describe(name="اسم العنصر", role="الرتبة", price="السعر بالعملات")
async def shop_add(interaction: discord.Interaction, name: str, role: discord.Role, price: app_commands.Range[int, 1, 1000000]):
    settings = get_settings(interaction.guild.id)
    if not settings["currency_enabled"]:
        return await interaction.response.send_message("فعّل نظام العملات أولاً لإدارة المتجر.", ephemeral=True)
    if role.is_default() or role.managed or role >= interaction.guild.me.top_role:
        return await interaction.response.send_message("لا يمكن بيع هذه الرتبة؛ ارفع رتبة البوت فوق رتبة العنصر.", ephemeral=True)
    with db() as con:
        con.execute("INSERT OR REPLACE INTO shop(guild_id,item_name,role_id,price) VALUES(?,?,?,?)",
                    (interaction.guild.id, name[:40], role.id, price))
    await interaction.response.send_message("تمت إضافة العنصر للمتجر.", ephemeral=True)

@bot.tree.command(name="shop", description="عرض عناصر المتجر")
async def shop(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message("هذا الأمر داخل السيرفر فقط.", ephemeral=True)
    settings = get_settings(interaction.guild.id)
    if not settings["currency_enabled"]:
        return await interaction.response.send_message("المتجر متوقف لأن نظام العملات معطّل.", ephemeral=True)
    with db() as con:
        rows = con.execute("SELECT item_name,role_id,price FROM shop WHERE guild_id=? ORDER BY price",
                           (interaction.guild.id,)).fetchall()
    if not rows:
        return await interaction.response.send_message("المتجر فارغ حالياً.", ephemeral=True)
    lines = []
    for r in rows:
        role = interaction.guild.get_role(r["role_id"])
        if role:
            lines.append(f"**{discord.utils.escape_markdown(r['item_name'])}** — {role.mention} — {r['price']} {settings['currency_symbol']}")
    await interaction.response.send_message("\n".join(lines) or "لا توجد عناصر متاحة.")

@bot.tree.command(name="buy", description="شراء رتبة من المتجر")
@app_commands.describe(name="اسم العنصر كما يظهر في المتجر")
async def buy(interaction: discord.Interaction, name: str):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message("هذا الأمر داخل السيرفر فقط.", ephemeral=True)
    settings = get_settings(interaction.guild.id)
    if not settings["currency_enabled"]:
        return await interaction.response.send_message("نظام العملات معطّل.", ephemeral=True)
    with db() as con:
        item = con.execute("SELECT role_id,price FROM shop WHERE guild_id=? AND lower(item_name)=?",
                           (interaction.guild.id, name.strip().casefold())).fetchone()
    if not item:
        return await interaction.response.send_message("العنصر غير موجود.", ephemeral=True)
    role = interaction.guild.get_role(item["role_id"])
    if not role:
        return await interaction.response.send_message("الرتبة المرتبطة بالعنصر لم تعد موجودة.", ephemeral=True)
    row = get_member_row(interaction.guild.id, interaction.user.id)
    if row["coins"] < item["price"]:
        return await interaction.response.send_message("رصيدك لا يكفي.", ephemeral=True)
    if role in interaction.user.roles:
        return await interaction.response.send_message("لديك هذه الرتبة بالفعل.", ephemeral=True)
    if role >= interaction.guild.me.top_role:
        return await interaction.response.send_message("رتبة البوت يجب أن تكون أعلى من رتبة المتجر.", ephemeral=True)
    try:
        await interaction.user.add_roles(role, reason="NORX shop purchase")
        with db() as con:
            con.execute("UPDATE members SET coins=coins-? WHERE guild_id=? AND user_id=? AND coins>=?",
                        (item["price"], interaction.guild.id, interaction.user.id, item["price"]))
            changed = con.execute("SELECT changes()").fetchone()[0]
        if not changed:
            await interaction.user.remove_roles(role, reason="NORX purchase rollback")
            return await interaction.response.send_message("تغير رصيدك قبل إتمام الشراء؛ حاول مجدداً.", ephemeral=True)
        await interaction.response.send_message(f"تم الشراء بنجاح! حصلت على {role.mention}.", ephemeral=True)
    except discord.Forbidden:
        await interaction.response.send_message("البوت لا يملك صلاحية إدارة الرتب.", ephemeral=True)

@bot.tree.command(name="command_list", description="عرض قائمة أوامر NORX")
@app_commands.choices(group=[
    app_commands.Choice(name="الكل", value="all"),
    app_commands.Choice(name="الإدارة", value="admin"),
    app_commands.Choice(name="الأعضاء", value="member"),
])
async def command_list(interaction: discord.Interaction, group: app_commands.Choice[str]):
    admin = "`/currency_toggle` `/currency_name` `/coins` `/welcome_set` `/ticket_setup` `/reply_add` `/reply_remove` `/shop_add`"
    member = "`/ping` `/level` `/leaderboard` `/balance` `/shop` `/buy` `/ticket_close`"
    if group.value == "admin":
        msg = admin
    elif group.value == "member":
        msg = member
    else:
        msg = "**الإدارة:** " + admin + "\n**الأعضاء:** " + member
    await interaction.response.send_message(msg, ephemeral=True)

@bot.event
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.CheckFailure):
        message = str(error) or "ليس لديك صلاحية استخدام هذا الأمر."
    elif isinstance(error, app_commands.CommandOnCooldown):
        message = "انتظر قليلاً قبل إعادة المحاولة."
    else:
        log.exception("Slash command error", exc_info=error)
        message = "حدث خطأ غير متوقع. حاول لاحقاً."
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except discord.HTTPException:
        pass

if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Missing DISCORD_BOT_TOKEN environment variable.")
    if not GUILD_ID:
        log.warning("DISCORD_GUILD_ID is empty; commands will sync globally and may take longer.")
    bot.run(TOKEN, log_handler=None)
