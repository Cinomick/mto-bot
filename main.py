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
            await ctx.send("Bot kaynak sunucuda uye degil, o sunucuyu okuyamiyor. Once botu kaynak sunucuya ekle.")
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
