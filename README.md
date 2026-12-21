# 가성비 팩트체크 · SmartPick

가성비 가전·생활용품을 **실제 스펙과 배송비 포함 총액**으로 대조해 비교하는 정적 웹사이트입니다.
GitHub Pages로 바로 서빙되며, AI(또는 사람)가 비교 글 데이터(JSON)를 하나 추가해 스크립트를 한 번 돌리면
글 페이지·메인 카드·매니페스트·사이트맵이 자동으로 갱신됩니다.

- 라이브 주소: **https://kimusongjun-sketch.github.io/**
- 저장소: https://github.com/kimusongjun-sketch/kimusongjun-sketch.github.io
- 1호 글: https://kimusongjun-sketch.github.io/posts/43inch-tv-under-200k.html

---

## 1. 폴더 구조

```
.
├── index.html                     # 메인 페이지 (히어로 · 최신 비교 글 카드 · 비교 원칙 · 운영 안내)
├── 404.html                       # 없는 주소 안내
├── robots.txt                     # 검색엔진 크롤링 허용 + sitemap 위치
├── sitemap.xml                    # 자동 재생성 (publish_post.py)
├── .nojekyll                      # GitHub Pages 가 Jekyll 처리 없이 정적 파일 그대로 서빙
├── posts/
│   └── 43inch-tv-under-200k.html  # 개별 글 페이지 (자동 생성)
├── assets/
│   ├── style.css                  # 공용 스타일 (색·간격은 :root 변수)
│   ├── main.js                    # 카테고리 필터 · 링크 복사 · 글 수 표시
│   ├── favicon.svg
│   ├── og-default.png             # 사이트 기본 공유(OG) 이미지 1200×630
│   └── og/<slug>.png              # 글별 공유(OG) 이미지
├── data/
│   ├── site.json                  # 사이트 이름·주소·설명
│   ├── posts.json                 # 글 목록 매니페스트 (자동 갱신)
│   ├── post-spec.template.json    # 새 글 스펙 템플릿 (복사해서 사용)
│   └── specs/
│       └── 43inch-tv-under-200k.json   # 1호 글 데이터 스펙
└── scripts/
    ├── publish_post.py            # ★ 글 발행 도구 (글 HTML · index 카드 · 매니페스트 · sitemap)
    ├── make_og.py                 # OG 공유 이미지 생성기 (Pillow 필요)
    ├── make_short.py              # ★ 15초 세로 쇼츠·릴스(1080×1920) 생성기 (edge_tts + Pillow + FFmpeg, 무료)
    └── shorts/<slug>.json         # 글별 쇼츠 대본·카피 덮어쓰기 (선택, 없으면 spec 자동 대본)
```

> `index.html` 의 `<!-- POSTS:START -->` ~ `<!-- POSTS:END -->` 사이는 스크립트가 관리합니다.
> 직접 고치지 말고 스펙 JSON 을 고친 뒤 스크립트를 다시 실행하세요.

---

## 2. 로컬 미리보기

```bash
cd kimusongjun-sketch.github.io
python3 -m http.server 8000
# 브라우저에서 http://localhost:8000 열기
```

---

## 3. 새 비교 글 추가하기 (AI 자동화용 표준 절차)

### ① 조사 → 스펙 JSON 작성
`data/post-spec.template.json` 을 복사해 `data/specs/<slug>.json` 을 만듭니다.

- `slug`: 영문 소문자·숫자·하이픈만. 예) `43inch-tv-under-200k`, `air-fryer-under-100k`
- `category_slug`: `tv` · `home` · `kitchen` · `digital` 중 하나(새 카테고리는 `assets/style.css` 의 `.cover-<slug>` 색을 추가, 없으면 `cover-default`).
- 모든 문장에는 **조회 날짜(`price_basis_date`)** 와 근거가 있어야 합니다.
- `**굵게**` 만 허용됩니다(그 외 HTML 태그는 이스케이프됨).
- 가격은 **배송비 포함 총액** 기준으로 통일하고, 제외한 모델은 `excluded` 에 이유와 함께 남깁니다.
- 제휴(쿠팡 파트너스 등) 링크가 없으므로 `ctas` 에는 실제 확인한 **일반 상품/가격비교 URL** 만 넣고, `cta_note`·`disclosure` 에 제휴 링크가 아님을 명시합니다.

### ② (선택) 공유 이미지 생성
```bash
python3 scripts/make_og.py <slug>
```
`assets/og/<slug>.png` 가 생성되고, 다음 발행 때 `og:image` 가 이 파일로 연결됩니다.
(Pillow 와 한글 폰트가 필요하며, 이 환경에는 이미 설치돼 있습니다.)

### ③ 발행
```bash
python3 scripts/publish_post.py data/specs/<slug>.json
# 검토 후 커밋·푸시까지 한 번에:
python3 scripts/publish_post.py data/specs/<slug>.json --commit --push
```

스크립트가 하는 일:
1. `posts/<slug>.html` 생성(또는 같은 slug 면 덮어쓰기 = 수정)
2. `data/posts.json` 갱신
3. `index.html` 의 `<!-- POSTS:START --> ~ <!-- POSTS:END -->` 카드 목록 재렌더링(최신순)
4. `sitemap.xml` 전체 재생성

### ④ 배포 확인
푸시 후 GitHub Pages 빌드에 1~2분 걸립니다.
```bash
gh api repos/kimusongjun-sketch/kimusongjun-sketch.github.io/pages --jq '.status, .html_url'
curl -I https://kimusongjun-sketch.github.io/posts/<slug>.html
```

