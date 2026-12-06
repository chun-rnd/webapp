#!/usr/bin/env python3
"""KCSC 최신 개정일 확인 — KDS/KCS 기준 트리를 순회해 코드별 최신 개정일(rvsnYmd)을 수집한다.

KCSC 공개 API (로그인 불필요):
  GET https://kcsc.re.kr/api/v2/open/standard-code-tree/by-full-code?grpFullCd=<코드>
  - grpFullCd="" 이면 최상위 10개 그룹 반환 (10=KDS, 20=KCS, 30=NHCS, ...)
  - groupType "G"는 그룹(재귀), "D"는 기준(리프, rvsnYmd가 최신 개정일)
출력: kcsc-check.json {"checked_at": "YYYY-MM-DD", "count": N, "kcsc": {코드: "YYYY-MM-DD"|null}}
표준 라이브러리만 사용한다.
"""
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

API = "https://kcsc.re.kr/api/v2/open/standard-code-tree/by-full-code?grpFullCd="
ROOTS = ("10", "20")  # KDS 설계기준, KCS 표준시방서만 순회 (다른 전문시방서는 제외)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kcsc-check.json")


def fetch(grp):
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(API + grp, headers={"User-Agent": "kds-check/1.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)["result"]["tree"]
        except Exception as e:  # KCSC 서버가 병렬 호출 중 연결을 끊는 경우가 있어 재시도
            last = e
            time.sleep(1 + attempt)
    raise last


def walk():
    leaves = {}
    groups = list(ROOTS)  # KDS(10)·KCS(20) 루트부터 시작 — 최상위 ""를 순회하면 다른 전문시방서까지 포함됨
    seen_groups = set()
    with ThreadPoolExecutor(max_workers=5) as ex:
        while groups:
            batch, groups = groups, []
            futs = {ex.submit(fetch, g): g for g in batch if g not in seen_groups}
            seen_groups.update(batch)
            for fut in as_completed(futs):
                for node in fut.result():
                    if node.get("groupType") == "G":
                        groups.append(node["groupFullCd"])
                    else:
                        code = node.get("kcscCd")
                        if code:
                            leaves[code] = node.get("rvsnYmd")
    return leaves


def main():
    leaves = walk()
    out = {
        "checked_at": date.today().isoformat(),
        "count": len(leaves),
        "kcsc": dict(sorted(leaves.items())),
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"checked {len(leaves)} codes -> {OUT} ({out['checked_at']})")


if __name__ == "__main__":
    sys.exit(main())
