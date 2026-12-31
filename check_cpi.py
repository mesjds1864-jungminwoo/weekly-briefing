"""Pages 업로드 전에 디스크에 저장된 공식 수치, 검증 기록과 실제 HTML을 대조한다."""
import json
import os
from pathlib import Path
import re
import sys

from analyze import num
from official import URL


def check(folder, expected=""):
    audit = folder / "audit"
    data = json.loads((audit / "numbers.json").read_text("utf-8"))
    report = json.loads((audit / "status.json").read_text("utf-8"))
    page = (folder / "site/index.html").read_text("utf-8")
    rates = data["series"]["cpi_yoy"]
    basis = data["cpi_basis"]
    if (report["mode"] != "candidate" or not rates or data["cpi_source"] != "official"
            or report["cpi_source"] != "official" or report["cpi_yoy"] != rates
            or not re.fullmatch(r"20[0-9]{2}=100", basis) or report["cpi_basis"] != basis):
        raise ValueError("공식 물가 출처·기준년·수치 불일치")
    month = max(rates)
    if expected and month != expected:
        raise ValueError("요청한 물가 대상 월 불일치")
    state = report["monthly_state"]["cpi_yoy"]
    if (state["month"], state["source"], state["value"], state["basis"]) != (
            month, "official", rates[month], basis):
        raise ValueError("월간 통계 기록 불일치")

    year, mm = month.split("-")
    label = f"{year}년 {int(mm)}월"
    value = num(rates[month], 1) + "%"
    monthly = page.split('<details id="monthly"', 1)[1].split("</details>", 1)[0]
    paper = page.split('<article class="paper">', 1)[1].split("</article>", 1)[0]
    row = f'<small>{label}</small></span><span><b>{value}</b>'
    source = f'<a href="{URL}" rel="noreferrer">국가데이터처 공식 통계</a> ({basis})'
    rows = [line for line in monthly.split("</li>") if "<li><span>소비자물가 상승률 " in line]
    if len(rows) != 1 or row not in rows[0] or source not in monthly or "계산값" in monthly:
        raise ValueError("화면의 공식 물가 표기 불일치")
    if (f'<div>소비자물가 상승률 <b>{value}</b><br>{label} ·' not in paper
            or f"물가 {basis} 국가데이터처" not in paper or "계산값" in paper):
        raise ValueError("인쇄본의 공식 물가 표기 불일치")
    return f"게시 직전 대조 완료 · 국가데이터처 공식 통계 · {label} · {value} · {basis}"


if __name__ == "__main__":
    try:
        print(check(Path("out/candidate"), os.getenv("EXPECTED_CPI_MONTH", "").strip()))
    except (OSError, KeyError, IndexError, ValueError, TypeError, ArithmeticError):
        sys.exit("::error::공식 물가 자료와 게시 화면을 대조할 수 없어 기존 화면을 유지합니다.")
