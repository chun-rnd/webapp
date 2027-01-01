#!/usr/bin/env python3
"""KCSC 최신 개정일 확인 — KDS/KCS 기준 트리를 순회해 코드별 최신 개정일(rvsnYmd)을 수집한다.

KCSC 공개 API (로그인 불필요):
  GET https://kcsc.re.kr/api/v2/open/standard-code-tree/by-full-code?grpFullCd=<코드>
  - grpFullCd="" 이면 최상위 10개 그룹 반환 (10=KDS, 20=KCS, 30=NHCS, ...)
  - groupType "G"는 그룹(재귀), "D"는 기준(리프, rvsnYmd가 최신 개정일)
  GET https://kcsc.re.kr/api/standardCode/code-info?docCode=<코드>
  - 최신 항목(last_yn="Y")의 doc_file_grp_id가 null이고 비고(doc_rvsn_remark)에
    폐지·이동·삭제 표시가 있으면 파일 없는 폐지 코드로 보고 총수에서 제외한다.
출력: kcsc-check.json {"checked_at": "YYYY-MM-DD", "count": N,
       "excluded": {코드: 사유}, "kcsc": {코드: "YYYY-MM-DD"|null}}
표준 라이브러리만 사용한다.

폐지 코드 제외 (2027-01-01 결정): KCSC 트리에는 파일이 없는 폐지·이동·삭제
코드가 남아 있어 총수가 부풀려진다. 아래 EXCLUDED 후보를 매 실행마다
code-info로 다시 확인해, 여전히 파일이 없으면 제외하고 파일이 생겼으면
자동으로 다시 포함한다. 새 폐지 코드가 생기면 현황 페이지에 미확보로
드러나므로 그때 이 목록에 추가한다. (전 코드 code-info 조회는 KCSC가
병렬 연결을 끊어 후보만 순차 조회한다.)
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

API = "https://kcsc.re.kr/api/v2/open/standard-code-tree/by-full-code?grpFullCd="
CODE_INFO = "https://kcsc.re.kr/api/standardCode/code-info?docCode="
ROOTS = ("10", "20")  # KDS 설계기준, KCS 표준시방서만 순회 (다른 전문시방서는 제외)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kcsc-check.json")

# 파일 없는 폐지·이동·삭제 코드 후보와 사유 (2027-01-01 code-info 확인)
EXCLUDED = {
    "KDS 11 44 00": "이동: KDS 29 10 00 공동구 설계기준 참조",
    "KCS 11 44 00": "이동: KCS 29 10 00 공동구공사 참조",
    "KDS 11 50 10": "폐지: KDS 24 14 51 참조",
    "KDS 11 50 20": "폐지: KDS 24 14 51 참조",
    "KDS 34 20 20": "폐지: KDS 34 20 10으로 통합",
    "KDS 34 20 25": "폐지: KDS 34 20 10으로 통합",
    "KDS 67 45 05": "폐지",
    "KDS 67 45 10": "폐지",
    "KDS 67 45 15": "폐지",
    "KDS 67 45 50": "폐지",
    "KCS 51 90 10": "삭제",
    "KCS 51 90 15": "삭제",
}
RETIRED_WORDS = ("폐지", "이동", "삭제")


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


def is_retired(code):
    """code-info 최신 항목에 파일이 없고 폐지·이동·삭제 표시가 있으면 True.

    조회에 실패하면 제외를 유지한다(True) — 일시 오류로 총수가 되돌아가지 않게.
    """
    url = CODE_INFO + urllib.parse.quote(code)
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kds-check/1.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                infos = json.load(r)["result"]["docInfo"]
            latest = [i for i in infos if i.get("last_yn") == "Y"]
            if not latest:
                return True
            info = latest[0]
            if info.get("doc_file_grp_id"):
                return False  # 파일이 생겼으면 다시 포함
            remark = info.get("doc_rvsn_remark") or ""
            return any(w in remark for w in RETIRED_WORDS) or not info.get("doc_file_grp_id")
        except Exception:
            time.sleep(1 + attempt)
    return True


def main():
    leaves = walk()
    excluded = {}
    for code, reason in sorted(EXCLUDED.items()):
        if code in leaves and is_retired(code):
            del leaves[code]
            excluded[code] = reason
    out = {
        "checked_at": date.today().isoformat(),
        "count": len(leaves),
        "excluded": excluded,
        "kcsc": dict(sorted(leaves.items())),
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"checked {len(leaves)} codes (excluded {len(excluded)} retired) -> {OUT} ({out['checked_at']})")


if __name__ == "__main__":
    sys.exit(main())
