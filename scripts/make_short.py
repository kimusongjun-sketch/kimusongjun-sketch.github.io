#!/usr/bin/env python3
"""SmartPick 15초 세로 쇼츠·릴스(1080×1920, 9:16, 30fps) 생성기.

완전 무료 파이프라인: edge_tts(음성 합성) + Pillow(프레임 드로잉) + FFmpeg(H.264/AAC 인코딩).
유료 API·크레딧은 전혀 쓰지 않는다.

사용법
------
    # 기본: data/specs/<slug>.json 으로 대본을 자동 생성해 렌더링
    python3 scripts/make_short.py bluetooth-earphones-under-50k

    # 출력 경로·검수 프레임(초) 지정
    python3 scripts/make_short.py bluetooth-earphones-under-50k \
        --out ../downloads/smartpick-earphones-short.mp4 \
        --preview ../downloads/smartpick-earphones-short-preview.png \
        --frames 1,5,10,14 --dump-dir ../tmp/smartpick_short/bluetooth-earphones-under-50k

    # 제품 일러스트(흰 배경 PNG) 합성 경로를 직접 지정 (대본 JSON의 illustration 설정을 덮어씀)
    python3 scripts/make_short.py bluetooth-earphones-under-50k --illustration assets/earbuds-3d.png

일러스트 합성 (선택)
--------------------
`scripts/shorts/<slug>.json` 의 `illustration` 에 이미지 경로와 컷별 배치를 적으면
1컷(후킹) 우측 상단 원형 배지와 2컷(추천 1위) 흰 카드 우측에 제품 일러스트를 합성한다.
순백색 배경은 가장자리 플러드필로 투명(alpha) 처리하고 경계를 부드럽게 페더링하며,
합성 박스도 레이아웃 로그에 기록해 글자와 겹치면 자동으로 경고한다.
`--illustration PATH` 로 경로만 덮어쓸 수 있고 `--no-illustration` 으로 끌 수 있다.

동작
----
1. `data/specs/<slug>.json` 에서 제품명·가격·특징을 읽는다.
2. `scripts/shorts/<slug>.json` 이 있으면 그 문구·내레이션으로 기본 대본을 덮어쓴다(딥 머지).
   없으면 spec 데이터만으로 4컷 대본을 자동 생성한다(뼈대용). 15~18초에 맞춘 또렷한
   내레이션·카피는 새 글마다 `scripts/shorts/<slug>.json` 로 다듬는 것을 권장한다.
3. 컷별로 edge_tts 음성을 만들고(해시 캐시), 앞뒤 무음 제거 + 긴 쉼 축소로 길이를 다듬는다.
   컷 전환 시점은 이 실제 오디오 길이에서 계산한다(초 단위 샘플 정렬).
4. Pillow 로 1080×1920 프레임을 그려 FFmpeg stdin 으로 흘려보내고,
   같은 타임라인의 오디오와 함께 MP4(H.264 + AAC, 30fps, faststart)로 인코딩한다.
5. 유튜브·인스타 업로드는 하지 않는다. `--frames` 로 뽑은 검수 프레임과 미리보기 PNG를 확인한다.

컷 구성(4컷 고정)
------------------
1) hook    — 후킹: 예산·품목 + "뭘 사야 후회 없을까?" + "배송비 포함 TOP N" 배지 (+ 우측 상단 제품 배지)
2) pick    — 추천 1위 카드: 모델명·가격·스펙 타일 3개·2위 대비 차액 배너
3) compare — 나머지 3종 카드 3장: 태그·모델명·가격·한 줄 스펙
4) cta     — 프로필 링크(SmartPick)·계정 핸들·가격 기준 고지

안전 영역
---------
모든 핵심 텍스트/카드는 y ∈ [150, 1600] 안에 들어간다(상단 150px·하단 320px 여백 확보).
렌더링 후 레이아웃 로그로 자동 검증해 위반이 있으면 경고한다.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import time
import wave
from bisect import bisect_right
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:  # 무료 TTS 라이브러리 (pip install edge-tts)
    import edge_tts
except ImportError:  # pragma: no cover
    edge_tts = None

# --------------------------------------------------------------------------- #
# 기본 상수
# --------------------------------------------------------------------------- #
W, H = 1080, 1920
FPS = 30
SAFE_TOP = 150
SAFE_BOTTOM = 1600
SAFE_LEFT = 48
SAFE_RIGHT = W - 48
SR = 48000  # 오디오 샘플레이트(모노 작업 후 AAC 스테레오로 인코딩)

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
WORKSPACE_ROOT = REPO_ROOT.parent


def _is_workspace_layout() -> bool:
    """Pickle 작업공간(저장소 옆 memory/·downloads/ 가 있는 구조)인지 판별한다.

    Windows 는 대소문자를 구분하지 않아 사용자 폴더의 Downloads 를 작업공간 downloads/ 로
    오인할 수 있으므로 memory/ 폴더도 함께 확인한다. 노트북 단독 클론이면 False.
    """
    return (WORKSPACE_ROOT / "memory").is_dir() and (WORKSPACE_ROOT / "downloads").is_dir()


# 기본 출력·임시 폴더:
#  - Pickle 작업공간: 작업공간 공용 downloads/ · tmp/
#  - Windows 노트북 등 단독 클론: 저장소 안 output/ · tmp/ (둘 다 .gitignore 처리)
_BASE_OUT = (WORKSPACE_ROOT / "downloads") if _is_workspace_layout() else (REPO_ROOT / "output")
_BASE_TMP = (WORKSPACE_ROOT / "tmp") if _is_workspace_layout() else (REPO_ROOT / "tmp")
DEFAULT_DOWNLOAD_DIR = _BASE_OUT
TMP_ROOT = _BASE_TMP / "smartpick_short"

SITE = "SmartPick"
SITE_URL = "kimusongjun-sketch.github.io"
DEFAULT_HANDLES = ["유튜브 @smartpick_factcheck", "인스타 @smartpickkr"]
DEFAULT_VOICE = "ko-KR-SunHiNeural"
DEFAULT_RATE = "+20%"


def _win_font_dirs() -> list[Path]:
    """Windows 기본·사용자 설치 글꼴 폴더. 비 Windows 에서는 존재하지 않는 경로가 된다."""
    dirs = [Path(os.environ.get("WINDIR") or "C:/Windows") / "Fonts"]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    return dirs


_WIN_FONT_DIRS = _win_font_dirs()
WIN_FONTS = _WIN_FONT_DIRS[0]

FONT_BOLD_CANDIDATES = [
    WORKSPACE_ROOT / "assets_fonts" / "NanumGothic-Bold.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
    # Windows: 맑은 고딕(기본 설치) → 사용자 설치 나눔고딕 BOM(굵게) → 맑은 고딕(대체)
    WIN_FONTS / "malgunbd.ttf",
    *[d / "NanumGothicBold.ttf" for d in _WIN_FONT_DIRS],
    *[d / "NanumGothic-Bold.ttf" for d in _WIN_FONT_DIRS],
    WIN_FONTS / "malgun.ttf",
    # macOS(선택)
    Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
]
FONT_REG_CANDIDATES = [
    WORKSPACE_ROOT / "assets_fonts" / "NanumGothic-Regular.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothicRegular.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
    # Windows: 맑은 고딕(기본 설치) → 사용자 설치 나눔고딕
    WIN_FONTS / "malgun.ttf",
    *[d / "NanumGothic.ttf" for d in _WIN_FONT_DIRS],
    *[d / "NanumGothic-Regular.ttf" for d in _WIN_FONT_DIRS],
    # macOS(선택)
    Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
]
LOGO_CANDIDATES = [
    WORKSPACE_ROOT / "smartpick-screenshots" / "smartpick-logo-800.png",
    REPO_ROOT / "assets" / "og-default.png",
]


def _find_exe(name: str) -> str:
    """PATH 에서 실행 파일을 찾는다. Windows 는 winget 설치 직후 PATH 미반영을 대비해 흔한 위치도 본다."""
    found = shutil.which(name)
    if found:
        return found
    cands: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cands.append(Path(local) / "Microsoft" / "WinGet" / "Links" / f"{name}.exe")
    for pf in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if pf:
            cands.append(Path(pf) / "ffmpeg" / "bin" / f"{name}.exe")
    for c in cands:
        if c.is_file():
            return str(c)
    return name


FFMPEG = _find_exe("ffmpeg")
FFPROBE = _find_exe("ffprobe")


def _first_existing(paths) -> Path:
    for p in paths:
        p = Path(p)
        if p.is_file():
            return p
    raise SystemExit("[오류] 필요한 파일을 찾지 못했습니다: " + ", ".join(str(p) for p in paths))


def _configure_console() -> None:
    """파이프·로그 파일로 리다이렉트된 출력에서도 한글이 깨지지 않게 UTF-8 로 맞춘다."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def _missing_tools() -> list[str]:
    return [n for n, exe in (("ffmpeg", FFMPEG), ("ffprobe", FFPROBE)) if not Path(exe).is_file()]


FONT_BOLD = _first_existing(FONT_BOLD_CANDIDATES)
FONT_REG = _first_existing(FONT_REG_CANDIDATES)
LOGO_PATH = _first_existing(LOGO_CANDIDATES)

# --------------------------------------------------------------------------- #
# 색상 팔레트 (SmartPick 브랜드: #11286e → #1d4ed8 → #0ea5e9)
# --------------------------------------------------------------------------- #
C_BG_TOP = (15, 33, 92)
C_BG_MID = (10, 21, 58)
C_BG_BOT = (7, 12, 34)
C_BRAND_DARK = (17, 40, 110)
C_BRAND = (29, 78, 216)
C_BRAND_SOFT = (59, 130, 246)
C_SKY = (14, 165, 233)
C_SKY_L = (56, 189, 248)
C_YELLOW = (255, 212, 59)
C_YELLOW_DEEP = (250, 204, 21)
C_WHITE = (255, 255, 255)
C_TEXT_DIM = (176, 198, 255)
C_CARD = (247, 250, 255)
C_CARD_LINE = (214, 226, 248)
C_INK = (11, 21, 51)
C_INK_SOFT = (90, 105, 138)
C_TILE = (233, 241, 255)
C_TILE_LINE = (206, 222, 252)
C_CAPTION_BG = (5, 12, 34)
C_ACCENT_IN_CAPTION = (255, 212, 59)

