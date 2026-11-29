import asyncio
import os, random, re, threading, time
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


async def _ticket_bilgi(kanal):
    """Bilet kanalinin topic'inden acan id, kategori ve sahip id dondurur.

    Topic formati: ticket:<acan_id>|<kategori>|sahip:<sahip_id veya 0>
    Eski kanallarda sahip kismi olmayabilir, o zaman None doner.
    """
    konu = kanal.topic or ""
    if not konu.startswith("ticket:"):
        return None, None, None
    parcalar = konu.split("|")
    try:
        acan_id = int(parcalar[0].split(":")[1])
    except (ValueError, IndexError):
        return None, None, None
    kategori = parcalar[1] if len(parcalar) > 1 else None
    sahip_id = None
    for parca in parcalar[2:]:
        if parca.startswith("sahip:"):
            try:
                deger = int(parca.split(":")[1])
                sahip_id = deger if deger else None
            except (ValueError, IndexError):
                sahip_id = None
    return acan_id, kategori, sahip_id


def _sahip_yetkili(kullanici):
    """Bilet alabilecek yetkili: yonetici veya Kanallari Yonet izni olan."""
    return (kullanici.guild_permissions.administrator
            or kullanici.guild_permissions.manage_channels)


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
    embed.add_field(name="👤 Bakan", value="Henüz kimse almadı", inline=False)
    await kanal.send(embed=embed, view=TicketCloseView())
    return kanal, None


class TicketCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Bileti Al", emoji="✋", style=discord.ButtonStyle.success,
                       custom_id="ticket:al")
    async def al(self, interaction: discord.Interaction, button: discord.ui.Button):
        kanal = interaction.channel
        if not isinstance(kanal, discord.TextChannel):
            await interaction.response.send_message("Bu buton sadece bilet kanalinda calisir.", ephemeral=True)
            return
        acan_id, kategori, sahip_id = await _ticket_bilgi(kanal)
        if acan_id is None:
            await interaction.response.send_message("Bu kanal bir bilet kanali degil.", ephemeral=True)
            return
        # Bileti acan kisi kendisi sahiplenemez, ilk yazan yetkili alsin
        if interaction.user.id == acan_id:
            await interaction.response.send_message(
                "Bileti sen actigin icin sahiplenemezsin, yetkili birinin almasi lazim.",
                ephemeral=True)
            return
        if not _sahip_yetkili(interaction.user):
            await interaction.response.send_message(
                "Bileti sadece yetkili alabilir.", ephemeral=True)
            return
        if sahip_id is not None:
            if sahip_id == interaction.user.id:
                await interaction.response.send_message(
                    "Bu bilete zaten sen bakiyorsun.", ephemeral=True)
            else:
                sahip = kanal.guild.get_member(sahip_id)
                isim = sahip.mention if sahip else f"<@{sahip_id}>"
                await interaction.response.send_message(
                    f"Bu bilete zaten {isim} bakiyor.", ephemeral=True)
            return
        # Sahiplen: topic'e sahip id yaz, ilk mesajin embed'ini guncelle
        yeni_konu = f"ticket:{acan_id}|{kategori}|sahip:{interaction.user.id}"
        try:
            await kanal.edit(topic=yeni_konu, reason=f"Bilet sahiplenildi ({interaction.user})")
        except discord.HTTPException:
            pass
        embed = interaction.message.embeds[0] if interaction.message.embeds else None
        if embed is not None:
            if embed.fields:
                embed.set_field_at(0, name="👤 Bakan", value=interaction.user.mention, inline=False)
            else:
                embed.add_field(name="👤 Bakan", value=interaction.user.mention, inline=False)
            await interaction.response.edit_message(embed=embed, view=self)
        else:
            await interaction.response.send_message(
                f"{interaction.user.mention} bu bileti aldi.", ephemeral=True)
        await kanal.send(
            f"✅ Bu bilet {interaction.user.mention} tarafından alındı / bakılıyor.")

    @discord.ui.button(label="Bileti Kapat", emoji="🔒", style=discord.ButtonStyle.danger,
                       custom_id="ticket:kapat")
    async def kapat(self, interaction: discord.Interaction, button: discord.ui.Button):
        kanal = interaction.channel
        if not isinstance(kanal, discord.TextChannel):
            await interaction.response.send_message("Bu buton sadece bilet kanalinda calisir.", ephemeral=True)
            return
        # Sadece bileti acan veya yetkili kapatabilir
        acan_id, _kategori, _sahip_id = await _ticket_bilgi(kanal)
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