### ⑤ 15초 쇼츠·릴스(1080×1920) 만들기 (선택 · 무료)
새 글 데이터(`data/specs/<slug>.json`)를 그대로 읽어 4컷(후킹 → 추천 1위 → 나머지 3종 → CTA) 세로 영상을 만듭니다.
`edge_tts` + `Pillow` + `ffmpeg` 만 쓰므로 유료 API·크레딧이 들지 않습니다.
```bash
# 1) scripts/shorts/<slug>.json 에 다듬은 내레이션·카피를 적는다(없으면 spec 자동 대본 · 뼈대용)
# 2) 렌더링 (영상·미리보기 PNG·검수 프레임 저장)
python3 scripts/make_short.py <slug> \
  --out ../downloads/smartpick-<slug>-short.mp4 \
  --preview ../downloads/smartpick-<slug>-short-preview.png \
  --frames 1,5,10,14 --dump-dir ../tmp/smartpick_short/<slug>
```
- 음성: `ko-KR-SunHiNeural`, rate `+20%`(기본). 컷 전환은 실제 오디오 길이에 맞춰 자동 동기화.
- 안전 영역: 상단 150px·하단 320px 여백을 비우고, 렌더링 후 텍스트 겹침·이탈을 자동 검사합니다.
- 유튜브·인스타 업로드는 하지 않습니다. 검수 프레임을 눈으로 확인한 뒤 컨펌 후 업로드합니다.

### ⑤ 검색엔진 등록 (최초 1회)
1. [Google Search Console](https://search.google.com/search-console) → 속성 추가 → **URL 접두어** `https://kimusongjun-sketch.github.io/`
2. 소유 확인: **HTML 태그** 방식을 고르면 주는 `<meta name="google-site-verification" ...>` 를 `index.html` 의 `<head>` 에 붙여 커밋·푸시(또는 **HTML 파일** 방식을 골라 받은 파일을 루트에 그대로 커밋).
3. **색인 → Sitemaps** 에 `sitemap.xml` 제출.
4. 네이버 서치어드바이저도 같은 방식으로 등록할 수 있습니다.

---

## 4. 수익화 슬롯 (아직 미적용 · 가짜 코드 없음)

### Google AdSense (승인 후)
광고 슬롯은 **빈 상태에서는 화면에 표시되지 않도록**(`.ad-slot:empty { display:none }`) 미리 파여 있습니다.

| 위치 | 파일 | 표시자 |
| --- | --- | --- |
| 메인 목록 하단 | `index.html` | `data-ad-slot="home-bottom"` |
| 글 상단 | `posts/<slug>.html` (템플릿: `scripts/publish_post.py`) | `data-ad-slot="article-top"` |
| 글 하단 | `posts/<slug>.html` (템플릿: `scripts/publish_post.py`) | `data-ad-slot="article-bottom"` |

승인 후에는 각 `div.ad-slot` 안에 AdSense 가 준 `<ins class="adsbygoogle" ...></ins>` 와
`<script>(adsbygoogle = window.adsbygoogle || []).push({});</script>` 를 붙여넣고,
`<head>` 에 AdSense 공통 스크립트를 추가하면 됩니다. (`posts/` 의 슬롯은 글 페이지 템플릿에도 같은 주석이 있어 새 글에도 자동 포함됩니다.)

### 제휴 링크 CTA (쿠팡 파트너스 등 가입 후)
각 모델 카드의 `<!-- [AFFILIATE CTA SLOT] -->` 주석 아래 `.cta-row` 버튼이 CTA 자리입니다.
- 현재: 11번가·다나와 **일반 상품 페이지** 링크만 있음(제휴 아님).
- 도입 후: 스펙 JSON 의 `ctas[].url` 을 제휴 링크로 바꾸고, `cta_note` 와 `disclosure` 에
  "이 링크를 통해 구매하면 일정 수수료를 받을 수 있습니다" 고지를 남기고 다시 발행합니다.
- 쿠팡 파트너스는 대가성 문구 표시가 의무이므로 버튼 근처에 고지를 빼먹지 않습니다.

---

## 5. 운영 원칙 (글 쓸 때 지킬 것)

- 가격은 **조회 날짜**를 반드시 표시하고, "배송비 포함 총액" 기준임을 밝힙니다.
- 제목의 홍보 문구(예: '4K')가 아니라 **상세 스펙표**를 근거로 씁니다.
- 직접 측정하지 않은 내용을 "실측"이라고 쓰지 않습니다. (1호 글은 "판매처·가격비교 공개 스펙 교차 대조"라고 명시)
- 장점과 **아쉬운 점·주의사항**을 같은 비중으로 씁니다.
- 확인하지 못한 항목은 지어내지 않고 `—` 또는 "확인하지 못함"으로 적습니다.
- 제휴 링크·광고가 없을 때는 없다고 밝힙니다.

---

## 6. 디자인·설정 바꾸기

- 사이트 이름·주소·설명: `data/site.json`
- 색·글꼴·여백: `assets/style.css` 맨 위 `:root` 변수
- 글 템플릿(HTML 구조·광고 주석): `scripts/publish_post.py` 의 `render_post()`
- 메인 페이지 문구·비교 원칙: `index.html` (단, `POSTS:START~END` 블록은 스크립트 관리 영역)