TONES = {
    "good": {"bg": (220, 252, 231), "tx": (21, 128, 61)},     # 최저가(그린)
    "accent": {"bg": (224, 231, 255), "tx": (67, 56, 202)},    # 고음질(인디고)
    "soft": {"bg": (254, 243, 199), "tx": (180, 83, 9)},       # 브랜드(앰버)
    "brand": {"bg": (219, 234, 254), "tx": (29, 78, 216)},
    "muted": {"bg": (226, 232, 240), "tx": (71, 85, 105)},
}

# --------------------------------------------------------------------------- #
# 폰트·텍스트 유틸
# --------------------------------------------------------------------------- #
_FONT_CACHE: dict[tuple[int, bool], ImageFont.FreeTypeFont] = {}


def F(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    key = (int(size), bool(bold))
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(str(FONT_BOLD if bold else FONT_REG), int(size))
    return _FONT_CACHE[key]


def bold_stroke(size: int) -> int:
    """큰 제목·가격을 더 묵직하게 보이게 하는 가짜 굵기(같은 색 stroke)."""
    if size >= 100:
        return 2
    if size >= 64:
        return 1
    return 0


def D(img: Image.Image) -> ImageDraw.ImageDraw:
    """RGBA 이미지에서 반투명 색이 자연스럽게 블렌딩되도록 'RGBA' 모드 드로어를 만든다."""
    return ImageDraw.Draw(img, "RGBA")


def parse_rich(s: str) -> list[tuple[str, bool]]:
    """`**강조**` 표기를 (텍스트, 강조여부) 세그먼트 리스트로 바꾼다."""
    out: list[tuple[str, bool]] = []
    for i, part in enumerate(str(s).split("**")):
        if part:
            out.append((part, i % 2 == 1))
    return out


def segs_width(segs, font) -> float:
    return sum(font.getlength(t) for t, _ in segs)


def draw_segs(d: ImageDraw.ImageDraw, x: float, y: float, segs, font, fill, accent,
              anchor: str = "lm", stroke: int = 0) -> tuple[float, float, float, float]:
    """세그먼트를 한 줄로 이어 그린다. anchor 첫 글자 'm'이면 x는 중심, 'l'이면 왼쪽 시작."""
    total = segs_width(segs, font)
    cur = x - total / 2 if anchor[0] == "m" else x
    va = anchor[1] if len(anchor) > 1 else "m"
    x_start = cur
    for txt, acc in segs:
        col = accent if acc else fill
        d.text((cur, y), txt, font=font, fill=col, anchor="l" + va,
               stroke_width=stroke, stroke_fill=col if stroke else None)
        cur += font.getlength(txt)
    return (x_start, 0.0, x_start + total, 0.0)


def fit_segs_size(segs_list, max_w: float, start: int, min_size: int, bold: bool = True, stroke_for=None):
    """모든 줄이 max_w 안에 들어오는 가장 큰 폰트 크기를 찾는다."""
    for size in range(int(start), int(min_size) - 1, -1):
        f = F(size, bold)
        st = stroke_for(size) if stroke_for else 0
        if all(segs_width(s, f) + st * 2 <= max_w for s in segs_list):
            return size, f, st
    f = F(min_size, bold)
    return min_size, f, (stroke_for(min_size) if stroke_for else 0)


# 레이아웃 검증 로그: (컷 이름, 라벨, x0, y0, x1, y1)
LAYOUT_LOG: list[tuple[str, str, float, float, float, float]] = []
_CURRENT_CUT = "?"


def log_box(label: str, bb):
    LAYOUT_LOG.append((_CURRENT_CUT, label, float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])))


def report_layout() -> list[str]:
    problems: list[str] = []
    for cut, label, x0, y0, x1, y1 in LAYOUT_LOG:
        if y0 < SAFE_TOP or y1 > SAFE_BOTTOM:
            problems.append(f"[안전영역] {cut}:{label} y={y0:.0f}..{y1:.0f} (허용 {SAFE_TOP}..{SAFE_BOTTOM})")
        if x0 < SAFE_LEFT or x1 > SAFE_RIGHT:
            problems.append(f"[좌우여백] {cut}:{label} x={x0:.0f}..{x1:.0f} (허용 {SAFE_LEFT}..{SAFE_RIGHT})")
    # 같은 컷 안 텍스트 박스 겹침 검사
    for i in range(len(LAYOUT_LOG)):
        c1, l1, ax0, ay0, ax1, ay1 = LAYOUT_LOG[i]
        for j in range(i + 1, len(LAYOUT_LOG)):
            c2, l2, bx0, by0, bx1, by1 = LAYOUT_LOG[j]
            if c1 != c2:
                continue
            ix = min(ax1, bx1) - max(ax0, bx0)
            iy = min(ay1, by1) - max(ay0, by0)
            if ix > 6 and iy > 6:
                problems.append(f"[겹침] {c1}:{l1} ↔ {l2} (겹침 {ix:.0f}×{iy:.0f}px)")
    return problems


# --------------------------------------------------------------------------- #
# 이미지 유틸: 배경·로고·카드·알약(pill)
# --------------------------------------------------------------------------- #
_BG_CACHE: Image.Image | None = None
_LOGO_CACHE: dict[tuple[int, int], Image.Image] = {}


def make_background() -> Image.Image:
    """짙은 남색 → 브랜드 블루 그라데이션 + 부드러운 글로우(정적 1회 계산 후 캐시)."""
    global _BG_CACHE
    if _BG_CACHE is not None:
        return _BG_CACHE.copy()

    yy = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
    top = np.array(C_BG_TOP, dtype=np.float32)
    mid = np.array(C_BG_MID, dtype=np.float32)
    bot = np.array(C_BG_BOT, dtype=np.float32)
    split = 0.42
    col = np.where(
        (yy < split)[:, :, None],
        top + (mid - top) * (yy / split)[:, :, None],
        mid + (bot - mid) * ((yy - split) / (1 - split))[:, :, None],
    )
    img = np.broadcast_to(col, (H, W, 3)).astype(np.float32).copy()

    def glow(cx, cy, rx, ry, color, strength):
        d2 = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
        g = np.exp(-d2 * 2.0) * strength
        return g[:, :, None] * np.array(color, dtype=np.float32)

    img += glow(0.95, 0.06, 0.80, 0.42, (37, 99, 235), 0.80)
    img += glow(0.02, 0.56, 0.70, 0.42, C_SKY, 0.26)
    img += glow(0.55, 1.04, 0.95, 0.30, (37, 99, 235), 0.30)
    img += glow(0.50, 0.30, 0.90, 0.22, (59, 130, 246), 0.16)
    img = np.clip(img, 0, 255).astype(np.uint8)
    base = Image.fromarray(img, "RGB").convert("RGBA")

    # 은은한 원 장식(OG 이미지와 같은 결)
    deco = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(deco, "RGBA")
    dd.ellipse((760, -260, 1440, 420), fill=(255, 255, 255, 14))
    dd.ellipse((900, 1580, 1520, 2200), fill=(56, 189, 248, 20))
    dd.ellipse((-300, 1400, 340, 2040), fill=(255, 255, 255, 10))
    dd.ellipse((-220, 120, 300, 640), fill=(255, 255, 255, 8))
    base = Image.alpha_composite(base, deco)
    _BG_CACHE = base
    return base.copy()