# --- Oyun kanallari (OYUN KANALLARI kategorisi) ---
# Kanallar isimle taninir, baska kanallardaki sohbet etkilenmez:
#   kelime-türetmece, sayı-saymaca, sayı-tahmin, boom
# Oyun durumu sadece bellekte tutulur (bot yeniden baslayinca sifirlanir).

def _tr_lower(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()

_TURKCE_HARF = re.compile(r"^[a-zçğıöşü]+$")

# kelime-türetmece: {"son_kelime": str, "kullanilan": set, "son_zaman": float, "skor": {user_id: int}}
_kelime = {"son_kelime": None, "kullanilan": set(), "son_zaman": 0.0, "skor": {}}
# sayı-saymaca: {"sonraki": int, "son_kisi": int|None, "skor": {}}
_sayma = {"sonraki": 1, "son_kisi": None, "skor": {}}
# sayı-tahmin: {"aktif": bool, "hedef": int, "deneme": int, "skor": {}, "baslatan": int|None}
_tahmin = {"aktif": False, "hedef": None, "deneme": 0, "skor": {}, "baslatan": None}
# boom: {"sonraki": int, "son_kisi": int|None, "skor": {}}
_boom = {"sonraki": 1, "son_kisi": None, "skor": {}}

KELIME_SURE_SN = 90  # son dogru kelimeden bu kadar sure gecerse zincir sifirlanir


def _skor_ekle(skor, user_id):
    skor[user_id] = skor.get(user_id, 0) + 1


def _skor_tablosu(ctx, skor, baslik):
    if not skor:
        return None
    sirali = sorted(skor.items(), key=lambda kv: kv[1], reverse=True)[:5]
    satirlar = []
    for i, (uid, puan) in enumerate(sirali, 1):
        uye = ctx.guild.get_member(uid) if ctx.guild else None
        isim = uye.display_name if uye else f"<@{uid}>"
        satirlar.append(f"{i}. {isim} - {puan} puan")
    return discord.Embed(title=baslik, description="\n".join(satirlar), color=discord.Color.gold())


async def _kelime_oyna(message):
    icerik = _tr_lower(message.content.strip())
    simdi = time.time()
    # 90 sn sessizlik: zincir koptu, sifirla
    if _kelime["son_kelime"] and simdi - _kelime["son_zaman"] > KELIME_SURE_SN:
        _kelime["son_kelime"] = None
        _kelime["kullanilan"] = set()
        await message.channel.send(
            "⏰ Süre doldu, zincir koptu! Yeni bir kelimeyle baştan başlayın.")
    if len(icerik) < 2 or not _TURKCE_HARF.match(icerik):
        await message.channel.send(
            f"{message.author.mention} geçerli bir kelime yaz (en az 2 harf, sadece harf).")
        return
    if _kelime["son_kelime"]:
        beklenen = _kelime["son_kelime"][-1]
        if icerik[0] != beklenen:
            await message.channel.send(
                f"{message.author.mention} yanlış! Kelime **{beklenen}** harfiyle başlamalıydı "
                f"(son kelime: **{_kelime['son_kelime']}**).")
            return
        if icerik in _kelime["kullanilan"]:
            await message.channel.send(
                f"{message.author.mention} **{icerik}** zaten kullanıldı, başka kelime bul!")
            return
    _kelime["son_kelime"] = icerik
    _kelime["kullanilan"].add(icerik)
    _kelime["son_zaman"] = simdi
    _skor_ekle(_kelime["skor"], message.author.id)
    await message.channel.send(
        f"✅ **{icerik}** kabul edildi! Sıradaki kelime **{icerik[-1]}** harfiyle başlamalı. "
        f"{message.author.mention} puanı: {_kelime['skor'][message.author.id]}")


async def _sayma_oyna(message):
    icerik = message.content.strip()
    if not re.fullmatch(r"-?\d+", icerik):
        return  # sayi olmayan sohbeti yoksay
    sayi = int(icerik)
    if message.author.id == _sayma["son_kisi"]:
        await message.channel.send(
            f"{message.author.mention} üst üste sayamazsın, sıradaki kişi saysın!")
        return
    if sayi != _sayma["sonraki"]:
        await message.channel.send(
            f"{message.author.mention} yanlış! Sıradaki sayı **{_sayma['sonraki']}** olmalıydı, "
            f"aynı sayıdan devam edin.")
        return
    _sayma["sonraki"] += 1
    _sayma["son_kisi"] = message.author.id
    _skor_ekle(_sayma["skor"], message.author.id)
    if _sayma["sonraki"] % 50 == 1:
        await message.channel.send(f"🎉 **{sayi}**! {sayi} sayısına ulaşıldı, devam!")


def _boom_beklenen(sayi):
    return "boom" if sayi % 7 == 0 or "7" in str(sayi) else str(sayi)


async def _boom_oyna(message):
    icerik = _tr_lower(message.content.strip())
    if message.author.id == _boom["son_kisi"]:
        await message.channel.send(
            f"{message.author.mention} üst üste yazamazsın, sıradaki kişi yazsın!")
        return
    beklenen = _boom_beklenen(_boom["sonraki"])
    if icerik != beklenen:
        dogru = f"**BOOM**" if beklenen == "boom" else f"**{beklenen}**"
        await message.channel.send(
            f"{message.author.mention} yanlış! {_boom['sonraki']} için {dogru} yazılmalıydı. "
            "💥 BOOM! Baştan başlıyoruz, sıradaki sayı **1**.")
        _boom["sonraki"] = 1
        _boom["son_kisi"] = None
        return
    _boom["sonraki"] += 1
    _boom["son_kisi"] = message.author.id
    _skor_ekle(_boom["skor"], message.author.id)


async def _tahmin_oyna(message):
    icerik = message.content.strip()
    if not re.fullmatch(r"-?\d+", icerik):
        return
    if not _tahmin["aktif"]:
        await message.channel.send(
            "Şu an aktif bir tahmin oyunu yok. Başlatmak için `!tahmin-baslat` yaz.")
        return
    sayi = int(icerik)
    if not 1 <= sayi <= 100:
        await message.channel.send(f"{message.author.mention} 1 ile 100 arasında bir sayı tahmin et.")
        return
    _tahmin["deneme"] += 1
    hedef = _tahmin["hedef"]
    if sayi == hedef:
        _skor_ekle(_tahmin["skor"], message.author.id)
        await message.channel.send(
            f"🎉 **{message.author.mention} doğru bildi!** Sayı **{hedef}** idi, "
            f"{_tahmin['deneme']} denemede bulundu. Yeni oyun için `!tahmin-baslat` yaz.")
        _tahmin["aktif"] = False
        _tahmin["hedef"] = None
        _tahmin["deneme"] = 0
        return
    fark = abs(sayi - hedef)
    if fark <= 5:
        ipucu = "🔥 Çok sıcak!"
    elif fark <= 10:
        ipucu = "🌡️ Sıcak!"
    elif fark <= 20:
        ipucu = "🙂 Ilık."
    else:
        ipucu = "🥶 Soğuk."
    yon = "yukarı" if sayi < hedef else "aşağı"
    await message.channel.send(f"{ipucu} Daha **{yon}** dene. ({sayi})")


@bot.event
async def on_message(message):
    if message.author.bot or message.guild is None:
        await bot.process_commands(message)
        return
    kanal_adi = message.channel.name or ""
    # Komutlar oyun mantigina girmeden islenir
    if message.content.startswith("!"):
        await bot.process_commands(message)
        return
    if kanal_adi == "kelime-türetmece":
        await _kelime_oyna(message)
    elif kanal_adi == "sayı-saymaca":
        await _sayma_oyna(message)
    elif kanal_adi == "sayı-tahmin":
        await _tahmin_oyna(message)
    elif kanal_adi == "boom":
        await _boom_oyna(message)
    await bot.process_commands(message)


@bot.command(name="oyunlar")
async def oyunlar(ctx):
    """Oyun kanallarinin kurallarini gosterir."""
    embed = discord.Embed(
        title="🎮 Oyun Kanalları",
        description=(
            "**kelime-türetmece:** Son harfle kelime zinciri kur. Kelime, önceki kelimenin "
            "son harfiyle başlamalı, tekrar edemez. 90 saniye içinde kelime gelmezse zincir kopar. "
            "Doğru kelime +1 puan.\n"
            "**sayı-saymaca:** Sırayla sayı say (1, 2, 3...). Yanlış sayı yazma, üst üste sayma. "
            "Doğru sayı +1 puan.\n"
            "**sayı-tahmin:** `!tahmin-baslat` ile bot 1-100 arası sayı tutar. Sayı yaz, "
            "sıcak/soğuk ipucu al. Bilen kazanır.\n"
            "**boom:** Sırayla sayı yaz, ama 7'nin katı veya 7 içeren sayıda sayı yerine **BOOM** yaz. "
            "Yanlış yazan zinciri bozar, 1'den başlanır. Doğru yazan +1 puan."
        ),
        color=discord.Color.blurple(),
    )
    await ctx.send(embed=embed)


@bot.command(name="oyun-skor")
async def oyun_skor(ctx):
    """Bulunulan kanalın oyun skor tablosunu gösterir."""
    kanal_adi = ctx.channel.name or ""
    harita = {
        "kelime-türetmece": (_kelime["skor"], "🔤 Kelime Türetmece Skorları"),
        "sayı-saymaca": (_sayma["skor"], "🔢 Sayı Saymaca Skorları"),
        "sayı-tahmin": (_tahmin["skor"], "🎯 Sayı Tahmin Skorları"),
        "boom": (_boom["skor"], "💥 BOOM Skorları"),
    }
    if kanal_adi not in harita:
        await ctx.send("Bu komut sadece oyun kanallarında çalışır. Kurallar için `!oyunlar` yaz.")
        return
    skor, baslik = harita[kanal_adi]
    embed = _skor_tablosu(ctx, skor, baslik)
    if embed is None:
        await ctx.send("Henüz skor yok, oyuna başla!")
    else:
        await ctx.send(embed=embed)


@bot.command(name="tahmin-baslat")
async def tahmin_baslat(ctx):
    """sayı-tahmin kanalında yeni oyun başlatır (1-100 arası sayı tutar)."""
    if ctx.channel.name != "sayı-tahmin":
        await ctx.send("Bu komut sadece #sayı-tahmin kanalında çalışır.")
        return
    if _tahmin["aktif"]:
        await ctx.send("Zaten devam eden bir oyun var, önce onu bitir!")
        return
    _tahmin["aktif"] = True
    _tahmin["hedef"] = random.randint(1, 100)
    _tahmin["deneme"] = 0
    _tahmin["baslatan"] = ctx.author.id
    await ctx.send("🎯 1 ile 100 arasında bir sayı tuttum! Tahminleri yazın, sıcak/soğuk ipucu veririm.")


@bot.command(name="tahmin-bitir")
@commands.has_permissions(administrator=True)
async def tahmin_bitir(ctx):
    if not _tahmin["aktif"]:
        await ctx.send("Zaten aktif bir oyun yok.")
        return
    hedef = _tahmin["hedef"]
    _tahmin["aktif"] = False
    _tahmin["hedef"] = None
    await ctx.send(f"Oyun bitirildi. Tutulan sayı **{hedef}** idi.")


@bot.command(name="kelime-sifirla")
@commands.has_permissions(administrator=True)
async def kelime_sifirla(ctx):
    _kelime["son_kelime"] = None
    _kelime["kullanilan"] = set()
    _kelime["son_zaman"] = 0.0
    await ctx.send("🔤 Kelime zinciri sıfırlandı, yeni kelimeyle başlayabilirsiniz.")


@bot.command(name="sayma-sifirla")
@commands.has_permissions(administrator=True)
async def sayma_sifirla(ctx):
    _sayma["sonraki"] = 1
    _sayma["son_kisi"] = None
    await ctx.send("🔢 Sayı saymaca sıfırlandı, 1'den başlayın.")


@bot.command(name="boom-sifirla")
@commands.has_permissions(administrator=True)
async def boom_sifirla(ctx):
    _boom["sonraki"] = 1
    _boom["son_kisi"] = None
    await ctx.send("💥 BOOM sıfırlandı, 1'den başlayın.")


bot.run(os.environ["DISCORD_TOKEN"])
