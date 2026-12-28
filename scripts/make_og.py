#!/usr/bin/env python3
"""SmartPick OG 공유 이미지(1200×630 PNG) 생성기.

- assets/og-default.png          : 사이트 기본 공유 이미지
- assets/og/<slug>.png           : 글별 공유 이미지 (data/specs/<slug>.json 기준)

사용법:
    python3 scripts/make_og.py
    python3 scripts/make_og.py 43inch-tv-under-200k   # 특정 글만 다시 만들기
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1200, 630

FONT_BOLD_CANDIDATES = [
    "/workspace/assets_fonts/NanumGothic-Bold.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
]
FONT_REG_CANDIDATES = [
    "/workspace/assets_fonts/NanumGothic-Regular.ttf",
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
]


def pick_font(paths, size):
    for p in paths:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    raise SystemExit("[오류] 한글 폰트를 찾지 못했습니다.")


def gradient_bg() -> Image.Image:
    """왼쪽 위 짙은 남색 → 오른쪽 아래 파랑·하늘색 대각선 그라데이션."""
    c1 = (17, 40, 110)    # #11286e
    c2 = (29, 78, 216)    # #1d4ed8
    c3 = (14, 165, 233)   # #0ea5e9
    img = Image.new("RGB", (W, H), c1)
    px = img.load()
    for y in range(H):
        for x in range(0, W, 2):
            t = (x / W * 0.72 + y / H * 0.28)
            if t < 0.55:
                k = t / 0.55
                col = tuple(int(c1[i] + (c2[i] - c1[i]) * k) for i in range(3))
            else:
                k = (t - 0.55) / 0.45
                col = tuple(int(c2[i] + (c3[i] - c2[i]) * k) for i in range(3))
            px[x, y] = col
            if x + 1 < W:
                px[x + 1, y] = col
    return img


def decorate(img: Image.Image) -> Image.Image:
    """반투명 원 장식 + 체크 배지를 RGBA 로 합성."""
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.ellipse((820, -240, 1420, 360), fill=(255, 255, 255, 26))
    d.ellipse((960, 380, 1520, 940), fill=(255, 255, 255, 18))
    d.ellipse((-180, 470, 320, 970), fill=(255, 255, 255, 14))
    d.rounded_rectangle((72, 64, 140, 132), radius=18, fill=(255, 255, 255, 245))
    d.line([(90, 100), (101, 111), (123, 85)], fill=(29, 78, 216, 255), width=8, joint="curve")
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    """공백 단위로 줄바꿈하고, 한 단어가 폭을 넘으면 글자 단위로 나눈다."""
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split(" "):
            test = (cur + " " + word).strip()
            if draw.textlength(test, font=font) <= max_width:
                cur = test
                continue
            if cur:
                lines.append(cur)
            if draw.textlength(word, font=font) <= max_width:
                cur = word
            else:
                part = ""
                for ch in word:
                    if draw.textlength(part + ch, font=font) <= max_width:
                        part += ch
                    else:
                        lines.append(part)
                        part = ch
                cur = part
        lines.append(cur)
    return lines


def fit_wrap(draw, text, font_paths, start_size, max_width, max_lines):
    size = start_size
    while size >= 32:
        font = pick_font(font_paths, size)
        lines = wrap(draw, text, font, max_width)
        if len(lines) <= max_lines:
            return font, lines
        size -= 4
    font = pick_font(font_paths, 32)
    return font, wrap(draw, text, font, max_width)[:max_lines]


def make_default(site: dict, out: Path) -> None:
    img = decorate(gradient_bg())
    d = ImageDraw.Draw(img)
    f_brand = pick_font(FONT_BOLD_CANDIDATES, 34)
    f_kick = pick_font(FONT_BOLD_CANDIDATES, 27)
    f_small = pick_font(FONT_REG_CANDIDATES, 25)
    f_head, head_lines = fit_wrap(d, "가격표가 아니라,\n실제 스펙으로 고릅니다.", FONT_BOLD_CANDIDATES, 76, 1020, 2)

    d.text((160, 78), "가성비 팩트체크 · SmartPick", font=f_brand, fill=(255, 255, 255))
    d.text((72, 190), "가성비 가전·생활용품 실측 비교 허브", font=f_kick, fill=(191, 219, 254))

    y = 254
    lh = int(f_head.size * 1.28)
    for line in head_lines:
        d.text((72, y), line, font=f_head, fill=(255, 255, 255))
        y += lh

    d.line([(72, 520), (1128, 520)], fill=(207, 224, 255), width=2)
    d.text((72, 546), "kimusongjun-sketch.github.io  ·  가격 기준일과 스펙을 명시한 비교 글", font=f_small, fill=(219, 234, 254))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "PNG", optimize=True)


def make_post(site: dict, spec: dict, out: Path) -> None:
    img = decorate(gradient_bg())
    d = ImageDraw.Draw(img)

    f_brand = pick_font(FONT_BOLD_CANDIDATES, 30)
    f_cat = pick_font(FONT_BOLD_CANDIDATES, 26)
    f_small = pick_font(FONT_REG_CANDIDATES, 24)

    # 카테고리 칩 (반투명 배경은 RGBA 레이어로 합성)
    cat = spec.get("category", "비교")
    chip_txt = f"{cat}  ·  가격 기준 {spec.get('price_basis_date', spec['published_at'])}"
    cw = int(d.textlength(chip_txt, font=f_cat))
    chip = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cd = ImageDraw.Draw(chip)
    cd.rounded_rectangle((72, 148, 72 + cw + 48, 204), radius=28,
                         fill=(255, 255, 255, 36), outline=(255, 255, 255, 170), width=2)
    img = Image.alpha_composite(img.convert("RGBA"), chip).convert("RGB")
    d = ImageDraw.Draw(img)

    d.text((160, 78), "가성비 팩트체크 · SmartPick", font=f_brand, fill=(255, 255, 255))
    d.text((98, 158), chip_txt, font=f_cat, fill=(255, 255, 255))

    # 제목은 2줄 안에 들어오도록 줄인다 — 3줄이면 y=436의 추천 한 줄과 겹친다
    f_head, head_lines = fit_wrap(d, spec["title"], FONT_BOLD_CANDIDATES, 64, 1040, 2)
    y = 238
    lh = int(f_head.size * 1.28)
    for line in head_lines:
        d.text((72, y), line, font=f_head, fill=(255, 255, 255))
        y += lh

    picks = spec.get("picks", [])
    if picks:
        p = picks[0]
        line = f"{p.get('badge', '추천')}  {p['name']}  {p['price']}"
        f_pick = pick_font(FONT_BOLD_CANDIDATES, 30)
        d.text((72, 436), line[:46], font=f_pick, fill=(253, 230, 138))

    d.line([(72, 520), (1128, 520)], fill=(207, 224, 255), width=2)
    d.text((72, 546), "kimusongjun-sketch.github.io  ·  배송비 포함 총액 기준 비교", font=f_small, fill=(219, 234, 254))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "PNG", optimize=True)


def main() -> None:
    site = json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))
    only = sys.argv[1] if len(sys.argv) > 1 else None

    if not only or only == "default":
        make_default(site, ROOT / "assets" / "og-default.png")
        print("✔ assets/og-default.png")

    specs_dir = ROOT / "data" / "specs"
    for spec_path in sorted(specs_dir.glob("*.json")):
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        slug = spec.get("slug")
        if not slug or (only and only not in ("default", slug)):
            continue
        make_post(site, spec, ROOT / "assets" / "og" / f"{slug}.png")
        print(f"✔ assets/og/{slug}.png")


if __name__ == "__main__":
    main()