def load_logo(size: int, radius: int) -> Image.Image:
    key = (int(size), int(radius))
    if key not in _LOGO_CACHE:
        im = Image.open(LOGO_PATH).convert("RGBA").resize((size, size), Image.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
        im.putalpha(mask)
        _LOGO_CACHE[key] = im
    return _LOGO_CACHE[key]


def shadow_card(base: Image.Image, box, radius: int = 44, fill=C_CARD,
                shadow=(0, 14, 26, 95), outline=None, width: int = 0):
    """둥근 카드 + 부드러운 그림자를 base(RGBA)에 합성한다."""
    x0, y0, x1, y1 = box
    ox, oy, blur, alpha = shadow
    if alpha > 0:
        sh = Image.new("RGBA", base.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sh)
        sd.rounded_rectangle(
            (x0 + ox - blur * 0.4, y0 + oy - blur * 0.4, x1 + ox + blur * 0.4, y1 + oy + blur * 0.4),
            radius=radius + blur * 0.3, fill=(0, 0, 0, alpha),
        )
        sh = sh.filter(ImageFilter.GaussianBlur(blur))
        base.alpha_composite(sh)
    d = D(base)
    d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def draw_pill(base: Image.Image, cx: float, cy: float, text: str, font, bg, tx,
              pad_x: int = 36, height: int | None = None, outline=None, width: int = 0,
              stroke: int = 0, label: str | None = None) -> tuple[int, int, int, int]:
    """텍스트 폭에 맞춘 둥근 알약. 중심 (cx, cy) 기준."""
    d = D(base)
    tw = d.textlength(text, font=font)
    h = int(height or font.size * 1.5)
    bw = int(math.ceil(tw + pad_x * 2))
    x0 = int(round(cx - bw / 2))
    y0 = int(round(cy - h / 2))
    d.rounded_rectangle((x0, y0, x0 + bw, y0 + h), radius=h // 2, fill=bg, outline=outline, width=width)
    d.text((cx, cy), text, font=font, fill=tx, anchor="mm", stroke_width=stroke,
           stroke_fill=tx if stroke else None)
    log_box(label or ("pill:" + text[:14]), (x0, y0, x0 + bw, y0 + h))
    return (x0, y0, x0 + bw, y0 + h)


# --------------------------------------------------------------------------- #
# 제품 일러스트: 흰 배경 제거(알파) + 컷별 합성
# --------------------------------------------------------------------------- #
_ILLUS_RAW_CACHE: dict[str, Image.Image] = {}
_ILLUS_RESIZED_CACHE: dict[tuple[str, int], Image.Image] = {}


def resolve_asset_path(src: str) -> Path:
    """일러스트 경로를 저장소 루트 → 작업공간 루트 → 현재 폴더 순으로 찾는다."""
    p = Path(src)
    cands = [p] if p.is_absolute() else [REPO_ROOT / p, WORKSPACE_ROOT / p, Path.cwd() / p]
    for c in cands:
        if c.is_file():
            return c.resolve()
    raise SystemExit(f"[오류] 일러스트 이미지를 찾지 못했습니다: {src}")


def cutout_white_background(src: Image.Image, white_thresh: int = 242) -> Image.Image:
    """순백색 배경을 가장자리 플러드필로 제거하고 경계를 부드럽게 만든 RGBA 컷아웃."""
    rgb = src.convert("RGB")
    arr = np.asarray(rgb).astype(np.int16)
    mn = arr.min(axis=2)
    cand = np.ascontiguousarray((mn >= white_thresh).astype(np.uint8) * 255)
    mask = Image.fromarray(cand, "L").copy()  # copy() 로 쓰기 가능하게 만들어야 floodfill 이 동작
    mw, mh = mask.size
    # 네 모서리에서 연결된 흰색 영역만 배경 처리(제품 내부 하이라이트는 건드리지 않음)
    for xy in ((0, 0), (mw - 1, 0), (0, mh - 1), (mw - 1, mh - 1)):
        if mask.getpixel(xy) == 255:
            ImageDraw.floodfill(mask, xy, 128, thresh=0)
    bg = np.asarray(mask) == 128
    alpha = (~bg).astype(np.float32)
    # 경계 페더링(1px 내외 안티에일리어싱)
    soft = np.asarray(
        Image.fromarray(np.clip(alpha * 255.0, 0, 255).astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(1.1))
    ).astype(np.float32) / 255.0
    # 흰 배경과 섞인 경계 픽셀은 색을 되돌려 흰 테두리(halo)를 줄인다
    a3 = soft[:, :, None]
    col = arr.astype(np.float32)
    decon = np.where(a3 > 0.02, (col - (1.0 - a3) * 255.0) / np.maximum(a3, 0.02), col)
    decon = np.clip(decon, 0, 255)
    out = np.dstack([decon.astype(np.uint8), np.clip(soft * 255.0, 0, 255).astype(np.uint8)])
    im = Image.fromarray(out, "RGBA")
    # 내용물 경계로 타이트하게 크롭
    ys, xs = np.where(soft > 0.04)
    if xs.size:
        pad = 4
        im = im.crop((max(0, int(xs.min()) - pad), max(0, int(ys.min()) - pad),
                      min(mw, int(xs.max()) + 1 + pad), min(mh, int(ys.max()) + 1 + pad)))
    return im


def load_illustration(src: str, size: int) -> Image.Image:
    """일러스트를 흰 배경 제거 후 최대 변이 size 가 되도록 축소한 RGBA 이미지(캐시)."""
    path = resolve_asset_path(src)
    key = (str(path), int(size))
    if key not in _ILLUS_RESIZED_CACHE:
        cut = _ILLUS_RAW_CACHE.get(str(path))
        if cut is None:
            cut = cutout_white_background(Image.open(path))
            _ILLUS_RAW_CACHE[str(path)] = cut
        w, h = cut.size
        k = float(size) / max(w, h, 1)
        nw, nh = max(1, int(round(w * k))), max(1, int(round(h * k)))
        _ILLUS_RESIZED_CACHE[key] = cut.resize((nw, nh), Image.LANCZOS)
    return _ILLUS_RESIZED_CACHE[key]


def parse_illustration_config(script: dict, cli_src: str | None = None) -> dict | None:
    """대본 JSON의 illustration 설정(+CLI --illustration)을 정리한다.

    반환 예: {"src": "assets/earbuds-3d.png", "cuts": {"hook": {...}, "pick": {...}}}
    """
    cfg = script.get("illustration")
    if cli_src:
        cfg = {"src": cli_src}
    if not cfg:
        return None
    if isinstance(cfg, str):
        cfg = {"src": cfg}
    src = cfg.get("src") or cfg.get("path")
    if not src:
        return None
    has_cut_keys = any(k in cfg for k in ("hook", "pick"))
    cuts: dict[str, dict] = {}
    for cut in ("hook", "pick"):
        v = cfg.get(cut, None)
        if not has_cut_keys:
            v = True  # 경로만 주면 1·2컷 모두 기본 배치로 합성
        if not v:
            continue
        cuts[cut] = dict(v) if isinstance(v, dict) else {}
    if not cuts:
        return None
    return {"src": str(src), "cuts": cuts}


def draw_illustration_piece(base: Image.Image, cut: Image.Image, cx: float, cy: float, *,
                            halo: bool = True, halo_color=(219, 234, 254), halo_alpha: int = 150,
                            halo_pad: int = 26, shadow: bool = True, label: str = "illustration") -> tuple[int, int, int, int]:
    """흰 카드 위 등에 제품 컷아웃을 합성한다. 뒤에 은은한 원형 글로우와 아래 부드러운 그림자를 깐다."""
    w, h = cut.size
    x0 = int(round(cx - w / 2))
    y0 = int(round(cy - h / 2))
    if shadow:
        sw, sh = w * 0.78, max(14.0, h * 0.13)
        sy = y0 + h - sh * 0.15
        sh_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh_layer).ellipse((cx - sw / 2, sy - sh / 2, cx + sw / 2, sy + sh / 2),
                                         fill=(15, 33, 92, 78))
        sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(max(6, int(h * 0.055))))
        base.alpha_composite(sh_layer)
    if halo:
        r = max(w, h) / 2 + halo_pad
        halo_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
        ImageDraw.Draw(halo_layer).ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*halo_color, halo_alpha))
        halo_layer = halo_layer.filter(ImageFilter.GaussianBlur(max(8, int(r * 0.22))))
        base.alpha_composite(halo_layer)
    base.alpha_composite(cut, (x0, y0))
    log_box(label, (x0, y0, x0 + w, y0 + h))
    return (x0, y0, x0 + w, y0 + h)


def draw_round_badge(base: Image.Image, cut: Image.Image, cx: float, cy: float, diameter: float, *,
                     fill=C_WHITE, outline=(191, 219, 254), outline_w: int = 5,
                     label: str = "hook.illustration") -> tuple[float, float, float, float]:
    """둥근 흰 배지(스티커) 안에 제품 컷아웃을 합성한다."""
    r = diameter / 2.0
    sh = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((cx - r - 4, cy - r + 8, cx + r + 4, cy + r + 20), fill=(0, 0, 0, 105))
    sh = sh.filter(ImageFilter.GaussianBlur(14))
    base.alpha_composite(sh)
    d = D(base)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill, outline=outline, width=outline_w)
    cw, ch = cut.size
    base.alpha_composite(cut, (int(round(cx - cw / 2)), int(round(cy - ch / 2))))
    bb = (cx - r, cy - r, cx + r, cy + r)
    log_box(label, bb)
    return bb


# --------------------------------------------------------------------------- #
# 대본 만들기: spec 자동 생성 + scripts/shorts/<slug>.json 덮어쓰기
# --------------------------------------------------------------------------- #
def _num(price: str | None) -> int | None:
    digits = "".join(ch for ch in str(price or "") if ch.isdigit())
    return int(digits) if digits else None


def deep_merge(base, over):
    if isinstance(base, dict) and isinstance(over, dict):
        out = copy.deepcopy(base)
        for k, v in over.items():
            out[k] = deep_merge(out.get(k), v) if k in out else copy.deepcopy(v)
        return out
    if isinstance(base, list) and isinstance(over, list) and over and isinstance(over[0], dict) and base and isinstance(base[0], dict):
        # cards 처럼 dict 리스트는 항목별로 덮어쓴다
        out = [copy.deepcopy(x) for x in over]
        return out
    return copy.deepcopy(over)


