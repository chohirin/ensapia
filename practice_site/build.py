"""연습용 공지 사이트를 만든다. 공지는 그림으로만 싣고 글로 된 아이템 정보는 내보내지 않는다.

    python practice_site/build.py            # practice_site/public 에 사이트를 쓴다

실제 공지처럼 이미지 안에 이름, 등급, 가격을 그려 넣는다. 에이전트는 이 그림을 AI로 읽어야 한다.
목록 형식은 공개 워드프레스 API(wp-json/wp/v2/posts)의 필드 이름을 따른다.
"""

import json
from html import escape
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

root = Path(__file__).resolve().parent
items_dir = root.parent / "unity-shop" / "Assets" / "Items"
out = root / "public"
fonts = Path("C:/Windows/Fonts")


def font(size, bold=True):
    for name in (("malgunbd.ttf", "NanumGothicBold.ttf") if bold else ("malgun.ttf", "NanumGothic.ttf")):
        for folder in (fonts, Path("/usr/share/fonts/truetype/nanum")):
            if (folder / name).exists():
                return ImageFont.truetype(str(folder / name), size)
    raise SystemExit("한글 글꼴을 찾을 수 없습니다.")


def gradient(size, top, bottom):
    image = Image.new("RGB", size, top)
    a, b = Image.new("RGB", size, top), Image.new("RGB", size, bottom)
    mask = Image.linear_gradient("L").resize(size)
    return Image.composite(b, a, mask)


def picture(path, size):
    with Image.open(items_dir / path) as image:
        return image.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)


def centered(draw, y, text, size, fill, width, stroke=0, stroke_fill=None):
    face = font(size)
    w = draw.textlength(text, font=face)
    draw.text(((width - w) / 2, y), text, font=face, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)


def banner(notice):
    width, height = 1300, 360
    image = gradient((width, height), *notice["theme"])
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 12, width - 12, height - 12), 36, outline="white", width=8)
    for i, item in enumerate(notice["items"][:3]):
        image.paste(art := picture(item["picture"], 180), (50 + i * 190, 90), art)
    draw.text((640, 70), notice["category"], font=font(40), fill="#FFE27A")
    draw.text((640, 130), notice["headline"], font=font(84), fill="white", stroke_width=4, stroke_fill="#00000055")
    draw.text((644, 250), notice["subline"], font=font(34, False), fill="white")
    return image


def detail(notice):
    width = 1100
    rows = notice["items"]
    height = 560 + len(rows) * 330 + 160
    image = gradient((width, height), notice["theme"][1], "#FFFFFF")
    draw = ImageDraw.Draw(image)
    centered(draw, 60, notice["category"], 44, "#FFE27A", width, 3, notice["theme"][0])
    centered(draw, 130, notice["headline"], 100, "white", width, 6, notice["theme"][0])
    centered(draw, 270, "판매 기간", 40, notice["theme"][0], width)
    centered(draw, 330, notice["subline"], 46, notice["theme"][0], width)
    y = 450
    for item in rows:
        draw.rounded_rectangle((60, y, width - 60, y + 300), 40, fill="white", outline=notice["theme"][0], width=5)
        image.paste(art := picture(item["picture"], 240), (90, y + 30), art)
        draw.text((360, y + 40), item["name"], font=font(64), fill=notice["theme"][0])
        draw.rounded_rectangle((360, y + 130, 360 + 40 + 34 * len(item["rarity"]), y + 190), 30, fill="#FF8FB1")
        draw.text((380, y + 135), item["rarity"], font=font(38), fill="white")
        draw.text((360, y + 200), f"{item['price']} 해피", font=font(52), fill="#E2557D")
        y += 330
    centered(draw, y + 40, "※ 연습용 공지입니다. 실제 게임과 관계없습니다.", 32, "#7A6F9B", width)
    return image


def page(site, notices):
    cards = "".join(f"""
      <a class="card" href="#n{n['id']}" onclick="show({n['id']})">
        <img src="{escape(n['banner'])}" alt="">
        <strong>{escape(n['title'])}</strong>
        <span class="tag">{escape(n['category'])}</span><time>{escape(n['date'][:16].replace('T', ' '))}</time>
      </a>
      <div class="detail" id="n{n['id']}"><img src="{escape(n['image'])}" alt="{escape(n['title'])}"></div>""" for n in notices)
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(site)}</title>
<style>
body{{margin:0;background:#4B4566;font-family:sans-serif}}
main{{max-width:520px;margin:24px auto;background:#fff;border-radius:28px;overflow:hidden}}
header{{background:#B793F2;color:#fff;text-align:center;padding:18px;font-size:22px}}
.tabs{{background:#E6D9FF;padding:10px;text-align:center}}.tabs b{{background:#B793F2;color:#fff;padding:6px 40px;border-radius:20px}}
.card{{display:block;padding:16px 20px;border-bottom:12px solid #F1F0F5;color:#222;text-decoration:none}}
.card img{{width:100%;border-radius:14px}}.card strong{{display:block;margin:10px 0 8px;font-size:18px}}
.tag{{background:#2BB5C8;color:#fff;padding:3px 14px;border-radius:4px;font-size:14px}}time{{float:right;color:#999;font-size:14px}}
.detail{{display:none}}.detail:target{{display:block}}.detail img{{width:100%}}
footer{{text-align:center;color:#ddd;font-size:12px;padding:12px}}
</style></head><body><main><header>공지사항</header><div class="tabs"><b>최신정보</b></div>{cards}</main>
<footer>해커톤 시연용 연습 사이트입니다. 실제 서비스와 관계없습니다.</footer>
<script>function show(){{}}</script></body></html>"""


def build():
    source = json.loads((root / "notices.json").read_text(encoding="utf-8"))
    # OneDrive가 폴더를 잡고 있으면 지우기가 막힌다. 지우지 않고 덮어쓴다.
    (out / "images").mkdir(parents=True, exist_ok=True)
    posts, listed = [], []
    for notice in source["notices"]:
        name = f"notice-{notice['id']}"
        banner(notice).save(out / "images" / f"{name}-banner.png", optimize=True)
        detail(notice).save(out / "images" / f"{name}.png", optimize=True)
        entry = dict(id=notice["id"], date=notice["date"], category=notice["category"], title=notice["title"],
                     banner=f"images/{name}-banner.png", image=f"images/{name}.png")
        listed.append(entry)
        # 실제 공지처럼 본문에는 그림만 있다. 아이템 정보는 글로 싣지 않는다.
        posts.append({"id": notice["id"], "date": notice["date"], "modified": notice["date"],
                      "title": {"rendered": notice["title"]},
                      "categories": [notice["category"]],
                      "content": {"rendered": f'<p><img src="{entry["image"]}" alt=""></p>'},
                      "banner": entry["banner"], "image": entry["image"]})
    (out / "wp-json" / "wp" / "v2").mkdir(parents=True, exist_ok=True)
    data = json.dumps(posts, ensure_ascii=False, indent=1)
    (out / "wp-json" / "wp" / "v2" / "posts.json").write_text(data, encoding="utf-8")
    (out / "posts.json").write_text(data, encoding="utf-8")
    (out / "index.html").write_text(page(source["site_title"], listed), encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    print(f"공지 {len(posts)}건 · {out}")


if __name__ == "__main__":
    build()
