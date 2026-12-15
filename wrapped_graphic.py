"""In-memory portrait. Only owner-facing fields enter the compositor."""
from io import BytesIO
from pathlib import Path
import re
import unicodedata

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pcl_ratings import rank_for_rating

FONTS = Path(__file__).parent / "assets" / "wrapped"
WHITE = "#F2F8FF"
MUTED = "#A9BDCE"
INK = "#081327"
PANEL = "#122039"
PALETTE = {"Iron": "#A7C1D5", "Bronze": "#F0AD80", "Silver": "#CAE4EA", "Gold": "#FFCF66",
           "Platinum": "#68E1EF", "Emerald": "#43EFB4", "Diamond": "#84BAFF",
           "Master": "#D4A2FF", "Grandmaster": "#FF8C97", "Challenger": "#F7D985"}


def safe(value):
    text = " ".join(str(value).split())[:100]
    text = re.sub(r"https?://\S+|\d{15,}", "", text, flags=re.I)
    return "".join(c for c in text if not unicodedata.category(c).startswith("C")).strip()


def avatar_image(raw):
    if raw:
        try:
            with Image.open(BytesIO(raw)) as source:
                if max(source.size) <= 1024:
                    return ImageOps.fit(source.convert("RGB"), (152, 152), Image.Resampling.LANCZOS)
        except (OSError, ValueError, Image.DecompressionBombError):
            pass


def poster(d, display_name, avatar=None):
    rank = rank_for_rating(d["rating"])
    accent = PALETTE.get(rank.split()[0], "#61F3DB")
    image = Image.new("RGB", (1080, 1920), INK)
    pen = ImageDraw.Draw(image)

    def text(x, y, value, size=30, color=WHITE, width=920, bold=True, anchor="la"):
        value = safe(value)
        path = FONTS / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
        while True:
            font = ImageFont.truetype(str(path), size)
            if font.getlength(value) <= width or size <= 22:
                break
            size -= 2
        if font.getlength(value) > width:
            while value and font.getlength(value + "…") > width:
                value = value[:-1]
            value += "…"
        pen.text((x, y), value, font=font, fill=color, anchor=anchor)

    def label(x, y, value):
        text(x, y, value.upper(), 26, MUTED)

    # Offset rings and a cutout crest form an original PCL masthead.
    for i in range(13):
        r = 110 + i * 29
        pen.ellipse((915-r, 112-r, 915+r, 112+r), outline="#17334C", width=3)
    for i in range(3):
        x = 64 + i*23
        pen.polygon([(x, 103), (x+14, 103), (x+35, 59), (x+21, 59)], accent)
    text(160, 54, "PCL", 46)
    text(1008, 68, "PRIM CUSTOMS LEAGUE", 24, accent, anchor="ra")
    text(56, 136, "WRAPPED", 150, WHITE, 968)
    text(70, 317, d["season"].upper(), 34, accent, 918)
    pen.rounded_rectangle((62, 410, 1018, 838), radius=46, fill=PANEL)
    pen.ellipse((102, 448, 270, 616), outline=accent, width=4)
    face = avatar_image(avatar)
    if face:
        mask = Image.new("L", (152, 152))
        ImageDraw.Draw(mask).ellipse((0, 0, 151, 151), 255)
        image.paste(face, (110, 456), mask)
    else:
        text(186, 532, "PCL", 48, accent, anchor="mm")
    text(305, 463, display_name or "PCL player", 62, WHITE, 650)
    text(307, 549, rank.upper(), 32, accent)
    label(110, 656, "Final rating")
    text(102, 691, f"{d['rating']:,}", 98, WHITE, 404)
    if d["earned"] is not None:
        label(565, 656, "Earned change")
        text(558, 691, f"{d['earned']:+,}", 98, accent, 410)
    for x, title, value in ((70, "Games", d["games"]), (340, "Record", f"{d['wins']}–{d['losses']}"),
                            (735, "Win rate", f"{d['wins']/d['games']:.1%}")):
        label(x, 905, title)
        text(x-2, 948, value, 66, WHITE, 275 if x != 340 else 344)
    pen.line((70, 1070, 1010, 1070), fill="#334961", width=2)
    series = d["series"]
    if len(series) > 1:
        label(70, 1122, "Rating journey")
        text(1010, 1120, f"PEAK   {max(series):,}", 28, accent, anchor="ra")
        low, span = min(series), max(series)-min(series)
        for y in (1210, 1300, 1390):
            pen.line((80, y, 1000, y), fill="#223950", width=2)
        points = [(83 + round(i*911/(len(series)-1)), 1390-round((value-low)*180/span) if span else 1300)
                  for i, value in enumerate(series)]
        pen.line(points, fill=accent, width=8, joint="curve")
        for x, y in (points[0], points[-1]):
            pen.ellipse((x-11, y-11, x+11, y+11), fill=WHITE)
        text(70, 1420, f"START   {series[0]:,}", 24, MUTED)
        text(540, 1420, f"NET   {series[-1]-series[0]:+,}", 24, accent, anchor="ma")
        text(1010, 1420, f"FINISH   {series[-1]:,}", 24, MUTED, anchor="ra")
    else:
        label(70, 1140, "Season record")
        wins = d["wins"] / d["games"]
        pen.rounded_rectangle((70, 1230, 1010, 1268), 19, fill="#344764")
        if wins:
            pen.rounded_rectangle((70, 1230, 70+round(940*wins), 1268), 19, fill=accent)
        text(70, 1314, f"{d['wins']} WINS", 42, accent)
        text(1010, 1314, f"{d['losses']} LOSSES", 42, WHITE, anchor="ra")
    if not (d.get("main") or d["places"] or d["titles"]):
        label(70, 1508, "Final lane ratings")
        for n, role in enumerate(("TOP", "JUNGLE", "MID", "ADC", "SUPPORT")):
            x = 70+n*192
            pen.rounded_rectangle((x, 1576, x+168, 1760), 20, fill=PANEL)
            text(x+84, 1619, role, 23, MUTED, 153, anchor="ma")
            text(x+84, 1667, f"{d['scores'][n+1]:,}", 38, WHITE, 146, anchor="ma")
    if d.get("main"):
        label(70, 1510, "Most played")
        text(70, 1555, d["main"], 46, WHITE, 440)
    if d["places"]:
        label(560, 1510, "League finish")
        text(560, 1555, f"#{d['places'][1]} / {d['places'][0]}", 46, WHITE, 440)
    if d["titles"]:
        label(70, 1650, "Season titles")
        for n, title in enumerate(d["titles"][:10]):
            title = title[title.find("The "):] if "The " in title else title
            text(70+(n%3)*314, 1696+(n//3)*35, title, 27, accent, 302)
    pen.line((70, 1852, 1010, 1852), fill=accent, width=4)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