def auto_script(spec: dict) -> dict:
    """spec JSON 만으로 4컷 대본을 자동 구성한다(새 글이 올라올 때 기본값)."""
    picks = spec.get("picks") or []
    items = spec.get("items") or []
    n = len(picks) or len(items) or 4
    eyebrow = (spec.get("eyebrow") or spec.get("title") or "").strip()
    parts = [p.strip() for p in eyebrow.split("·") if p.strip()]
    item_name = parts[0] if parts else (spec.get("category") or "상품")
    budget = parts[1] if len(parts) > 1 else ""
    basis = spec.get("price_basis_date") or spec.get("published_at") or ""
    date_dot = basis.replace("-", ".")

    def _item_for(name: str):
        key = "".join(str(name).split()).lower()
        best, best_len = None, 0
        for it in items:
            nm = "".join(str(it.get("name", "")).split()).lower()
            if not nm:
                continue
            head = nm[:8]
            if head and (head in key or key[:8] in nm) and len(head) > best_len:
                best, best_len = it, len(head)
        return best or (items[0] if items else None)

    def _split_name(name: str):
        toks = str(name).split()
        if len(toks) >= 2:
            return toks[0], " ".join(toks[1:])
        return "", str(name)

    def _badges(it):
        return [b.get("text", "") for b in (it or {}).get("badges", []) if b.get("text")]

    def _tiles(it):
        out = []
        for pair in ((it or {}).get("specs") or [])[:3]:
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            label = str(pair[0]).split("·")[0].strip()
            val = str(pair[1]).split("·")[0].strip()
            if len(val) > 13:
                val = val[:12].rstrip() + "…"
            out.append([label, val])
        return out

    p0 = picks[0] if picks else {}
    it0 = _item_for(p0.get("name", ""))
    brand, model = _split_name(p0.get("name", ""))
    note = p0.get("note", "") or ""
    ship = "무료배송" if "무료배송" in note else ""
    store = note.replace("무료배송", "").strip(" ·")
    review = next((b for b in _badges(it0) if "리뷰" in b), "")

    banner = ""
    if len(picks) >= 2:
        a, b = _num(p0.get("price")), _num(picks[1].get("price"))
        if a and b and b > a:
            short2 = str(picks[1].get("name", "")).split()[-1]
            banner = f"2위 {short2}({picks[1].get('price')})보다 **{b - a:,}원** 저렴!"

    why0 = (p0.get("why", "") or "").strip()
    why0_short = why0.split(". ")[0].rstrip(".")

    def _clip(text: str, limit: int = 20) -> str:
        text = text.strip()
        if len(text) <= limit:
            return text
        cut = text[:limit]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        return cut + "…"

    pick_pill = "가성비 추천 1위" if p0.get("badge", "추천") == "추천" else f"{p0.get('badge', '추천')} 1위"

    hook = {
        "eyebrow": eyebrow,
        "headline": ([budget] if budget else []) + [item_name + ",", "뭘 사야", "후회 없을까?"],
        "badge": f"배송비 포함 TOP {n}",
        "badge_accent": f"TOP {n}",
        "sub": f"{spec.get('category', '')} {n}종 · {date_dot} 배송비 포함 총액 비교".strip(),
        "caption": [
            (f"**{budget} {item_name}**, 뭘 사야 **후회 없을까?**" if budget else f"**{item_name}**, 뭘 사야 **후회 없을까?**"),
            f"**배송비 포함 TOP {n}!**",
        ],
        "tts": f"{budget} {item_name}, 뭘 사야 후회 없을까? 배송비 포함 TOP {n}!".strip(),
    }

    pick = {
        "pill": pick_pill,
        "badge": f"{p0.get('badge', '추천')} · 종합 1위",
        "brand": brand,
        "model": model,
        "price": p0.get("price", ""),
        "review": review,
        "ship": ship,
        "note": store,
        "tiles": _tiles(it0),
        "banner": banner,
        "caption": [
            f"{pick_pill}! **{p0.get('name', '')}**",
            f"**{p0.get('price', '')}** · {_clip(why0_short, 22)}",
        ],
        "tts": f"{pick_pill}! {p0.get('name', '')}, {p0.get('price', '')}. {_clip(why0_short, 20)}",
    }

    rest = picks[1:4]
    cards = []
    for pk in rest:
        it = _item_for(pk.get("name", ""))
        btxt = [x for x in _badges(it) if x != pk.get("badge") and not x.startswith("리뷰")]
        cards.append({
            "tag": pk.get("badge", ""),
            "tone": pk.get("tone", "soft") if pk.get("tone", "soft") in TONES else "soft",
            "name": pk.get("name", ""),
            "price": pk.get("price", ""),
            "spec": " · ".join(btxt) if btxt else (pk.get("note", "") or ""),
            "ship": "무료배송" if "무료배송" in (pk.get("note", "") or "") else "",
        })
    if not cards:
        cards = [{"tag": "", "tone": "good", "name": "", "price": "", "spec": "", "ship": ""}]
    cap_compare = [" · ".join(f"**{c['tag']}** {c['price']}" for c in cards[:2])]
    if len(cards) > 2:
        cap_compare.append(f"**{cards[2]['tag']}** {cards[2]['price']}!")
    compare = {
        "title": f"나머지 **{len(cards)}종**, 한눈에 비교",
        "sub": f"{date_dot} 조회 · 배송비 포함 총액",
        "cards": cards,
        "caption": cap_compare,
        "tts": ", ".join(f"{c['tag'].replace('·', ' ')} {c['price']}" for c in cards if c.get("price")) + "!",
    }

    cta = {
        "line1": "전체 비교표 · 실구매 기준은",
        "line2": "SmartPick에서",
        "line3": "확인하세요!",
        "link_label": "프로필 링크",
        "link": SITE_URL,
        "handles": list(DEFAULT_HANDLES),
        "disclaimer": f"가격은 {basis} 조회 기준 · 판매처에 따라 달라질 수 있음",
        "caption": ["전체 비교표와 실구매 기준은 **프로필 링크**,", "**SmartPick**에서 확인하세요!"],
        "tts": "전체 비교표와 실구매 기준은 프로필 링크, 스마트픽에서 확인하세요!",
    }

    return {"hook": hook, "pick": pick, "compare": compare, "cta": cta}


def build_script(slug: str) -> tuple[dict, dict, dict]:
    """(script, spec, meta) 반환. spec + 선택적 override JSON 으로 대본을 완성한다."""
    spec_path = REPO_ROOT / "data" / "specs" / f"{slug}.json"
    if not spec_path.is_file():
        raise SystemExit(f"[오류] spec 파일이 없습니다: {spec_path}")
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    script = auto_script(spec)
    override_path = SCRIPT_DIR / "shorts" / f"{slug}.json"
    override = {}
    if override_path.is_file():
        override = json.loads(override_path.read_text(encoding="utf-8-sig"))
        script = deep_merge(script, override)
    basis = spec.get("price_basis_date") or spec.get("published_at") or ""
    meta = {
        "slug": slug,
        "date_label": basis.replace("-", ".") + " 기준" if basis else "",
        "basis_date": basis,
        "override_path": str(override_path) if override else None,
        "title": spec.get("title", slug),
    }
    return script, spec, meta


# --------------------------------------------------------------------------- #
# TTS + 오디오 다듬기 + 타임라인
# --------------------------------------------------------------------------- #
async def _edge_save(text: str, voice: str, rate: str, path: Path):
    comm = edge_tts.Communicate(text, voice, rate=rate)
    await comm.save(str(path))


def synth_tts(text: str, voice: str, rate: str, cache_dir: Path) -> Path:
    """edge_tts 로 mp3 생성(내용 해시로 캐시 → 재실행 시 재합성 생략)."""
    key = hashlib.sha1(f"{voice}|{rate}|{text}".encode("utf-8")).hexdigest()[:16]
    mp3 = cache_dir / f"tts_{key}.mp3"
    if mp3.is_file() and mp3.stat().st_size > 2000:
        return mp3
    if edge_tts is None:
        raise SystemExit("[오류] edge_tts 가 없습니다. `pip install edge-tts` 후 다시 실행하세요.")
    cache_dir.mkdir(parents=True, exist_ok=True)
    last_err = None
    for attempt in range(3):
        tmp = cache_dir / f"tts_{key}.part{attempt}.mp3"
        try:
            asyncio.run(_edge_save(text, voice, rate, tmp))
            if tmp.stat().st_size > 2000:
                tmp.replace(mp3)
                return mp3
        except Exception as e:  # 네트워크 일시 오류 재시도
            last_err = e
            time.sleep(1.5 * (attempt + 1))
        finally:
            if tmp.exists() and tmp != mp3:
                try:
                    tmp.unlink()
                except OSError:
                    pass
    raise SystemExit(f"[오류] edge_tts 합성 실패: {last_err}")


def decode_pcm(mp3: Path, sr: int = SR) -> np.ndarray:
    """mp3 → 48kHz 모노 int16 배열."""
    p = subprocess.run(
        [FFMPEG, "-v", "error", "-i", str(mp3), "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"],
        check=True, capture_output=True,
    )
    return np.frombuffer(p.stdout, dtype=np.int16).astype(np.int16)


def polish_speech(x: np.ndarray, sr: int = SR, thresh: int = 420,
                  min_sil: float = 0.28, keep_sil: float = 0.20,
                  lead: float = 0.05, tail: float = 0.10) -> np.ndarray:
    """edge_tts 가 붙이는 앞뒤 무음(≈0.17s/0.76s)을 잘라내고, 0.30s 넘는 중간 쉼은 keep_sil 로 줄인다."""
    if x.size == 0:
        return x
    xi = x.astype(np.int32)
    loud = np.abs(xi) > thresh
    idx = np.flatnonzero(loud)
    if idx.size == 0:
        return x
    a = max(0, int(idx[0]) - int(lead * sr))
    b = min(xi.size, int(idx[-1]) + int(tail * sr))
    y = x[a:b]
    loud = np.abs(y.astype(np.int32)) > thresh
    padded = np.concatenate([[0], loud.astype(np.int8), [0]])
    changes = np.diff(padded)
    starts = np.flatnonzero(changes == 1)   # 발화 시작
    ends = np.flatnonzero(changes == -1)    # 발화 끝
    out = []
    cursor = 0
    keep_n = int(keep_sil * sr)
    for s, e in zip(starts, ends):
        gap = y[cursor:s]
        if gap.size:
            if gap.size <= keep_n:
                out.append(gap)
            else:
                take = (gap.size - keep_n) // 2
                out.append(gap[take:take + keep_n])
        out.append(y[s:e])
        cursor = e
    if cursor < y.size:
        out.append(y[cursor:])
    return np.concatenate(out).astype(np.int16) if out else y.astype(np.int16)


def build_timeline(clips: list[np.ndarray], sr: int = SR, gap: float = 0.14, tail: float = 0.32):
    """컷별 발화 뒤에 짧은 간격(gap)을 붙여 전체 오디오와 컷 시작 시각을 만든다."""
    parts, starts, durs = [], [], []
    pos = 0
    for i, c in enumerate(clips):
        starts.append(pos / sr)
        g = gap if i < len(clips) - 1 else tail
        gn = int(round(g * sr))
        parts.append(c.astype(np.int16))
        parts.append(np.zeros(gn, dtype=np.int16))
        pos += c.size + gn
        durs.append(pos / sr - starts[-1])
    combined = np.concatenate(parts)
    return combined, starts, durs, combined.size / sr


def write_wav(path: Path, samples: np.ndarray, sr: int = SR):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.astype(np.int16).tobytes())


def normalize_peak(samples: np.ndarray, target_db: float = -1.5, max_gain_db: float = 8.0) -> tuple[np.ndarray, float]:
    """음성 피크를 target_db(-1.5 dBFS)에 맞춰 숏폼용으로 또렷하게 올린다(최대 +8dB)."""
    x = samples.astype(np.float32)
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak <= 1.0:
        return samples, 0.0
    target = 32767.0 * (10 ** (target_db / 20.0))
    gain = min(target / peak, 10 ** (max_gain_db / 20.0))
    if gain <= 1.0:
        return samples, 0.0
    y = np.clip(x * gain, -32768.0, 32767.0).astype(np.int16)
    return y, 20 * math.log10(gain)


# --------------------------------------------------------------------------- #
# 공통 프레임 요소: 헤더·진행 바·하단 자막 박스
# --------------------------------------------------------------------------- #
def draw_header(base: Image.Image, date_label: str):
    base.alpha_composite(load_logo(84, 22), (64, 162))
    d = D(base)
    d.text((168, 160), SITE, font=F(46, True), fill=C_WHITE, anchor="lt", stroke_width=1, stroke_fill=C_WHITE)
    log_box("header.brand", d.textbbox((168, 160), SITE, font=F(46, True), anchor="lt", stroke_width=1))
    sub_txt = "가성비 팩트체크"
    d.text((170, 216), sub_txt, font=F(25, True), fill=(*C_TEXT_DIM, 240), anchor="lt")
    log_box("header.sub", d.textbbox((170, 216), sub_txt, font=F(25, True), anchor="lt"))
    if date_label:
        f = F(26, True)
        tw = d.textlength(date_label, font=f)
        px1 = 1016
        px0 = int(round(px1 - tw - 44))
        d.rounded_rectangle((px0, 178, px1, 232), radius=27, fill=(8, 16, 44, 150),
                            outline=(255, 255, 255, 84), width=2)
        d.text(((px0 + px1) / 2, 205), date_label, font=f, fill=(224, 236, 255), anchor="mm")
        log_box("header.date", (px0, 178, px1, 232))


