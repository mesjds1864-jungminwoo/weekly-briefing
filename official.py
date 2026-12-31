"""국가데이터처 소비자물가 총지수 표에서 전년동월비만 읽는다."""
import datetime as dt
from decimal import Decimal
from html.parser import HTMLParser
import re

URL = "https://www.mods.go.kr/cpidtval.es?mid=b70201010000"


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self.rows = None
        self.cell = None
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.rows = []
        elif self.rows is not None:
            if tag == "tr":
                self.rows.append([])
            elif tag in ("th", "td"):
                self.cell = []

    def handle_endtag(self, tag):
        if tag == "table" and self.rows is not None:
            self.tables.append(self.rows)
            self.rows = None
        elif tag in ("th", "td") and self.cell is not None:
            if self.rows:
                self.rows[-1].append("".join(self.cell))
            self.cell = None

    def handle_data(self, data):
        part = "".join(data.split())
        self.text.append(part)
        if self.cell is not None:
            self.cell.append(part)


def read_cpi(raw, today):
    page = Tables()
    page.feed(raw.decode("utf-8-sig"))
    page.close()
    text = "".join(page.text)
    base = re.search(r"기준년[도]?(20\d{2})년?=100", text)
    if not base or "소비자물가(총)지수의최근월별동향" not in text:
        raise ValueError("총지수 기준 확인 필요")
    matches = [(rows, row[1:]) for rows in page.tables for row in rows if row and row[0] == "전년동월비"]
    if len(matches) != 1:
        raise ValueError("전년동월비 행 확인 필요")
    rows, values = matches[0]
    n = len(values)
    if not 2 <= n <= 24:
        raise ValueError("공표 기간 수 오류")
    # 첫해의 연도가 생략된 월은 1월에 표시된 연도로 역산한다.
    for row in rows:
        if len(row) < n:
            continue
        headers = row[-n:]
        anchors = [(i, re.fullmatch(r"(20\d\d)[.년/-](\d{1,2})월?", v)) for i, v in enumerate(headers)]
        anchors = [(i, m) for i, m in anchors if m]
        if not anchors:
            continue
        i, m = anchors[0]
        start = 12 * int(m[1]) + int(m[2]) - 1 - i
        out = {}
        for j, (label, value) in enumerate(zip(headers, values)):
            y, k = divmod(start + j, 12)
            month = k + 1
            if not re.fullmatch(fr"(?:{y}[.년/-])?0?{month}월?", label):
                raise ValueError("공표 월 불연속")
            if not re.fullmatch(r"[+-]?\d{1,2}(?:\.\d{1,2})?", value):
                raise ValueError("등락률 형식 오류")
            rate = Decimal(value)
            if abs(rate) > 50:
                raise ValueError("등락률 범위 오류")
            out[f"{y}-{month:02d}"] = float(rate)
        latest = dt.date.fromisoformat(max(out) + "-01")
        if latest > today or (today.year - latest.year)*12 + today.month - latest.month > 2:
            raise ValueError("공표 월 지연")
        return out, base[1] + "=100"
    raise ValueError("공표 월 확인 필요")
