#!/usr/bin/env python3
"""SmartPick 쇼츠 자동 렌더링 워커 (Windows 노트북용).

GitHub 저장소를 주기적으로 `git pull --ff-only` 해서 새로 올라온
`scripts/shorts/<slug>.json` 을 찾고, 아직 렌더링되지 않은 쇼츠를
`scripts/make_short.py` 로 렌더링해 저장소 안 `output/<slug>.mp4` 에 모아 둔다.
유튜브·인스타 업로드는 하지 않는다.

사용법
------
    # 3분마다 확인, 새 쇼츠가 있으면 렌더링 (Ctrl+C 로 종료)
    python scripts/laptop_worker.py

    # 한 번만 확인·렌더링하고 종료
    python scripts/laptop_worker.py --once

    # 확인 주기 변경(초)
    python scripts/laptop_worker.py --interval 300

동작
----
1. 저장소 루트에서 `git pull --ff-only` (네트워크 오류면 경고만 찍고 계속)
2. `scripts/shorts/*.json` 을 이름순으로 돌며, `data/specs/<slug>.json` 이 있고
   `output/<slug>.mp4` 가 아직 없으면 make_short.py 실행
   → output/<slug>.mp4 · output/<slug>-preview.png · tmp/smartpick_short/<slug>/
3. 성공: `[완료] output/<slug>.mp4 생성됨` / 실패: 오류 출력 후 다음 항목으로
4. `--once` 가 아니면 interval 초 기다렸다가 반복
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
SHORTS_DIR = SCRIPT_DIR / "shorts"
SPECS_DIR = REPO_ROOT / "data" / "specs"
OUTPUT_DIR = REPO_ROOT / "output"
TMP_DIR = REPO_ROOT / "tmp" / "smartpick_short"
MAKE_SHORT = SCRIPT_DIR / "make_short.py"

DEFAULT_INTERVAL = 180  # 3분


def log(msg: str) -> None:
    print(msg, flush=True)


def git_pull() -> None:
    """저장소를 ff-only 로 당긴다. 실패해도 워커는 계속 돈다."""
    try:
        p = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "pull", "--ff-only"],
            capture_output=True, timeout=120,
        )
    except FileNotFoundError:
        log("[경고] git 을 찾지 못했습니다. 이번 주기는 pull 없이 진행합니다.")
        return
    except subprocess.TimeoutExpired:
        log("[경고] git pull 이 120초 안에 끝나지 않았습니다. pull 없이 진행합니다.")
        return
    out = (p.stdout or b"").decode("utf-8", "replace").strip()
    err = (p.stderr or b"").decode("utf-8", "replace").strip()
    if p.returncode == 0:
        if out:
            log("[pull] " + out.replace("\n", "\n       "))
        else:
            log("[pull] 변경 없음")
    else:
        log(f"[경고] git pull 실패(rc={p.returncode}) — 현재 파일로 계속 진행합니다.")
        if err or out:
            log((err or out).replace("\n", "\n       "))


def pending_shorts() -> list[str]:
    """렌더링할 slug 목록: shorts/<slug>.json 과 specs/<slug>.json 이 있고 output/<slug>.mp4 가 없는 것."""
    todo: list[str] = []
    if not SHORTS_DIR.is_dir():
        return todo
    for short_json in sorted(SHORTS_DIR.glob("*.json")):
        slug = short_json.stem
        if not (SPECS_DIR / f"{slug}.json").is_file():
            log(f"[건너뜀] {slug}: data/specs/{slug}.json 이 없습니다.")
            continue
        if (OUTPUT_DIR / f"{slug}.mp4").is_file():
            continue
        todo.append(slug)
    return todo


def render(slug: str) -> bool:
    """make_short.py 로 한 편을 렌더링한다. 성공 여부를 돌려준다."""
    out_rel = f"output/{slug}.mp4"
    preview_rel = f"output/{slug}-preview.png"
    dump_rel = f"tmp/smartpick_short/{slug}"
    cmd = [
        sys.executable, str(MAKE_SHORT), slug,
        "--out", out_rel,
        "--preview", preview_rel,
        "--dump-dir", dump_rel,
    ]
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    log(f"[렌더링 시작] {slug}")
    try:
        p = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env)
    except FileNotFoundError as e:
        log(f"[오류] {slug}: make_short.py 를 실행하지 못했습니다: {e}")
        return False
    if p.returncode != 0:
        log(f"[오류] {slug}: 렌더링 실패 (exit code {p.returncode})")
        return False
    if not (OUTPUT_DIR / f"{slug}.mp4").is_file():
        log(f"[오류] {slug}: 프로세스는 끝났지만 {out_rel} 파일이 없습니다.")
        return False
    log(f"[완료] {out_rel} 생성됨")
    return True


def run_cycle() -> None:
    """pull → 새 쇼츠 확인 → 렌더링 한 바퀴."""
    git_pull()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    todo = pending_shorts()
    if not todo:
        log(f"[{stamp}] 새로 렌더링할 쇼츠가 없습니다.")
        return
    log(f"[{stamp}] 렌더링할 쇼츠 {len(todo)}건: {', '.join(todo)}")
    for slug in todo:
        try:
            render(slug)
        except Exception as e:  # 한 건이 실패해도 다음 항목·다음 주기는 계속
            log(f"[오류] {slug}: {type(e).__name__}: {e}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SmartPick 쇼츠 자동 렌더링 워커 (git pull → 새 쇼츠 렌더링 → output/)")
    ap.add_argument("--interval", type=int, default=DEFAULT_INTERVAL,
                    help=f"확인 주기(초). 기본 {DEFAULT_INTERVAL}초(3분)")
    ap.add_argument("--once", action="store_true", help="한 번만 확인·렌더링하고 종료")
    args = ap.parse_args(argv)
    interval = max(1, int(args.interval))

    if args.once:
        run_cycle()
        return 0

    log(f"SmartPick 쇼츠 워커 시작 — {interval}초마다 확인 · 종료는 Ctrl+C")
    log(f"저장소: {REPO_ROOT}")
    log(f"완성 영상 폴더: {OUTPUT_DIR}")
    try:
        while True:
            run_cycle()
            log(f"[대기] {interval}초 뒤 다시 확인합니다...")
            time.sleep(interval)
    except KeyboardInterrupt:
        log("\n[종료] 사용자가 중지했습니다. 워커를 끝냅니다.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