def draw_progress(d: ImageDraw.ImageDraw, starts, durs, t: float, cut_idx: int):
    x0, x1 = 64, 1016
    n = len(starts)
    gap = 10
    seg_w = (x1 - x0 - gap * (n - 1)) / n
    y0, y1 = 272, 280
    for i in range(n):
        sx0 = x0 + i * (seg_w + gap)
        sx1 = sx0 + seg_w
        d.rounded_rectangle((sx0, y0, sx1, y1), radius=4, fill=(255, 255, 255, 48))
        if i < cut_idx:
            frac = 1.0
        elif i == cut_idx:
            frac = max(0.0, min(1.0, (t - starts[i]) / max(durs[i], 1e-6)))
        else:
            frac = 0.0
        if frac > 0:
            fx1 = sx0 + max(seg_w * frac, 10)
            d.rounded_rectangle((sx0, y0, min(fx1, sx1), y1), radius=4, fill=C_YELLOW)


def wrap_rich_line(line: str, font, max_w: float) -> list[str]:
    """`**강조**` 표기를 유지한 채 공백 단위로 줄바꿈한다(자동 대본이 길 때 대비)."""
    segs = parse_rich(line)
    # 문자 단위로 쪼개 강조 상태를 유지한 토큰 목록 생성
    tokens: list[tuple[str, bool]] = []
    for txt, acc in segs:
        for word in txt.split(" "):
            tokens.append((word, acc))
    lines: list[str] = []
    cur_parts: list[tuple[str, bool]] = []

    def render(parts):
        return "".join(("**" + t + "**") if a else t for t, a in parts)

    cur_w = 0.0
    space_w = font.getlength(" ")
    for word, acc in tokens:
        if not word:
            continue
        w = font.getlength(word)
        if cur_parts and cur_w + space_w + w > max_w:
            lines.append(render(cur_parts))
            cur_parts, cur_w = [], 0.0
        cur_w += (space_w if cur_parts else 0) + w
        if len(cur_parts) and cur_parts[-1][1] == acc:
            cur_parts[-1] = (cur_parts[-1][0] + " " + word, acc)
        else:
            cur_parts.append((word, acc))
    if cur_parts:
        lines.append(render(cur_parts))
    return lines


def build_caption_layer(lines: list[str], bottom: int = 1580, max_w: int = 900,
                        start_size: int = 46, min_size: int = 34) -> dict:
    """하단 자막 박스(반투명 짙은 남색 + 흰/노랑 텍스트) RGBA 레이어와 위치를 만든다."""
    lines = [ln for ln in lines if str(ln).strip()]
    pad_x, pad_y = 44, 26
    text_max = max_w - pad_x * 2
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))

    # 1) 폰트 크기 맞추기 — 최소 크기에서도 넘치면 줄바꿈
    size = min_size
    for s in range(start_size, min_size - 1, -1):
        f = F(s, True)
        if all(segs_width(parse_rich(ln), f) <= text_max for ln in lines):
            size = s
            break
    f = F(size, True)
    wrapped: list[str] = []
    for ln in lines:
        if segs_width(parse_rich(ln), f) <= text_max:
            wrapped.append(ln)
        else:
            wrapped.extend(wrap_rich_line(ln, f, text_max))
    lines = wrapped

    asc, desc = f.getmetrics()
    lh = int(round((asc + desc) * 1.08))
    widths = [segs_width(parse_rich(ln), f) for ln in lines]
    text_w = max(widths) if widths else 0
    box_w = int(min(W - 96, max(math.ceil(text_w + pad_x * 2), 560)))
    box_h = pad_y * 2 + lh * len(lines)

    layer = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer, "RGBA")
    d.rounded_rectangle((0, 0, box_w - 1, box_h - 1), radius=34, fill=(*C_CAPTION_BG, 224),
                        outline=(255, 255, 255, 44), width=2)
    y = pad_y
    for i, ln in enumerate(lines):
        segs = parse_rich(ln)
        cy = y + lh * 0.5
        draw_segs(d, box_w / 2, cy, segs, f, C_WHITE, C_ACCENT_IN_CAPTION, anchor="mm")
        y += lh
    x = (W - box_w) // 2
    top = bottom - box_h
    log_box("caption", (x, top, x + box_w, bottom))
    return {"layer": layer, "x": x, "y": top, "w": box_w, "h": box_h, "font_size": size,
            "lines": lines, "text_w": text_w}


def paste_caption(img: Image.Image, cap: dict, local_t: float, pop: float = 0.24):
    """컷 시작 시 자막 박스가 살짝 떠오르며 나타나는 팝 애니메이션."""
    layer = cap["layer"]
    if local_t < pop:
        k = max(0.0, min(1.0, local_t / pop))
        ease = 1 - (1 - k) ** 3
        dy = int(round((1 - ease) * 26))
        alpha = int(255 * min(1.0, 0.30 + 0.70 * ease))
        if alpha < 255:
            tmp = layer.copy()
            a = tmp.getchannel("A").point(lambda v: int(v * alpha / 255))
            tmp.putalpha(a)
            layer = tmp
        img.paste(layer, (cap["x"], cap["y"] + dy), layer)
    else:
        img.paste(layer, (cap["x"], cap["y"]), layer)


