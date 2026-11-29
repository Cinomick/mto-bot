import asyncio
import os, threading
import discord
from discord.ext import commands
from flask import Flask

app = Flask(__name__)
@app.route("/")
def home():
    return "MTO bot aktif"

def run_web():
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))

threading.Thread(target=run_web, daemon=True).start()

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    print(f"{bot.user} olarak giris yapildi")

# --- Ticket sistemi v2 (fotoğraftaki gibi: tek buton -> kategori seçimi -> form) ---
# Panel: "BİLET KATEGORİLERİ" embed + tek "Destek Talebi Oluştur" butonu.
# Buton -> kategori seçim menüsü -> "Sorununuz" modalı (max 1000 karakter).
# Gönderince seçilen kategoriye göre özel bilet kanalı açılır.
# Not: discord.py 2.3.2'de modal içine seçim menüsü konulamadığı için
# kategori seçimi ayrı bir seçim menüsü adımında yapılıyor (ekrandaki
# "Bilet kategorisi" listesiyle aynı), ardından sorun formu açılıyor.

TICKET_KATEGORILERI = {
    "yonetim": {
        "etiket": "Yönetim Bileti",
        "emoji": "🏴",
        "prefix": "yonetim-bilet",
        "aciklama": "Ciddi ve üst yönetim gerektiren önemli konular için bu kategoriyi seçiniz.",
    },
    "gamepass": {
        "etiket": "Gamepass Bileti",
        "emoji": "🟧",
        "prefix": "gamepass-bilet",
        "aciklama": "Robux ile alınan rütbe/gamepass sorunları için bu kategoriyi seçiniz.",
    },
    "general": {
        "etiket": "General Bileti",
        "emoji": "🚩",
        "prefix": "general-bilet",
        "aciklama": "Oyun içi sorunlar, kural ihlalleri ve genel destek için seçiniz",
    },
    "moderator": {
        "etiket": "Moderatör Bileti",
        "emoji": "🔵",
        "prefix": "moderator-bilet",
        "aciklama": "Discord içi sorunlar, kural ihlalleri ve moderasyon desteği için seçiniz.",
    },
    "nizam": {
        "etiket": "Nizam Bileti",
        "emoji": "♦️",
        "prefix": "nizam-bilet",
        "aciklama": "Ceza şikayetleri veya sorunlar ile ilgili açabilirsiniz.",
    },
    "transfer": {
        "etiket": "Transfer Bileti",
        "emoji": "🎟️",
        "prefix": "transfer-bilet",
        "aciklama": "Transfer olmak için bu bilet kategorisini seçiniz.",
    },
}

PANEL_ACIKLAMA = (
    "🏴 **Yönetim Bileti** - Ciddi ve üst yönetim gerektiren önemli konular için bu kategoriyi seçiniz.\n"
    "🟧 **Gamepass Bileti** - Robux ile alınan rütbe/gamepass sorunları için bu kategoriyi seçiniz.\n"
    "🚩 **General Bileti** - Oyun içi sorunlar, kural ihlalleri ve genel destek için seçiniz\n"
    "🔵 **Moderatör Bileti** - Discord içi sorunlar, kural ihlalleri ve moderasyon desteği için seçiniz.\n"
    "♦️ **Nizam Bileti** - Ceza şikayetleri veya sorunlar ile ilgili açabilirsiniz.\n"
    "🎟️ **Transfer Bileti** - Transfer olmak için bu bilet kategorisini seçiniz."
)


def _yetkili_roller(guild):
    """Ticket kanallarini gorebilecek roller: yonetici / kanal yonetimi yetkisi olanlar."""
    roller = []
    for rol in guild.roles:
        if rol.permissions.administrator or rol.permissions.manage_channels:
            roller.append(rol)
    return roller


async def _acik_bilet(guild, kullanici_id):
    """Aynı kişinin açık bileti varsa kanalını döndür, yoksa None."""
    for kanal in guild.text_channels:
        if kanal.topic and kanal.topic.startswith(f"ticket:{kullanici_id}|"):
            return kanal
    return None


