#!/usr/bin/env python3
"""SmartPick(가성비 팩트체크) 정적 사이트 발행 도구.

비교 글 1편의 데이터 스펙(JSON)을 받아 다음을 한 번에 처리한다.
  1) posts/<slug>.html  — 개별 글 페이지 생성
  2) data/posts.json    — 사이트 매니페스트(글 목록) 갱신
  3) index.html         — <!-- POSTS:START --> ~ <!-- POSTS:END --> 카드 목록 재렌더링
  4) sitemap.xml        — 전체 재생성

사용법 (저장소 루트에서):
    python3 scripts/publish_post.py data/specs/43inch-tv-under-200k.json
    python3 scripts/publish_post.py data/specs/<slug>.json --commit --push

새 글을 추가하는 방법은 README.md 의 "새 비교 글 추가하기"를 참고.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE_JSON = ROOT / "data" / "site.json"
POSTS_JSON = ROOT / "data" / "posts.json"
INDEX_HTML = ROOT / "index.html"
POSTS_DIR = ROOT / "posts"
SITEMAP = ROOT / "sitemap.xml"

COVER_CLASSES = {"tv", "home", "kitchen", "digital"}
BADGE_TONES = {
    "brand": "badge-brand",
    "soft": "badge-soft",
    "accent": "badge-accent",
    "good": "badge-good",
    "muted": "badge-muted",
}
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,80}$")


# ---------------------------------------------------------------------------
# 유틸
# ---------------------------------------------------------------------------
def esc(text) -> str:
    """HTML 텍스트용 이스케이프 (+ **굵게**만 허용)."""
    s = html.escape(str(text), quote=False)
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)


def attr(text) -> str:
    return html.escape(str(text), quote=True)


def badge(text: str, tone: str = "muted") -> str:
    cls = BADGE_TONES.get(tone, "badge-muted")
    return f'<span class="badge {cls}">{esc(text)}</span>'


def load_json(path: Path, default=None):
    if not path.exists():
        if default is not None:
            return default
        raise SystemExit(f"[오류] 파일이 없습니다: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------------------
# 글 페이지 렌더링
# ---------------------------------------------------------------------------
def render_ld_json(spec: dict, site: dict, url: str, og_url: str) -> str:
    data = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": spec["title"],
        "description": spec["excerpt"],
        "inLanguage": site.get("language", "ko-KR"),
        "datePublished": spec["published_at"],
        "dateModified": spec.get("updated_at") or spec["published_at"],
        "mainEntityOfPage": {"@type": "WebPage", "@id": url},
        "url": url,
        "image": og_url,
        "keywords": ", ".join(spec.get("keywords", [])),
        "author": {"@type": "Organization", "name": site["short_name"], "url": site["url"] + "/"},
        "publisher": {
            "@type": "Organization",
            "name": site["short_name"],
            "logo": {"@type": "ImageObject", "url": site["url"] + "/assets/favicon.svg"},
        },
    }
    return json.dumps(data, ensure_ascii=False, indent=2).replace("</", "<\\/")


def render_tldr(spec: dict) -> str:
    items = "\n".join(f"          <li>{esc(x)}</li>" for x in spec.get("tldr", []))
    return f"""      <section class="tldr" aria-labelledby="tldr-title">
        <h2 id="tldr-title"><span aria-hidden="true">⚡</span> 한 줄 요약</h2>
        <ul class="tldr-list">
{items}
        </ul>
      </section>"""


def render_picks(spec: dict) -> str:
    cards = []
    for p in spec.get("picks", []):
        feat = " is-featured" if p.get("featured") else ""
        cards.append(
            f"""          <article class="pick-card{feat}">
            {badge(p.get("badge", "픽"), p.get("tone", "soft"))}
            <h3 class="pick-name">{esc(p["name"])}</h3>
            <p class="pick-price">{esc(p["price"])}</p>
            <p class="pick-note">{esc(p.get("note", ""))}</p>
            <p class="pick-why">{esc(p.get("why", ""))}</p>
          </article>"""
        )
    return f"""      <section aria-labelledby="picks-title">
        <div class="section-head">
          <div>
            <h2 id="picks-title">추천 픽</h2>
            <p class="section-sub">상황별로 먼저 볼 만한 모델</p>
          </div>
        </div>
        <div class="pick-grid">
{chr(10).join(cards)}
        </div>
      </section>"""


def render_table(spec: dict) -> str:
    table = spec.get("table")
    if not table:
        return ""
    cols = table.get("columns", [])
    head = "\n".join(f"              <th scope=\"col\">{esc(c)}</th>" for c in cols)
    rows_html = []
    ncols = len(cols)
    for row in table.get("rows", []):
        if isinstance(row, dict):
            cells = row.get("cells", [])
            highlight = bool(row.get("highlight"))
            rank = row.get("rank", "")
        else:
            cells, highlight, rank = row, False, ""
            cells = list(cells)
        cls = ' class="is-highlight"' if highlight else ""
        first = cells[0] if cells else ""
        rank_html = f'<span class="rank-tag">{esc(rank)}</span>' if rank else ""
        tds = []
        for i, cell in enumerate(cells[1:], start=1):
            is_price = (i == ncols - 1)
            c = ' class="price"' if is_price else ""
            tds.append(f"              <td{c}>{esc(cell)}</td>")
        rows_html.append(
            f'            <tr{cls}>\n              <th scope="row">{rank_html}{esc(first)}</th>\n'
            + "\n".join(tds)
            + "\n            </tr>"
        )
    footnote = table.get("footnote", "")
    footnote_html = f'        <p class="footnote">{esc(footnote)}</p>' if footnote else ""
    return f"""      <section id="compare" aria-labelledby="compare-title">
        <div class="section-head">
          <div>
            <h2 id="compare-title">한눈에 비교표</h2>
            <p class="section-sub">{esc(table.get("subtitle", "배송비 포함 총액 기준"))}</p>
          </div>
        </div>
        <div class="table-wrap">
          <table class="compare-table">
            <caption class="sr-only">{esc(table.get("caption", spec["title"]))}</caption>
            <thead>
              <tr>
{head}
              </tr>
            </thead>
            <tbody>
{chr(10).join(rows_html)}
            </tbody>
          </table>
        </div>
{footnote_html}
      </section>"""


def render_items(spec: dict) -> str:
    blocks = []
    for it in spec.get("items", []):
        base_badges = "".join(badge(b.get("text", ""), b.get("tone", "soft")) for b in it.get("badges", []))
        specs = "\n".join(
            f"          <div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in it.get("specs", [])
        )
        pros = "\n".join(f"              <li>{esc(x)}</li>" for x in it.get("pros", []))
        cons = "\n".join(f"              <li>{esc(x)}</li>" for x in it.get("cons", []))
        ctas = []
        for c in it.get("ctas", []):
            style = "btn-primary" if c.get("style", "primary") == "primary" else "btn-ghost"
            ctas.append(
                f'          <a class="btn {style}" href="{attr(c["url"])}" target="_blank" rel="noopener">'
                f'{esc(c["label"])} <span aria-hidden="true">↗</span></a>'
            )
        feat = " is-featured" if it.get("featured") else ""
        cta_note = it.get("cta_note", "")
        note_html = f'\n        <p class="cta-note">{esc(cta_note)}</p>' if cta_note else ""
        blocks.append(
            f"""        <article class="model-card{feat}" id="model-{attr(it["id"])}">
        <header class="model-head">
          <div class="model-rank" aria-hidden="true">{int(it.get("rank", 0))}</div>
          <div class="model-title">
            <div class="badge-row">{base_badges}</div>
            <h3>{esc(it["name"])}</h3>
            <p class="model-price"><strong>{esc(it["price"])}</strong><span>{esc(it.get("price_note", ""))}</span></p>
          </div>
        </header>
        <p class="model-summary">{esc(it.get("summary", ""))}</p>
        <dl class="spec-grid">
{specs}
        </dl>
        <div class="pros-cons">
          <div class="pros">
            <h4><span aria-hidden="true">👍</span> 장점</h4>
            <ul>
{pros}
            </ul>
          </div>
          <div class="cons">
            <h4><span aria-hidden="true">👎</span> 아쉬운 점</h4>
            <ul>
{cons}
            </ul>
          </div>
        </div>
        <!-- [AFFILIATE CTA SLOT] 쿠팡 파트너스 등 제휴 링크를 도입하면 아래 버튼의 href를 제휴 링크로 바꾸고
             cta_note에 제휴 고지("이 링크를 통해 구매하면 수수료를 받을 수 있습니다")를 남기세요.
             현재 버튼은 일반 판매처·가격비교 링크(제휴 아님)입니다. -->
        <div class="cta-row" data-cta="product-links">
{chr(10).join(ctas)}
        </div>{note_html}
      </article>"""
        )
    return f"""      <section id="models" aria-labelledby="models-title">
        <div class="section-head">
          <div>
            <h2 id="models-title">모델별 상세 비교</h2>
            <p class="section-sub">가격·스펙·장단점을 같은 순서로 정리했습니다</p>
          </div>
        </div>
{chr(10).join(blocks)}
      </section>"""


def render_cautions(spec: dict) -> str:
    cards = []
    for c in spec.get("cautions", []):
        warn = " is-warn" if c.get("warn") else ""
        cards.append(
            f"""          <article class="caution-card{warn}">
            <h3>{esc(c["title"])}</h3>
            <p>{esc(c["body"])}</p>
          </article>"""
        )
    excluded_html = ""
    ex = spec.get("excluded")
    if ex and ex.get("rows"):
        rows = []
        for r in ex["rows"]:
            link = ""
            if r.get("url"):
                link = f' (<a href="{attr(r["url"])}" target="_blank" rel="noopener">가격 비교 보기</a>)'
            rows.append(
                f"            <li><strong>{esc(r['name'])}</strong> — {esc(r['price'])} · {esc(r['reason'])}{link}</li>"
            )
        excluded_html = f"""
        <div class="excluded">
          <h3>{esc(ex.get("title", "이번 비교에서 제외한 모델"))}</h3>
          <p>{esc(ex.get("intro", ""))}</p>
          <ul>
{chr(10).join(rows)}
          </ul>
        </div>"""
    return f"""      <section id="cautions" aria-labelledby="cautions-title">
        <div class="section-head">
          <div>
            <h2 id="cautions-title">구매 전 꼭 확인하세요</h2>
            <p class="section-sub">같은 가격대에서 놓치기 쉬운 함정 {len(cards)}가지</p>
          </div>
        </div>
        <div class="caution-grid">
{chr(10).join(cards)}
        </div>{excluded_html}
      </section>"""


def render_references(spec: dict) -> str:
    refs = []
    for r in spec.get("references", []):
        refs.append(
            f'          <li><span class="ref-label">{esc(r.get("source", "출처"))}</span>'
            f'<a href="{attr(r["url"])}" target="_blank" rel="noopener">{esc(r["label"])}</a></li>'
        )
    if not refs:
        return ""
    return f"""      <section id="references" aria-labelledby="refs-title">
        <div class="section-head">
          <div>
            <h2 id="refs-title">참고 링크 · 출처</h2>
            <p class="section-sub">가격·스펙 확인에 사용한 페이지 (조회일 {esc(spec.get("price_basis_date", ""))})</p>
          </div>
        </div>
        <ul class="ref-list">
{chr(10).join(refs)}
        </ul>
      </section>"""


def render_post(spec: dict, site: dict) -> str:
    slug = spec["slug"]
    site_url = site["url"].rstrip("/")
    page_url = f"{site_url}/posts/{slug}.html"
    og_rel = f"assets/og/{slug}.png"
    og_url = f"{site_url}/{og_rel}" if (ROOT / og_rel).exists() else f"{site_url}/assets/og-default.png"

    site_name = site["name"]
    year = date.today().year
    repo_url = site.get("repo_url", "#")

    ld = render_ld_json(spec, site, page_url, og_url)
    cat = spec.get("category", "비교")
    updated = spec.get("updated_at") or spec["published_at"]

    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(spec["title"])} | {esc(site_name)}</title>
  <meta name="description" content="{attr(spec["excerpt"])}">
  <link rel="canonical" href="{attr(page_url)}">
  <meta name="robots" content="index,follow,max-image-preview:large">
  <meta name="theme-color" content="#1d4ed8">
  <meta name="author" content="SmartPick">

  <meta property="og:type" content="article">
  <meta property="og:site_name" content="{attr(site_name)}">
  <meta property="og:title" content="{attr(spec["title"])}">
  <meta property="og:description" content="{attr(spec["excerpt"])}">
  <meta property="og:url" content="{attr(page_url)}">
  <meta property="og:locale" content="ko_KR">
  <meta property="og:image" content="{attr(og_url)}">
  <meta property="article:published_time" content="{attr(spec["published_at"])}">
  <meta property="article:modified_time" content="{attr(updated)}">
  <meta name="twitter:card" content="summary_large_image">

  <link rel="icon" href="../assets/favicon.svg" type="image/svg+xml">
  <link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css">
  <link rel="stylesheet" href="../assets/style.css">

  <script type="application/ld+json">
{ld}
  </script>
</head>
<body id="top" class="page-post">
  <a class="skip-link" href="#main">본문 바로가기</a>

  <header class="site-header">
    <div class="inner">
      <a class="brand" href="../index.html" aria-label="{attr(site_name)} 홈">
        <span class="brand-mark" aria-hidden="true">S</span>
        <span class="brand-text">
          <span class="brand-name">SmartPick</span>
          <span class="brand-sub">가성비 팩트체크</span>
        </span>
      </a>
      <nav class="site-nav" aria-label="사이트 메뉴">
        <a href="../index.html">비교 글</a>
        <a href="../index.html#method">비교 원칙</a>
        <a href="../index.html#disclosure">운영 안내</a>
      </nav>
    </div>
  </header>

  <main id="main">
    <article class="post">
      <header class="post-hero">
        <div class="inner">
          <nav class="breadcrumb" aria-label="현재 위치">
            <a href="../index.html">홈</a>
            <span aria-hidden="true">›</span>
            <span>{esc(cat)}</span>
          </nav>
          <div class="eyebrow-row">
            {badge(spec.get("eyebrow", cat), "brand")}
            {badge("가격 기준 " + spec.get("price_basis_date", spec["published_at"]), "accent")}
          </div>
          <h1>{esc(spec["title"])}</h1>
          <p class="post-lede">{esc(spec.get("lede", spec["excerpt"]))}</p>
          <div class="post-meta">
            <span>발행 <time datetime="{attr(spec["published_at"])}">{esc(spec["published_at"])}</time></span>
            <span class="dot" aria-hidden="true">·</span>
            <span>업데이트 <time datetime="{attr(updated)}">{esc(updated)}</time></span>
            <span class="dot" aria-hidden="true">·</span>
            <span>읽는 시간 약 {int(spec.get("read_minutes", 5))}분</span>
            <button type="button" class="copy-btn" data-copy-link>링크 복사</button>
          </div>
        </div>
      </header>

      <div class="inner post-body">
        <!-- ============================================================================
             [AD SLOT] 글 상단 배너 (Google AdSense 승인 후 사용)
             사용법: 승인 후 받은 <ins class="adsbygoogle" ...></ins> 와
             <script>(adsbygoogle = window.adsbygoogle || []).push({{}});</script> 코드를
             아래 div.ad-slot 안에 그대로 붙여넣으면 됩니다. 비어 있는 동안은 표시되지 않습니다.
             ============================================================================ -->
        <div class="ad-slot" data-ad-slot="article-top"></div>

{render_tldr(spec)}

{render_picks(spec)}

{render_table(spec)}

{render_items(spec)}

{render_cautions(spec)}

        <!-- ============================================================================
             [AD SLOT] 글 하단 배너 (Google AdSense 승인 후 사용)
             위 상단 슬롯과 같은 방법으로 광고 코드를 아래 div 안에 붙여넣으면 됩니다.
             ============================================================================ -->
        <div class="ad-slot" data-ad-slot="article-bottom"></div>

{render_references(spec)}

        <aside class="disclosure" role="note" aria-labelledby="disclosure-title">
          <h2 id="disclosure-title">가격 · 광고 안내</h2>
          <p>{esc(spec.get("disclosure", "가격은 표시한 조회일 기준이며, 판매처 쿠폰·회원 등급·재고에 따라 달라질 수 있습니다. 결제 전 판매처 결제창에서 최종 금액과 배송비를 확인하세요."))}</p>
        </aside>

        <nav class="post-nav" aria-label="다른 글">
          <a class="btn btn-ghost" href="../index.html"><span aria-hidden="true">←</span> 비교 글 목록으로</a>
        </nav>
      </div>
    </article>
  </main>

  <footer class="site-footer">
    <div class="inner">
      <div>
        <p class="footer-brand">{esc(site_name)}</p>
        <p>{esc(site.get("tagline", ""))}</p>
      </div>
      <nav aria-label="푸터 메뉴">
        <a href="../index.html">비교 글</a>
        <a href="../index.html#method">비교 원칙</a>
        <a href="../index.html#disclosure">운영 안내</a>
        <a href="{attr(repo_url)}" rel="noopener">GitHub</a>
      </nav>
      <p class="copyright">© {year} SmartPick. 가격은 각 조회 시점 기준이며 변동될 수 있습니다.</p>
    </div>
  </footer>

  <script src="../assets/main.js" defer></script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# 메인 카드 목록 · 매니페스트 · 사이트맵
# ---------------------------------------------------------------------------
def render_card(post: dict) -> str:
    slug = post["category_slug"]
    cover = f"cover-{slug}" if slug in COVER_CLASSES else "cover-default"
    emoji = post.get("emoji", "🛒")
    url = post["url"]
    return f"""          <article class="post-card" data-category="{attr(post["category_slug"])}" data-category-label="{attr(post["category"])}">
            <a class="post-cover {cover}" href="{attr(url)}" aria-hidden="true" tabindex="-1">
              <span class="cover-emoji">{esc(emoji)}</span>
              <span class="cover-badge">{esc(post["category"])}</span>
            </a>
            <div class="post-card-body">
              <div class="badge-row">
                {badge(post["category"], "soft")}
                {badge("가격 기준 " + post.get("price_basis_date", post["published_at"]), "muted")}
              </div>
              <h3 class="post-card-title"><a href="{attr(url)}">{esc(post["title"])}</a></h3>
              <p class="post-card-excerpt">{esc(post["excerpt"])}</p>
              <p class="post-card-meta"><time datetime="{attr(post["published_at"])}">{esc(post["published_at"])}</time> · 읽는 시간 약 {int(post.get("read_minutes", 5))}분</p>
              <div class="post-card-foot"><a class="text-link" href="{attr(url)}">비교 글 보기</a></div>
            </div>
          </article>"""


def rebuild_index(posts: list[dict]) -> None:
    index = INDEX_HTML.read_text(encoding="utf-8")
    ordered = sorted(enumerate(posts), key=lambda t: (t[1]["published_at"], t[0]), reverse=True)
    cards = "\n".join(render_card(p) for _, p in ordered)
    block = f"<!-- POSTS:START -->\n{cards}\n          <!-- POSTS:END -->"
    pattern = re.compile(r"<!-- POSTS:START -->.*?<!-- POSTS:END -->", re.S)
    if not pattern.search(index):
        raise SystemExit("[오류] index.html 에서 <!-- POSTS:START --> ~ <!-- POSTS:END --> 표시를 찾지 못했습니다.")
    new_index = pattern.sub(lambda _m: block, index, count=1)
    write_text(INDEX_HTML, new_index)


def rebuild_sitemap(posts: list[dict], site: dict) -> None:
    site_url = site["url"].rstrip("/")
    latest = max([p["updated_at"] or p["published_at"] for p in posts] + [date.today().isoformat()])
    entries = [
        f"""  <url>
    <loc>{site_url}/</loc>
    <lastmod>{esc(latest)}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>"""
    ]
    ordered = sorted(enumerate(posts), key=lambda t: (t[1]["published_at"], t[0]), reverse=True)
    for _, p in ordered:
        lastmod = p.get("updated_at") or p["published_at"]
        entries.append(
            f"""  <url>
    <loc>{site_url}/posts/{esc(p["slug"])}.html</loc>
    <lastmod>{esc(lastmod)}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.8</priority>
  </url>"""
        )
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(entries) + "\n</urlset>\n"
    write_text(SITEMAP, xml)


# ---------------------------------------------------------------------------
# 검증 · 메인
# ---------------------------------------------------------------------------
def validate_spec(spec: dict) -> None:
    for key in ("slug", "title", "excerpt", "published_at", "category", "category_slug"):
        if not spec.get(key):
            raise SystemExit(f"[오류] 스펙에 '{key}' 값이 필요합니다.")
    if not SLUG_RE.match(spec["slug"]):
        raise SystemExit("[오류] slug 는 영문 소문자·숫자·하이픈만 쓸 수 있습니다. 예: 43inch-tv-under-200k")
    if not spec.get("picks") or not spec.get("items"):
        raise SystemExit("[오류] picks 와 items 는 각각 1개 이상 필요합니다.")


def run_git(args: list[str]) -> int:
    proc = subprocess.run(["git", *args], cwd=str(ROOT), text=True, capture_output=True)
    if proc.stdout.strip():
        print(proc.stdout.strip())
    if proc.stderr.strip():
        print(proc.stderr.strip(), file=sys.stderr)
    return proc.returncode


def main() -> None:
    parser = argparse.ArgumentParser(description="SmartPick 비교 글 발행")
    parser.add_argument("spec", help="글 스펙 JSON 경로 (예: data/specs/43inch-tv-under-200k.json)")
    parser.add_argument("--commit", action="store_true", help="변경 파일을 git commit")
    parser.add_argument("--push", action="store_true", help="( --commit 포함 ) git push origin main")
    args = parser.parse_args()

    site = load_json(SITE_JSON)
    spec = load_json(Path(args.spec) if Path(args.spec).is_absolute() else ROOT / args.spec)
    validate_spec(spec)

    slug = spec["slug"]
    updated = spec.get("updated_at") or spec["published_at"]

    # 1) 글 HTML
    post_path = POSTS_DIR / f"{slug}.html"
    write_text(post_path, render_post(spec, site))

    # 2) 매니페스트
    posts = load_json(POSTS_JSON, default=[])
    entry = {
        "slug": slug,
        "title": spec["title"],
        "excerpt": spec["excerpt"],
        "category": spec["category"],
        "category_slug": spec["category_slug"],
        "emoji": spec.get("emoji", "🛒"),
        "published_at": spec["published_at"],
        "updated_at": updated,
        "price_basis_date": spec.get("price_basis_date", spec["published_at"]),
        "read_minutes": int(spec.get("read_minutes", 5)),
        "url": f"posts/{slug}.html",
    }
    replaced = False
    for i, p in enumerate(posts):
        if p.get("slug") == slug:
            posts[i] = entry
            replaced = True
            break
    if not replaced:
        posts.append(entry)
    write_text(POSTS_JSON, json.dumps(posts, ensure_ascii=False, indent=2) + "\n")

    # 3) 메인 카드 목록 · 4) 사이트맵
    rebuild_index(posts)
    rebuild_sitemap(posts, site)

    print(f"✔ 글 생성: posts/{slug}.html")
    print(f"✔ 매니페스트 갱신: data/posts.json (총 {len(posts)}편)")
    print("✔ 메인 카드 목록 갱신: index.html")
    print("✔ 사이트맵 재생성: sitemap.xml")

    if args.push:
        args.commit = True
    if args.commit:
        rc = run_git(["add", "-A"])
        if rc != 0:
            raise SystemExit("[오류] git add 실패")
        rc = run_git(["commit", "-m", f"post: {spec['title']}"])
        if rc != 0:
            print("[알림] 커밋할 변경이 없거나 커밋에 실패했습니다.")
        elif args.push:
            rc = run_git(["push", "-u", "origin", "main"])
            if rc != 0:
                raise SystemExit("[오류] git push 실패")


if __name__ == "__main__":
    main()