# --------------------------------------------------------------------------- #
# 컷별 프레임 렌더러 (정적 베이스 이미지 + 자막 레이어)
# --------------------------------------------------------------------------- #
def render_hook(date_label: str, hook: dict, illus: dict | None = None) -> tuple[Image.Image, dict]:
    global _CURRENT_CUT
    _CURRENT_CUT = "1.hook"
    base = make_background()
    draw_header(base, date_label)
    d = D(base)

    # 1) 아이브로우 알약
    f_eye = F(36, True)
    ey = hook.get("eyebrow", "")
    if ey:
        ew = d.textlength(ey, font=f_eye)
        bw = int(math.ceil(ew + 76))
        x0 = int((W - bw) / 2)
        y0 = 330
        d.rounded_rectangle((x0, y0, x0 + bw, y0 + 68), radius=34, fill=(*C_SKY, 44),
                            outline=(*C_SKY_L, 150), width=2)
        d.text((W / 2, y0 + 34), ey, font=f_eye, fill=(207, 232, 255), anchor="mm")
        log_box("hook.eyebrow", (x0, y0, x0 + bw, y0 + 68))

    # 2) 헤드라인(4줄) — 마지막 줄 강조색
    lines = hook.get("headline", [])
    sizes = [104, 104, 128, 128]
    colors = [C_WHITE, C_WHITE, C_WHITE, C_YELLOW]
    y = 462
    for i, ln in enumerate(lines):
        sz, f, st = fit_segs_size([parse_rich(ln)] if "**" in ln else [[(ln, False)]],
                                  920, sizes[min(i, len(sizes) - 1)], 60, True, bold_stroke)
        col = colors[min(i, len(colors) - 1)]
        segs = parse_rich(ln)
        if "**" in ln:
            # 강조 표기가 있으면 그 색을 존중
            draw_segs(d, W / 2, y, segs, f, col, C_YELLOW if col != C_YELLOW else C_WHITE, anchor="mt", stroke=st)
            bb = d.textbbox((W / 2, y), "".join(t for t, _ in segs), font=f, anchor="mt", stroke_width=st)
        else:
            d.text((W / 2, y), ln, font=f, fill=col, anchor="mt", stroke_width=st,
                   stroke_fill=col if st else None)
            bb = d.textbbox((W / 2, y), ln, font=f, anchor="mt", stroke_width=st)
        log_box(f"hook.headline{i}", bb)
        y = bb[3] + 22

    # 3) "배송비 포함 TOP 4" 배지
    badge = hook.get("badge", "")
    accent = hook.get("badge_accent", "")
    by0 = max(1046, int(y + 26))
    bh = 132
    f_b = F(66, True)
    if accent and badge.endswith(accent):
        segs = [(badge[: len(badge) - len(accent)], False), (accent, True)]
    else:
        segs = [(badge, False)]
    bw_text = segs_width(segs, f_b)
    bw = int(math.ceil(bw_text + 132))
    bx0 = int((W - bw) / 2)
    # 그림자
    sh = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((bx0 - 6, by0 + 10, bx0 + bw + 6, by0 + bh + 22),
                                         radius=bh // 2, fill=(0, 0, 0, 120))
    sh = sh.filter(ImageFilter.GaussianBlur(18))
    base.alpha_composite(sh)
    d = D(base)
    d.rounded_rectangle((bx0, by0, bx0 + bw, by0 + bh), radius=bh // 2, fill=C_YELLOW)
    draw_segs(d, W / 2, by0 + bh / 2, segs, f_b, C_INK, C_BRAND_DARK, anchor="mm")
    log_box("hook.badge", (bx0, by0, bx0 + bw, by0 + bh))

    # 4) 보조 문구
    sub = hook.get("sub", "")
    if sub:
        sz, f_s, _ = fit_segs_size([parse_rich(sub)], 960, 29, 22, True)
        d = D(base)
        d.text((W / 2, by0 + bh + 34), sub, font=f_s, fill=(255, 255, 255, 178), anchor="mt")
        bb = d.textbbox((W / 2, by0 + bh + 34), sub, font=f_s, anchor="mt")
        log_box("hook.sub", bb)

    # 5) 우측 상단 제품 일러스트 배지 (선택)
    hcfg = (illus or {}).get("cuts", {}).get("hook")
    if hcfg is not None:
        diameter = float(hcfg.get("diameter", 160))
        isz = int(hcfg.get("size", int(round(diameter * 0.80))))
        cut = load_illustration(illus["src"], isz)
        icx = float(hcfg.get("cx", 922))
        icy = float(hcfg.get("cy", 370))
        draw_round_badge(base, cut, icx, icy, diameter,
                         outline=hcfg.get("outline", (191, 219, 254)),
                         outline_w=int(hcfg.get("outline_w", 5)),
                         label="hook.illustration")

    cap = build_caption_layer(hook.get("caption", []))
    return base, cap


def render_pick(date_label: str, pk: dict, illus: dict | None = None) -> tuple[Image.Image, dict]:
    global _CURRENT_CUT
    _CURRENT_CUT = "2.pick"
    base = make_background()
    draw_header(base, date_label)

    # 1) 상단 알약 "가성비 추천 1위"
    draw_pill(base, W / 2, 368, pk.get("pill", "가성비 추천 1위"), F(44, True), C_YELLOW, C_INK,
              pad_x=48, height=80, stroke=0, label="pick.pill")

    # 2) 흰색 카드
    card = (56, 438, 1024, 1212)
    shadow_card(base, card, radius=46, fill=C_CARD, shadow=(0, 16, 28, 105))
    d = D(base)
    cx0, cy0, cx1, cy1 = card
    pad = 52
    L, R = cx0 + pad, cx1 - pad  # 108 .. 972

    # 2컷 일러스트 배치: 카드 우측 열을 비워 두고 글자 폭을 그 왼쪽으로 제한한다
    pick_illus = None
    TR = R  # 텍스트 오른쪽 한계
    pcfg = (illus or {}).get("cuts", {}).get("pick")
    if pcfg is not None:
        cut = load_illustration(illus["src"], int(pcfg.get("size", 276)))
        cw, ch = cut.size
        gap = int(pcfg.get("gap", 24))
        TR = R - cw - gap
        icx = float(pcfg.get("cx", R - cw / 2))
        icy = float(pcfg.get("cy", cy0 + 282))
        pick_illus = (pcfg, cut, icx, icy)
        if pcfg.get("draw_behind", True):
            draw_illustration_piece(base, cut, icx, icy,
                                    halo=bool(pcfg.get("halo", True)),
                                    halo_color=tuple(pcfg.get("halo_color", (219, 234, 254))),
                                    halo_alpha=int(pcfg.get("halo_alpha", 150)),
                                    halo_pad=int(pcfg.get("halo_pad", 26)),
                                    shadow=bool(pcfg.get("shadow", True)),
                                    label="pick.illustration")
            d = D(base)

    # 행1: 좌측 배지 + 우측 리뷰 (일러스트가 있으면 무료배송 칩도 배지 옆에)
    bd = pk.get("badge", "")
    badge_end = L
    if bd:
        f_bd = F(31, True)
        bw = int(math.ceil(d.textlength(bd, font=f_bd) + 52))
        bh = 54
        d.rounded_rectangle((L, cy0 + 40, L + bw, cy0 + 40 + bh), radius=bh // 2, fill=C_BRAND)
        d.text((L + bw / 2, cy0 + 40 + bh / 2), bd, font=f_bd, fill=C_WHITE, anchor="mm")
        log_box("pick.badge", (L, cy0 + 40, L + bw, cy0 + 40 + bh))
        badge_end = L + bw
    rv = pk.get("review", "")
    if rv:
        f_r = F(30, True)
        d.text((R, cy0 + 67), rv, font=f_r, fill=C_INK_SOFT, anchor="rm")
        log_box("pick.review", d.textbbox((R, cy0 + 67), rv, font=f_r, anchor="rm"))

    ship = pk.get("ship", "")
    if ship and pick_illus is not None:
        f_sh = F(32, True)
        bw = int(math.ceil(d.textlength(ship, font=f_sh) + 46))
        bh = 54
        sx0 = badge_end + 14 if bd else L
        d.rounded_rectangle((sx0, cy0 + 40, sx0 + bw, cy0 + 40 + bh), radius=bh // 2, fill=(220, 252, 231))
        d.text((sx0 + bw / 2, cy0 + 40 + bh / 2), ship, font=f_sh, fill=(21, 128, 61), anchor="mm")
        log_box("pick.ship", (sx0, cy0 + 40, sx0 + bw, cy0 + 40 + bh))

    # 브랜드(작게) + 모델명(크게)
    y = cy0 + 118
    brand = pk.get("brand", "")
    if brand:
        f_br = F(38, True)
        d.text((L, y), brand, font=f_br, fill=(100, 116, 139), anchor="lt")
        log_box("pick.brand", d.textbbox((L, y), brand, font=f_br, anchor="lt"))
        y += 52
    model = pk.get("model", "")
    msz = 96
    f_m = F(msz, True)
    while d.textlength(model, font=f_m) + bold_stroke(msz) * 2 > (TR - L) and msz > 54:
        msz -= 4
        f_m = F(msz, True)
    mst = bold_stroke(msz)
    d.text((L, y), model, font=f_m, fill=C_INK, anchor="lt", stroke_width=mst,
           stroke_fill=C_INK if mst else None)
    bb = d.textbbox((L, y), model, font=f_m, anchor="lt", stroke_width=mst)
    log_box("pick.model", bb)
    y = bb[3] + 26

    # 가격 + 배송 칩
    price = pk.get("price", "")
    psz = 146
    f_p = F(psz, True)
    while d.textlength(price, font=f_p) + bold_stroke(psz) * 2 > (TR - L) and psz > 84:
        psz -= 6
        f_p = F(psz, True)
    pst = bold_stroke(psz)
    d = D(base)
    d.text((L, y), price, font=f_p, fill=C_BRAND, anchor="lt", stroke_width=pst,
           stroke_fill=C_BRAND if pst else None)
    bb = d.textbbox((L, y), price, font=f_p, anchor="lt", stroke_width=pst)
    log_box("pick.price", bb)

    right_y = y + 10
    if ship and pick_illus is None:
        f_sh = F(32, True)
        bw = int(math.ceil(d.textlength(ship, font=f_sh) + 46))
        bh = 54
        d.rounded_rectangle((R - bw, right_y, R, right_y + bh), radius=bh // 2, fill=(220, 252, 231))
        d.text((R - bw / 2, right_y + bh / 2), ship, font=f_sh, fill=(21, 128, 61), anchor="mm")
        log_box("pick.ship", (R - bw, right_y, R, right_y + bh))
        right_y += bh + 12

    # 가격 아래 노트(판매처·카드가 등)
    y_note = max(bb[3] + 12, right_y + 6)
    note = pk.get("note", "")
    if note:
        nsz = 29
        f_nt = F(nsz, True)
        while d.textlength(note, font=f_nt) > (TR - L) and nsz > 22:
            nsz -= 1
            f_nt = F(nsz, True)
        d.text((L, y_note), note, font=f_nt, fill=C_INK_SOFT, anchor="lt")
        log_box("pick.note", d.textbbox((L, y_note), note, font=f_nt, anchor="lt"))
        y_note = d.textbbox((L, y_note), note, font=f_nt, anchor="lt")[3] + 10

    # 구분선 + 스펙 타일 3개
    tiles = pk.get("tiles", [])[:3]
    tile_h = 160
    tiles_top = cy1 - 28 - tile_h
    div_y = min(tiles_top - 26, y_note + 12)
    d.line((L, div_y, R, div_y), fill=(219, 228, 246), width=2)
    if tiles:
        gap_t = 21
        tw = (R - L - gap_t * (len(tiles) - 1)) // len(tiles)
        for i, (lab, val) in enumerate(tiles):
            tx0 = L + i * (tw + gap_t)
            ty0 = tiles_top
            d.rounded_rectangle((tx0, ty0, tx0 + tw, ty0 + tile_h), radius=28, fill=C_TILE,
                                outline=C_TILE_LINE, width=2)
            f_l = F(27, True)
            d.text((tx0 + 24, ty0 + 26), lab, font=f_l, fill=(96, 112, 146), anchor="lt")
            log_box(f"pick.tile{i}.label", d.textbbox((tx0 + 24, ty0 + 26), lab, font=f_l, anchor="lt"))
            vsz = 38
            f_v = F(vsz, True)
            while d.textlength(val, font=f_v) > tw - 44 and vsz > 24:
                vsz -= 2
                f_v = F(vsz, True)
            d.text((tx0 + 24, ty0 + 82), val, font=f_v, fill=C_INK, anchor="lt")
            log_box(f"pick.tile{i}.value", d.textbbox((tx0 + 24, ty0 + 82), val, font=f_v, anchor="lt"))

    # 3) 카드 아래 배너 (짙은 남색 알약 + 노랑 테두리)
    banner = pk.get("banner", "")
    if banner:
        segs = parse_rich(banner)
        sz, f_bn, _ = fit_segs_size([segs], 960 - 76, 34, 24, True)
        tw_total = segs_width(segs, f_bn)
        bw = int(math.ceil(tw_total + 76))
        bh = 70
        bx0 = int((W - bw) / 2)
        by0 = 1240
        d.rounded_rectangle((bx0, by0, bx0 + bw, by0 + bh), radius=bh // 2, fill=(8, 16, 42, 200),
                            outline=(*C_YELLOW, 190), width=2)
        draw_segs(d, W / 2, by0 + bh / 2, segs, f_bn, (255, 248, 222), C_YELLOW, anchor="mm")
        log_box("pick.banner", (bx0, by0, bx0 + bw, by0 + bh))

    # 일러스트를 글자 앞에 그리지 않는 설정(draw_behind=False)이면 여기서 합성
    if pick_illus is not None and not pick_illus[0].get("draw_behind", True):
        pcfg2, cut2, icx2, icy2 = pick_illus
        draw_illustration_piece(base, cut2, icx2, icy2,
                                halo=bool(pcfg2.get("halo", True)),
                                halo_alpha=int(pcfg2.get("halo_alpha", 150)),
                                shadow=bool(pcfg2.get("shadow", True)),
                                label="pick.illustration")
        d = D(base)

    cap = build_caption_layer(pk.get("caption", []))
    return base, cap


def render_compare(date_label: str, cmp: dict) -> tuple[Image.Image, dict]:
    global _CURRENT_CUT
    _CURRENT_CUT = "3.compare"
    base = make_background()
    draw_header(base, date_label)
    d = D(base)

    # 1) 제목 + 부제
    title = cmp.get("title", "나머지 3종, 한눈에 비교")
    tsegs = parse_rich(title)
    sz, f_t, tst = fit_segs_size([tsegs], 960, 60, 40, True, bold_stroke)
    d = D(base)
    draw_segs(d, W / 2, 352, tsegs, f_t, C_WHITE, C_YELLOW, anchor="mm", stroke=tst)
    tw_total = segs_width(tsegs, f_t)
    log_box("cmp.title", (W / 2 - tw_total / 2, 352 - f_t.size * 0.6, W / 2 + tw_total / 2, 352 + f_t.size * 0.6))
    sub = cmp.get("sub", "")
    if sub:
        f_s = F(28, True)
        d.text((W / 2, 424), sub, font=f_s, fill=(*C_TEXT_DIM, 242), anchor="mm")
        log_box("cmp.sub", d.textbbox((W / 2, 424), sub, font=f_s, anchor="mm"))

    # 2) 카드 3장
    cards = (cmp.get("cards") or [])[:3]
    card_h, card_gap = 262, 22
    top = 472
    for i, c in enumerate(cards):
        y0 = top + i * (card_h + card_gap)
        y1 = y0 + card_h
        shadow_card(base, (56, y0, 1024, y1), radius=38, fill=C_CARD, shadow=(0, 8, 16, 80))
        d = D(base)
        tone = TONES.get(c.get("tone", "soft"), TONES["soft"])
        tag = c.get("tag", "")
        if tag:
            f_tag = F(32, True)
            bw = int(math.ceil(d.textlength(tag, font=f_tag) + 52))
            bh = 56
            d.rounded_rectangle((108, y0 + 30, 108 + bw, y0 + 30 + bh), radius=bh // 2, fill=tone["bg"])
            d.text((108 + bw / 2, y0 + 30 + bh / 2), tag, font=f_tag, fill=tone["tx"], anchor="mm")
            log_box(f"cmp{i}.tag", (108, y0 + 30, 108 + bw, y0 + 30 + bh))
        price = c.get("price", "")
        psz = 68
        f_p = F(psz, True)
        while d.textlength(price, font=f_p) + bold_stroke(psz) * 2 > 420 and psz > 44:
            psz -= 4
            f_p = F(psz, True)
        pst = bold_stroke(psz)
        d.text((972, y0 + 58), price, font=f_p, fill=C_BRAND, anchor="rm", stroke_width=pst,
               stroke_fill=C_BRAND if pst else None)
        pbb = d.textbbox((972, y0 + 58), price, font=f_p, anchor="rm", stroke_width=pst)
        log_box(f"cmp{i}.price", pbb)

        name = c.get("name", "")
        nsz = 56
        f_n = F(nsz, True)
        while d.textlength(name, font=f_n) + bold_stroke(nsz) * 2 > 864 and nsz > 36:
            nsz -= 2
            f_n = F(nsz, True)
        nst = bold_stroke(nsz)
        d.text((108, y0 + 112), name, font=f_n, fill=C_INK, anchor="lt", stroke_width=nst,
               stroke_fill=C_INK if nst else None)
        log_box(f"cmp{i}.name", d.textbbox((108, y0 + 112), name, font=f_n, anchor="lt", stroke_width=nst))

        spec = c.get("spec", "")
        if spec:
            ssz = 30
            f_s = F(ssz, True)
            while d.textlength(spec, font=f_s) > 864 and ssz > 20:
                ssz -= 1
                f_s = F(ssz, True)
            d.text((108, y0 + 192), spec, font=f_s, fill=C_INK_SOFT, anchor="lt")
            log_box(f"cmp{i}.spec", d.textbbox((108, y0 + 192), spec, font=f_s, anchor="lt"))

    cap = build_caption_layer(cmp.get("caption", []))
    return base, cap


def render_cta(date_label: str, cta: dict) -> tuple[Image.Image, dict]:
    global _CURRENT_CUT
    _CURRENT_CUT = "4.cta"
    base = make_background()
    draw_header(base, date_label)

    # 1) 로고 + 글로우
    lcx, lcy, lsz = W // 2, 448, 186
    glow = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((lcx - 150, lcy - 150, lcx + 150, lcy + 150), fill=(56, 189, 248, 110))
    glow = glow.filter(ImageFilter.GaussianBlur(56))
    base.alpha_composite(glow)
    base.alpha_composite(load_logo(lsz, 44), (lcx - lsz // 2, lcy - lsz // 2))
    log_box("cta.logo", (lcx - lsz / 2, lcy - lsz / 2, lcx + lsz / 2, lcy + lsz / 2))
    d = D(base)

    # 2) 헤드라인 3줄
    line1 = cta.get("line1", "전체 비교표 · 실구매 기준은")
    line2 = cta.get("line2", "SmartPick에서")
    line3 = cta.get("line3", "확인하세요!")

    sz1, f1, _ = fit_segs_size([parse_rich(line1)], 960, 52, 34, True)
    d.text((W / 2, 612), line1, font=f1, fill=(214, 228, 255), anchor="mt")
    bb1 = d.textbbox((W / 2, 612), line1, font=f1, anchor="mt")
    log_box("cta.line1", bb1)

    sz2 = 100
    f2 = F(sz2, True)
    while d.textlength(line2, font=f2) + bold_stroke(sz2) * 2 > 940 and sz2 > 60:
        sz2 -= 4
        f2 = F(sz2, True)
    y2 = bb1[3] + 26
    d.text((W / 2, y2), line2, font=f2, fill=C_YELLOW, anchor="mt", stroke_width=bold_stroke(sz2),
           stroke_fill=C_YELLOW if bold_stroke(sz2) else None)
    bb2 = d.textbbox((W / 2, y2), line2, font=f2, anchor="mt", stroke_width=bold_stroke(sz2))
    log_box("cta.line2", bb2)

    sz3 = 100
    f3 = F(sz3, True)
    while d.textlength(line3, font=f3) + bold_stroke(sz3) * 2 > 940 and sz3 > 60:
        sz3 -= 4
        f3 = F(sz3, True)
    y3 = bb2[3] + 12
    d.text((W / 2, y3), line3, font=f3, fill=C_WHITE, anchor="mt", stroke_width=bold_stroke(sz3),
           stroke_fill=C_WHITE if bold_stroke(sz3) else None)
    bb3 = d.textbbox((W / 2, y3), line3, font=f3, anchor="mt", stroke_width=bold_stroke(sz3))
    log_box("cta.line3", bb3)

    # 3) 프로필 링크 카드
    card = (96, 980, 984, 1188)
    shadow_card(base, card, radius=40, fill=C_CARD, shadow=(0, 14, 26, 100))
    d = D(base)
    cx0, cy0, cx1, cy1 = card
    label = cta.get("link_label", "프로필 링크")
    link = cta.get("link", SITE_URL)
    f_lb = F(31, True)
    lb_text = f"{label}  →  {SITE}"
    lw = int(math.ceil(d.textlength(lb_text, font=f_lb) + 56))
    lh = 54
    lx0 = int(W / 2 - lw / 2)
    ly0 = cy0 + 28
    d.rounded_rectangle((lx0, ly0, lx0 + lw, ly0 + lh), radius=lh // 2, fill=C_BRAND)
    d.text((W / 2, ly0 + lh / 2), lb_text, font=f_lb, fill=C_WHITE, anchor="mm")
    log_box("cta.link_label", (lx0, ly0, lx0 + lw, ly0 + lh))

    usz = 48
    f_u = F(usz, True)
    while d.textlength(link, font=f_u) > (cx1 - cx0 - 72) and usz > 30:
        usz -= 2
        f_u = F(usz, True)
    uy = ly0 + lh + (cy1 - (ly0 + lh)) / 2
    d.text((W / 2, uy), link, font=f_u, fill=C_BRAND, anchor="mm")
    log_box("cta.link", d.textbbox((W / 2, uy), link, font=f_u, anchor="mm"))

    # 4) 계정 핸들 알약 2개
    handles = cta.get("handles") or []
    if handles:
        f_h = F(27, True)
        gap = 14
        widths = [int(math.ceil(d.textlength(h, font=f_h) + 48)) for h in handles]
        total = sum(widths) + gap * (len(handles) - 1)
        hx = (W - total) / 2
        hy, hh = 1212, 54
        for h, wdt in zip(handles, widths):
            d.rounded_rectangle((hx, hy, hx + wdt, hy + hh), radius=hh // 2, fill=(8, 16, 44, 160),
                                outline=(255, 255, 255, 96), width=2)
            d.text((hx + wdt / 2, hy + hh / 2), h, font=f_h, fill=(226, 238, 255), anchor="mm")
            log_box("cta.handle", (hx, hy, hx + wdt, hy + hh))
            hx += wdt + gap

    # 5) 가격 기준 고지
    disc = cta.get("disclaimer", "")
    if disc:
        dsz, f_d, _ = fit_segs_size([parse_rich(disc)], 960, 24, 18, True)
        d.text((W / 2, 1292), disc, font=f_d, fill=(255, 255, 255, 158), anchor="mt")
        log_box("cta.disclaimer", d.textbbox((W / 2, 1292), disc, font=f_d, anchor="mt"))

    cap = build_caption_layer(cta.get("caption", []))
    return base, cap


# --------------------------------------------------------------------------- #
# 렌더링·인코딩·검증
# --------------------------------------------------------------------------- #
def render_frame(bases, caps, starts, durs, t: float) -> Image.Image:
    ci = max(0, min(len(bases) - 1, bisect_right(starts, t) - 1))
    local = t - starts[ci]
    img = bases[ci].convert("RGB")
    d = ImageDraw.Draw(img, "RGBA")
    draw_progress(d, starts, durs, t, ci)
    paste_caption(img, caps[ci], local)
    return img


def encode_video(out_mp4: Path, wav_path: Path, bases, caps, starts, durs, total: float):
    n_frames = int(round(total * FPS))
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0",
        "-i", str(wav_path),
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
        "-profile:v", "high", "-level", "4.2", "-r", str(FPS), "-g", str(FPS * 2),
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-shortest", str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for n in range(n_frames):
            t = n / FPS
            img = render_frame(bases, caps, starts, durs, t)
            proc.stdin.write(img.tobytes())
        proc.stdin.close()
    except BrokenPipeError:
        pass
    finally:
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        rc = proc.wait()
    if rc != 0:
        raise SystemExit(f"[오류] ffmpeg 인코딩 실패(rc={rc}): {stderr[:800]}")
    return n_frames


def probe_video(path: Path) -> dict:
    p = subprocess.run(
        [FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return json.loads(p.stdout)


def describe_probe(info: dict) -> list[str]:
    out = []
    v = next((s for s in info["streams"] if s.get("codec_type") == "video"), None)
    a = next((s for s in info["streams"] if s.get("codec_type") == "audio"), None)
    fmt = info.get("format", {})
    if v:
        out.append(f"video: {v.get('codec_name')} {v.get('profile', '')} {v.get('width')}x{v.get('height')} "
                   f"{v.get('pix_fmt')} {v.get('r_frame_rate')}fps frames={v.get('nb_frames')}")
    if a:
        out.append(f"audio: {a.get('codec_name')} {a.get('sample_rate')}Hz ch={a.get('channels')} "
                   f"dur={a.get('duration')}")
    out.append(f"format: {fmt.get('format_name')} duration={fmt.get('duration')}s size={int(fmt.get('size', 0)) / 1024:.0f}KB")
    return out


def validate_probe(info: dict, expect_min: float = 12.0, expect_max: float = 20.0) -> list[str]:
    problems = []
    v = next((s for s in info["streams"] if s.get("codec_type") == "video"), None)
    a = next((s for s in info["streams"] if s.get("codec_type") == "audio"), None)
    if not v:
        problems.append("비디오 스트림 없음")
    else:
        if (v.get("width"), v.get("height")) != (W, H):
            problems.append(f"해상도 불일치: {v.get('width')}x{v.get('height')}")
        if v.get("codec_name") != "h264":
            problems.append(f"비디오 코덱이 h264가 아님: {v.get('codec_name')}")
        num, den = (v.get("r_frame_rate") or "0/1").split("/")
        fps = float(num) / float(den or 1)
        if abs(fps - FPS) > 0.05:
            problems.append(f"프레임레이트 불일치: {fps:.2f}")
    if not a:
        problems.append("오디오 스트림 없음")
    elif a.get("codec_name") != "aac":
        problems.append(f"오디오 코덱이 aac가 아님: {a.get('codec_name')}")
    dur = float(info.get("format", {}).get("duration", 0) or 0)
    if not (expect_min <= dur <= expect_max):
        problems.append(f"길이 확인 필요: {dur:.2f}s (권장 {expect_min:.0f}~{expect_max:.0f}s)")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SmartPick 세로 쇼츠·릴스(1080x1920) 생성기 — edge_tts + Pillow + FFmpeg")
    ap.add_argument("slug", help="data/specs/<slug>.json 의 slug")
    ap.add_argument("--out", help="출력 MP4 경로 (기본: downloads/smartpick-<slug>-short.mp4)")
    ap.add_argument("--preview", help="대표 미리보기 PNG 경로 (기본: <out>-preview.png)")
    ap.add_argument("--voice", default=DEFAULT_VOICE, help=f"edge_tts 한국어 음성 (기본 {DEFAULT_VOICE})")
    ap.add_argument("--rate", default=DEFAULT_RATE, help=f"edge_tts 말하기 속도 (기본 {DEFAULT_RATE.replace('%', '%%')})")
    ap.add_argument("--frames", default="", help="검수용 프레임을 뽑을 초 목록 (쉼표 구분, 예: 1,5,10,14)")
    ap.add_argument("--illustration", help="합성할 제품 일러스트 이미지 경로 (대본 JSON illustration 설정 덮어씀)")
    ap.add_argument("--no-illustration", action="store_true", help="일러스트 합성 끄기")
    ap.add_argument("--dump-dir", help="검수 프레임 저장 폴더 (기본: tmp/smartpick_short/<slug>)")
    ap.add_argument("--preview-at", type=float, help="미리보기 PNG로 저장할 시각(초). 기본은 추천 1위 컷 중간")
    ap.add_argument("--gap", type=float, default=0.14, help="컷 사이 무음 간격(초)")
    ap.add_argument("--tail", type=float, default=0.32, help="마지막 컷 뒤 여운(초)")
    ap.add_argument("--keep-sil", type=float, default=0.20, help="긴 중간 쉼을 줄일 때 남기는 무음(초)")
    ap.add_argument("--min-sil", type=float, default=0.28, help="이 길이(초)를 넘는 쉼만 줄임")
    ap.add_argument("--no-verify-frames", action="store_true", help="검수 프레임 추출 생략")
    args = ap.parse_args(argv)
    _configure_console()
    missing = _missing_tools()
    if missing:
        raise SystemExit(
            "[오류] " + ", ".join(missing) + " 를 찾지 못했습니다."
            " (Windows: `winget install Gyan.FFmpeg` 설치 후 새 PowerShell 창에서 다시 실행)"
        )

    t0 = time.time()
    script, spec, meta = build_script(args.slug)
    slug = meta["slug"]
    out_mp4 = Path(args.out) if args.out else DEFAULT_DOWNLOAD_DIR / f"smartpick-{slug}-short.mp4"
    out_mp4 = out_mp4 if out_mp4.is_absolute() else (Path.cwd() / out_mp4)
    out_mp4 = out_mp4.resolve()
    preview_png = Path(args.preview) if args.preview else out_mp4.with_name(out_mp4.stem + "-preview.png")
    preview_png = (preview_png if preview_png.is_absolute() else (Path.cwd() / preview_png)).resolve()
    dump_dir = Path(args.dump_dir) if args.dump_dir else TMP_ROOT / slug
    dump_dir = (dump_dir if dump_dir.is_absolute() else (Path.cwd() / dump_dir)).resolve()
    cache_dir = TMP_ROOT / slug
    # --out / --preview 로 받은 상위 폴더가 없으면 미리 만든다(Windows 포함)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    preview_png.parent.mkdir(parents=True, exist_ok=True)

    print(f"[1/5] 대본 준비: {meta['title']}")
    print(f"      override: {meta['override_path'] or '없음(spec 자동 생성)'}")

    # ---- 1) 컷별 TTS + 오디오 다듬기 --------------------------------
    cut_keys = ["hook", "pick", "compare", "cta"]
    clips: list[np.ndarray] = []
    print("[2/5] edge_tts 음성 합성 + 무음 다듬기")
    for key in cut_keys:
        cut = script[key]
        tts_text = cut.get("tts") or ""
        if not tts_text.strip():
            raise SystemExit(f"[오류] {key} 컷의 내레이션(tts)이 비어 있습니다.")
        mp3 = synth_tts(tts_text, args.voice, args.rate, cache_dir)
        raw = decode_pcm(mp3)
        polished = polish_speech(raw, SR, min_sil=args.min_sil, keep_sil=args.keep_sil)
        clips.append(polished)
        print(f"      - {key:7s} raw {raw.size / SR:5.2f}s → 다듬음 {polished.size / SR:5.2f}s | {tts_text}")

    combined, starts, durs, total = build_timeline(clips, SR, gap=args.gap, tail=args.tail)
    combined, gain_db = normalize_peak(combined)
    wav_path = cache_dir / f"{slug}.wav"
    write_wav(wav_path, combined, SR)
    print(f"[3/5] 타임라인: 총 {total:.2f}s" + (f" (음량 +{gain_db:.1f}dB 정규화)" if gain_db > 0 else ""))
    for key, s, d in zip(cut_keys, starts, durs):
        print(f"      - {key:7s} {s:5.2f}s ~ {s + d:5.2f}s ({d:.2f}s)")

    # ---- 2) 컷별 베이스 이미지 + 자막 레이어 ------------------------
    print("[4/5] 프레임 드로잉")
    illus = None if args.no_illustration else parse_illustration_config(script, args.illustration)
    if illus:
        print(f"      일러스트: {illus['src']} → 컷 {', '.join(sorted(illus['cuts']))}")
    LAYOUT_LOG.clear()
    hook_base, hook_cap = render_hook(meta["date_label"], script["hook"], illus)
    pick_base, pick_cap = render_pick(meta["date_label"], script["pick"], illus)
    cmp_base, cmp_cap = render_compare(meta["date_label"], script["compare"])
    cta_base, cta_cap = render_cta(meta["date_label"], script["cta"])
    bases = [hook_base, pick_base, cmp_base, cta_base]
    caps = [hook_cap, pick_cap, cmp_cap, cta_cap]
    for i, (b, c) in enumerate(zip(bases, caps)):
        print(f"      - {cut_keys[i]:7s} 자막 {c['font_size']}px, 박스 {c['w']}x{c['h']} @ y={c['y']}..{c['y'] + c['h']}")

    problems = report_layout()
    if problems:
        print("      [레이아웃 경고]")
        for p in problems:
            print("       ·", p)
    else:
        print(f"      레이아웃 검증 통과: 요소 {len(LAYOUT_LOG)}개 모두 안전영역({SAFE_TOP}~{SAFE_BOTTOM}) 안, 겹침 없음")

    # ---- 3) 인코딩 ---------------------------------------------------
    print("[5/5] FFmpeg 인코딩")
    n_frames = encode_video(out_mp4, wav_path, bases, caps, starts, durs, total)
    info = probe_video(out_mp4)
    for line in describe_probe(info):
        print("      ", line)
    vproblems = validate_probe(info)
    for p in vproblems:
        print("      [영상 검증 경고]", p)
    if not vproblems:
        print("      영상 검증 통과: 1080x1920 / H.264 / AAC / 30fps")

    # ---- 4) 미리보기 PNG + 검수 프레임 --------------------------------
    if args.preview_at is not None:
        pt = args.preview_at
    else:
        pt = starts[1] + min(0.55, durs[1] * 0.35)  # 추천 1위 컷이 완전히 자리 잡은 시점
    preview_img = render_frame([b.convert("RGB") for b in bases], caps, starts, durs, pt)
    preview_png.parent.mkdir(parents=True, exist_ok=True)
    preview_img.save(preview_png)
    print(f"      미리보기: {preview_png} (t={pt:.2f}s)")

    if args.frames and not args.no_verify_frames:
        dump_dir.mkdir(parents=True, exist_ok=True)
        for token in args.frames.split(","):
            token = token.strip()
            if not token:
                continue
            try:
                ts = float(token)
            except ValueError:
                continue
            if ts >= total:
                ts = max(0.0, total - 0.05)
            im = render_frame([b.convert("RGB") for b in bases], caps, starts, durs, ts)
            fp = dump_dir / f"frame_{ts:05.2f}s.png"
            im.save(fp)
            print(f"      검수 프레임: {fp}")

    print(f"완료: {out_mp4}  ({total:.2f}s, {n_frames} frames, {time.time() - t0:.1f}s 소요)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