async def _bilet_kanali_ac(interaction: discord.Interaction, kategori_key: str, sorun: str):
    """Seçilen kategoriye göre özel bilet kanalı açar, ilk mesajı atar."""
    guild = interaction.guild
    bilgi = TICKET_KATEGORILERI[kategori_key]

    mevcut = await _acik_bilet(guild, interaction.user.id)
    if mevcut is not None:
        return None, mevcut

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        interaction.user: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True),
        guild.me: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, manage_channels=True),
    }
    for rol in _yetkili_roller(guild):
        overwrites[rol] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True)

    # Bilet kanallarini DESTEK KANALLARI kategorisine koy (TEAF kopyasinda var)
    kategori = discord.utils.find(
        lambda c: "DESTEK" in c.name.upper(), guild.categories)

    kanal = await guild.create_text_channel(
        name=f"{bilgi['prefix']}-{interaction.user.name}",
        category=kategori,
        topic=f"ticket:{interaction.user.id}|{kategori_key}",
        overwrites=overwrites,
        reason=f"{bilgi['etiket']} acildi ({interaction.user})",
    )
    embed = discord.Embed(
        title=f"{bilgi['emoji']} {bilgi['etiket']}",
        description=f"{interaction.user.mention} biletin acildi.\n\n"
                    f"**Bilet kategorisi:** {bilgi['etiket']}\n"
                    f"**Sorununuz:** {sorun}\n\n"
                    "Yetkili ekibi en kisa surede bakacak. "
                    "Isin bitince asagidaki **Bileti Kapat** butonuna bas, kanal silinir.",
        color=discord.Color.green(),
    )
    await kanal.send(embed=embed, view=TicketCloseView())
    return kanal, None


class TicketCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Bileti Kapat", emoji="🔒", style=discord.ButtonStyle.danger,
                       custom_id="ticket:kapat")
    async def kapat(self, interaction: discord.Interaction, button: discord.ui.Button):
        kanal = interaction.channel
        if not isinstance(kanal, discord.TextChannel):
            await interaction.response.send_message("Bu buton sadece bilet kanalinda calisir.", ephemeral=True)
            return
        # Sadece bileti acan veya yetkili kapatabilir
        konu = kanal.topic or ""
        acan_id = None
        if konu.startswith("ticket:"):
            try:
                acan_id = int(konu.split(":")[1].split("|")[0])
            except (ValueError, IndexError):
                acan_id = None
        yetkili = interaction.user.guild_permissions.administrator or interaction.user.guild_permissions.manage_channels
        if interaction.user.id != acan_id and not yetkili:
            await interaction.response.send_message("Bu bileti sadece acan kisi veya yetkili kapatabilir.", ephemeral=True)
            return
        await interaction.response.send_message("Bilet kapatiliyor, kanal 3 saniye icinde silinecek...", ephemeral=True)
        await asyncio.sleep(3)
        try:
            await kanal.delete(reason=f"Bilet kapatildi ({interaction.user})")
        except discord.HTTPException:
            pass


class TicketFormModal(discord.ui.Modal):
    """Kategori seçildikten sonra açılan sorun formu."""

    def __init__(self, kategori_key: str):
        bilgi = TICKET_KATEGORILERI[kategori_key]
        super().__init__(title="Destek Talebi Oluştur")
        self.kategori_key = kategori_key
        self.sorun = discord.ui.TextInput(
            label="Sorununuz",
            style=discord.TextStyle.paragraph,
            placeholder="Sorununuzu yazin...",
            required=True,
            max_length=1000,
        )
        self.add_item(self.sorun)

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message("Bu form sadece sunucuda calisir.", ephemeral=True)
            return
        try:
            kanal, mevcut = await _bilet_kanali_ac(
                interaction, self.kategori_key, self.sorun.value)
        except discord.Forbidden:
            await interaction.response.send_message(
                "Kanal olusturamadim, botun Kanallari Yonet izni yok.", ephemeral=True)
            return
        except discord.HTTPException as e:
            await interaction.response.send_message(f"Kanal olusturulamadi: {e}", ephemeral=True)
            return
        if mevcut is not None:
            await interaction.response.send_message(
                f"Zaten acik bir biletin var: {mevcut.mention}", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Biletin acildi: {kanal.mention}", ephemeral=True)


class TicketCategoryView(discord.ui.View):
    """'Destek Talebi Oluştur' butonundan sonra açılan kategori seçim menüsü."""

    def __init__(self):
        super().__init__(timeout=180)
        secim = discord.ui.Select(
            custom_id="ticket:kategori-sec",
            placeholder="Seçim yap",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(
                    label=bilgi["etiket"],
                    value=key,
                    description=bilgi["aciklama"],
                    emoji=bilgi["emoji"],
                )
                for key, bilgi in TICKET_KATEGORILERI.items()
            ],
        )
        secim.callback = self._kategori_secildi
        self.add_item(secim)

    async def _kategori_secildi(self, interaction: discord.Interaction):
        secilen = interaction.data["values"][0]
        await interaction.response.send_modal(TicketFormModal(secilen))


