"""연습용 앱 화면에 쓰는 그림을 만든다. 아바타 레이어와 아이템을 입은 모습, 둥근 상자 그림이다.

    python unity-shop/art/make_app_art.py

모든 아바타 레이어는 같은 크기(400x640)라서 같은 자리에 겹치기만 하면 된다.
회사 그림은 쓰지 않고 단순한 도형으로 직접 그린다.
"""

from pathlib import Path

from PIL import Image, ImageDraw

assets = Path(__file__).resolve().parents[1] / "Assets"
size = (400, 640)
scale = 4  # 크게 그린 뒤 줄여 테두리를 부드럽게 한다.

skin, cheek, eye = "#FFE1CC", "#FFB3B3", "#3B2F4A"
hair = "#7A5240"


def canvas():
    return Image.new("RGBA", (size[0] * scale, size[1] * scale), (0, 0, 0, 0))


def pen(image):
    draw = ImageDraw.Draw(image)

    def s(*values):
        return [v * scale for v in values]

    return draw, s


def save(image, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    image.resize(size, Image.LANCZOS).save(path)


def body():
    image = canvas()
    d, s = pen(image)
    d.rectangle(s(186, 290, 214, 330), fill=skin)                    # 목
    d.rounded_rectangle(s(120, 322, 148, 452), 14 * scale, fill=skin)  # 왼팔
    d.rounded_rectangle(s(252, 322, 280, 452), 14 * scale, fill=skin)  # 오른팔
    d.rounded_rectangle(s(148, 318, 252, 480), 24 * scale, fill=skin)  # 몸통
    d.rounded_rectangle(s(164, 460, 194, 600), 14 * scale, fill=skin)  # 다리
    d.rounded_rectangle(s(206, 460, 236, 600), 14 * scale, fill=skin)
    d.ellipse(s(82, 70, 318, 300), fill=skin)                         # 머리
    return image


def face():
    image = canvas()
    d, s = pen(image)
    d.ellipse(s(140, 186, 168, 222), fill=eye)
    d.ellipse(s(232, 186, 260, 222), fill=eye)
    d.ellipse(s(148, 192, 158, 202), fill="white")
    d.ellipse(s(240, 192, 250, 202), fill="white")
    d.ellipse(s(118, 228, 150, 246), fill=cheek)
    d.ellipse(s(250, 228, 282, 246), fill=cheek)
    d.arc(s(184, 236, 216, 258), 20, 160, fill="#D9667A", width=4 * scale)
    return image


def hair_back():
    image = canvas()
    d, s = pen(image)
    d.ellipse(s(70, 58, 330, 300), fill=hair)
    d.rounded_rectangle(s(74, 170, 130, 330), 26 * scale, fill=hair)
    d.rounded_rectangle(s(270, 170, 326, 330), 26 * scale, fill=hair)
    return image


def hair_front():
    image = canvas()
    d, s = pen(image)
    d.chord(s(78, 60, 322, 250), 180, 360, fill=hair)
    d.pieslice(s(110, 110, 210, 200), 180, 270, fill=hair)
    return image


def top(color, trim):
    image = canvas()
    d, s = pen(image)
    d.rounded_rectangle(s(116, 318, 152, 380), 14 * scale, fill=color)
    d.rounded_rectangle(s(248, 318, 284, 380), 14 * scale, fill=color)
    d.rounded_rectangle(s(144, 316, 256, 450), 22 * scale, fill=color)
    d.chord(s(176, 300, 224, 340), 0, 180, fill=trim)
    return image


def bottom(color):
    image = canvas()
    d, s = pen(image)
    d.rounded_rectangle(s(150, 430, 250, 510), 14 * scale, fill=color)
    d.rectangle(s(198, 470, 202, 510), fill="#46557F")
    return image


def shoes(color, accent):
    image = canvas()
    d, s = pen(image)
    for left in (156, 204):
        d.rounded_rectangle(s(left, 584, left + 42, 616), 14 * scale, fill=color)
        d.ellipse(s(left + 24, 588, left + 38, 600), fill=accent)
    return image


def dress():
    image = canvas()
    d, s = pen(image)
    d.line(s(166, 300, 172, 330), fill="#7ED6C2", width=8 * scale)
    d.line(s(234, 300, 228, 330), fill="#7ED6C2", width=8 * scale)
    d.rounded_rectangle(s(150, 324, 250, 410), 12 * scale, fill="#7ED6C2")
    d.polygon(s(150, 400, 250, 400, 288, 540, 112, 540), fill="#7ED6C2")
    d.rounded_rectangle(s(146, 396, 254, 414), 8 * scale, fill="#4BB39A")
    d.ellipse(s(193, 346, 207, 360), fill="#F2FFFB")
    return image


def hat(color):
    image = canvas()
    d, s = pen(image)
    d.ellipse(s(60, 96, 340, 142), fill="#2E2456")
    d.polygon(s(200, 0, 262, 120, 138, 120), fill=color)
    d.polygon(s(150, 98, 250, 98, 258, 116, 142, 116), fill="#6C5BD4")
    d.ellipse(s(192, 100, 208, 114), fill="#E6F0FF")
    return image


def glasses():
    image = canvas()
    d, s = pen(image)
    for left in (128, 220):
        d.ellipse(s(left, 178, left + 52, 230), outline="#7DB9E8", width=7 * scale,
                  fill=(230, 244, 255, 110))
    d.line(s(180, 200, 220, 200), fill="#7DB9E8", width=6 * scale)
    d.line(s(128, 196, 100, 184), fill="#7DB9E8", width=6 * scale)
    d.line(s(272, 196, 300, 184), fill="#7DB9E8", width=6 * scale)
    return image


def ribbon():
    image = canvas()
    d, s = pen(image)
    d.ellipse(s(250, 66, 296, 108), fill="#FFA3B8")
    d.ellipse(s(300, 66, 346, 108), fill="#FFA3B8")
    d.polygon(s(290, 92, 280, 140, 300, 132), fill="#E8738E")
    d.polygon(s(306, 92, 318, 140, 300, 132), fill="#E8738E")
    d.ellipse(s(284, 74, 312, 102), fill="#E8738E")
    return image


def bag():
    image = canvas()
    d, s = pen(image)
    d.arc(s(276, 404, 316, 452), 180, 360, fill="#E38D62", width=6 * scale)
    d.rounded_rectangle(s(262, 428, 330, 492), 10 * scale, fill="#FFB78C")
    d.rectangle(s(262, 428, 330, 446), fill="#E38D62")
    d.ellipse(s(289, 440, 303, 454), fill="#FFE3D3")
    return image


def round_box():
    """9분할로 늘려 쓰는 둥근 흰 상자다. 테두리 24px은 늘어나지 않는다."""
    image = Image.new("RGBA", (64 * scale, 64 * scale), (0, 0, 0, 0))
    ImageDraw.Draw(image).rounded_rectangle((0, 0, 64 * scale - 1, 64 * scale - 1), 22 * scale, fill="white")
    image.resize((64, 64), Image.LANCZOS).save(assets / "App" / "UI" / "round.png")


def main():
    avatar = assets / "App" / "Avatar"
    save(hair_back(), avatar / "hair-back.png")
    save(body(), avatar / "body.png")
    save(face(), avatar / "face.png")
    save(bottom("#5B6C9E"), avatar / "bottom-basic.png")
    save(top("#F7C9D4", "#F3A9BC"), avatar / "top-basic.png")
    save(shoes("#C9C6D9", "#FFFFFF"), avatar / "shoes-basic.png")
    save(hair_front(), avatar / "hair-front.png")
    items = assets / "Items"
    save(dress(), items / "mint-dress" / "mint-dress-worn.png")
    save(shoes("#B7A7E6", "#F1ECFF"), items / "lavender-shoes" / "lavender-shoes-worn.png")
    save(bag(), items / "peach-bag" / "peach-bag-worn.png")
    save(glasses(), items / "sky-glasses" / "sky-glasses-worn.png")
    save(ribbon(), items / "strawberry-ribbon" / "strawberry-ribbon-worn.png")
    save(hat("#3A2D6B"), items / "moonlight-hat" / "moonlight-hat-worn-v2.png")
    save(hat("#FF5A36"), items / "moonlight-hat" / "moonlight-hat-worn-v3.png")
    (assets / "App" / "UI").mkdir(parents=True, exist_ok=True)
    round_box()


if __name__ == "__main__":
    main()