class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Destek Talebi Oluştur", emoji="🎟️",
                       style=discord.ButtonStyle.primary,
                       custom_id="ticket:olustur")
    async def olustur(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None:
            await interaction.response.send_message("Bu buton sadece sunucuda calisir.", ephemeral=True)
            return
        mevcut = await _acik_bilet(interaction.guild, interaction.user.id)
        if mevcut is not None:
            await interaction.response.send_message(
                f"Zaten acik bir biletin var: {mevcut.mention}", ephemeral=True)
            return
        await interaction.response.send_message(
            "Bilet kategorisini seç:",
            view=TicketCategoryView(),
            ephemeral=True,
        )


@bot.event
async def setup_hook():
    # Kalici butonlar: bot yeniden baslasa bile eski paneller calisir
    bot.add_view(TicketPanelView())
    bot.add_view(TicketCloseView())


@bot.command(name="ticketpanel", aliases=["ticketkur", "biletpanel"])
@commands.has_permissions(administrator=True)
async def ticketpanel(ctx):
    """Destek panelini bu kanala gonderir.

    Kullanim: #destek-sistemi kanalinda `!ticketpanel` yaz.
    """
    if ctx.guild is None:
        await ctx.send("Bu komut sadece sunucuda kullanilir.")
        return
    embed = discord.Embed(
        title="BİLET KATEGORİLERİ",
        description=PANEL_ACIKLAMA,
        color=discord.Color.blurple(),
    )
    await ctx.send(embed=embed, view=TicketPanelView())
    try:
        await ctx.message.delete()
    except discord.HTTPException:
        pass


@ticketpanel.error
async def ticketpanel_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("Bu komutu sadece yonetici kullanabilir.")
    else:
        await ctx.send(f"Bir hata oldu: {error}")


@bot.command()
async def ping(ctx):
    await ctx.send("pong")


def _map_overwrites(source_channel, target_guild):
    """Kaynak kanalin izinlerini hedef sunucudaki ayni isimli rollere cevirir.

    Uye bazli izinler sunucular arasi tasinamaz, atlanir.
    @everyone rolu isimle eslesir (her sunucuda var).
    """
    overwrites = {}
    for target, overwrite in source_channel.overwrites.items():
        if isinstance(target, discord.Role):
            role = discord.utils.get(target_guild.roles, name=target.name)
            if role is not None:
                overwrites[role] = overwrite
        # discord.Member izinleri atlanir: baska sunucudaki uyeler eslesmez
    return overwrites


@bot.command(name="kur")
@commands.has_permissions(administrator=True)
async def kur(ctx, kaynak_sunucu_id: int = None):
    """Kaynak sunucunun (or. TEAF) kategori ve kanallarini bu sunucuya kopyalar.

    Kullanim: !kur <kaynak_sunucu_id>
    Ornek:    !kur 123456789012345678

    Botun kaynak sunucuda da uye olmasi gerekir, yoksa kaynak sunucuyu
    Discord API'sinden okuyamaz. Hedef sunucuda "Kanallari Yonet" izni gerekir.
    Mevcut kanallar silinmez, kopyalar yanlarina eklenir.
    """
    if ctx.guild is None:
        await ctx.send("Bu komut sadece sunucuda kullanilir.")
        return
    if kaynak_sunucu_id is None:
        await ctx.send("Kullanim: `!kur <kaynak_sunucu_id>`\nOrnek: `!kur 123456789012345678`")
        return

    hedef = ctx.guild

    # Kaynak sunucu: once cache'te ara, yoksa API'den cek
    kaynak = bot.get_guild(kaynak_sunucu_id)
    if kaynak is None:
        try:
            kaynak = await bot.fetch_guild(kaynak_sunucu_id)
        except discord.NotFound:
            await ctx.send("Kaynak sunucu bulunamadi. ID'yi kontrol et.")
            return
        except discord.Forbidden:
            await ctx.send("Bot kaynak sunucuda uye degil, o sunucuyu okuyamaz. Once botu kaynak sunucuya ekle.")
            return
        except discord.HTTPException as e:
            await ctx.send(f"Kaynak sunucu okunamadi: {e}")
            return

    # fetch_guild sadece ozet doner; kanal listesi icin tam guild gerekir
    if not kaynak.channels:
        try:
            kaynak = await bot.fetch_guild(kaynak_sunucu_id)
        except discord.HTTPException:
            pass
    if not kaynak.channels:
        await ctx.send("Kaynak sunucunun kanallari okunamadi. Botun kaynak sunucuda uye oldugundan emin ol.")
        return

    if kaynak.id == hedef.id:
        await ctx.send("Kaynak ve hedef sunucu ayni, kopyalanacak bir sey yok.")
        return

    await ctx.send(f"'{kaynak.name}' sunucusundaki kategori ve kanallar kopyalaniyor, bekle...")

    kategori_haritasi = {}  # kaynak kategori id -> hedef kategori
    olusturulan_kategori = 0
    olusturulan_kanal = 0
    atlanan = 0

    # 1) Kategoriler (sirali)
    kategoriler = sorted(
        (c for c in kaynak.channels if isinstance(c, discord.CategoryChannel)),
        key=lambda c: c.position,
    )
    for kategori in kategoriler:
        try:
            yeni = await hedef.create_category(
                name=kategori.name,
                overwrites=_map_overwrites(kategori, hedef),
                position=kategori.position,
            )
            kategori_haritasi[kategori.id] = yeni
            olusturulan_kategori += 1
        except discord.Forbidden:
            await ctx.send("Kanallari Yonet iznim yok, kanallari olusturamiyorum.")
            return
        except discord.HTTPException:
            atlanan += 1
        await asyncio.sleep(0.3)

    # 2) Kategorisiz + kategorili kanallar (sirali)
    kanallar = sorted(
        (c for c in kaynak.channels if not isinstance(c, discord.CategoryChannel)),
        key=lambda c: (c.category.position if c.category else -1, c.position),
    )
    for kanal in kanallar:
        hedef_kategori = kategori_haritasi.get(kanal.category.id) if kanal.category else None
        overwrites = _map_overwrites(kanal, hedef)
        try:
            if isinstance(kanal, discord.TextChannel):
                await hedef.create_text_channel(
                    name=kanal.name,
                    category=hedef_kategori,
                    topic=kanal.topic,
                    slowmode_delay=kanal.slowmode_delay,
                    nsfw=kanal.is_nsfw(),
                    overwrites=overwrites,
                    position=kanal.position,
                )
            elif isinstance(kanal, discord.VoiceChannel):
                await hedef.create_voice_channel(
                    name=kanal.name,
                    category=hedef_kategori,
                    bitrate=kanal.bitrate,
                    user_limit=kanal.user_limit,
                    overwrites=overwrites,
                    position=kanal.position,
                )
            elif isinstance(kanal, discord.ForumChannel):
                await hedef.create_forum_channel(
                    name=kanal.name,
                    category=hedef_kategori,
                    topic=kanal.topic,
                    slowmode_delay=kanal.slowmode_delay,
                    nsfw=kanal.is_nsfw(),
                    overwrites=overwrites,
                    position=kanal.position,
                )
            elif isinstance(kanal, discord.StageChannel):
                await hedef.create_stage_channel(
                    name=kanal.name,
                    category=hedef_kategori,
                    bitrate=kanal.bitrate,
                    user_limit=kanal.user_limit,
                    overwrites=overwrites,
                    position=kanal.position,
                )
            else:
                atlanan += 1
                continue
            olusturulan_kanal += 1
        except discord.Forbidden:
            await ctx.send("Kanallari Yonet iznim yok, kanallari olusturamiyorum.")
            return
        except discord.HTTPException:
            atlanan += 1
        await asyncio.sleep(0.3)

    await ctx.send(
        f"Tamamlandi: {olusturulan_kategori} kategori ve {olusturulan_kanal} kanal "
        f"'{kaynak.name}' sunucusundan kopyalandi."
        + (f" {atlanan} kanal atlandi." if atlanan else "")
    )


@kur.error
async def kur_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("Bu komutu sadece yonetici kullanabilir.")
    elif isinstance(error, commands.BadArgument):
        await ctx.send("Sunucu ID'si sayi olmali. Ornek: `!kur 123456789012345678`")
    else:
        await ctx.send(f"Bir hata oldu: {error}")

bot.run(os.environ["DISCORD_TOKEN"])
