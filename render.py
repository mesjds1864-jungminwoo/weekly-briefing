"""자바스크립트가 없어도 주요 숫자와 해설을 읽을 수 있는 단일 페이지."""
import datetime as dt
from html import escape as e
from pathlib import Path

from analyze import NAMES, num, observation, RATE_FLAT, FX_FLAT_PCT
from edition import weekly_view
from fetch import valid_link
from official import URL

ASSETS = Path(__file__).resolve().parent / "assets"
CSS = (ASSETS / "briefing.css").read_text("utf8")
JS = (ASSETS / "briefing.js").read_text("utf8")
WD = "월화수목금토일"
GLOSSARY = [
    ("기준금리", "한국은행이 정하는 정책금리예요. 대출·예금 금리가 바뀌는 시점은 상품마다 달라요."),
    ("CD 91일", "은행이 91일 동안 돈을 빌릴 때의 금리예요. 이 금리를 따라가는 대출도 있어요."),
    ("국고채와 금리차", "정부가 발행한 채권이에요. 10년 금리에서 3년 금리를 빼면 장단기 금리차가 돼요."),
    ("예대금리차", "대출금리에서 예금금리를 뺀 값이에요. 실제 은행 수익은 대출과 예금 잔액에 따라서도 달라져요."),
    ("연체율", "전체 대출 중 약속한 날까지 갚지 못한 대출의 비율이에요. 여기서는 은행권 1개월 이상 연체를 봐요."),
    ("%와 %p", "금리가 3%에서 3.2%로 오르면 두 금리의 차이는 0.2%p예요. 퍼센트포인트라고 읽어요."),
    ("환헤지", "환율 변화에 따른 손익의 변동을 줄이는 거래예요."),
    ("전년 동월 대비 물가", "지난해 같은 달과 비교한 물가 변화예요. 상승률이 낮아져도 물가 자체는 오를 수 있어요."),
]


def tone(text):
    return "up" if text.startswith("+") else "down" if text.startswith("−") else "flat"


def mark(text):
    return e(text).replace("[", "<mark>[").replace("]", "]</mark>")


def panel(title, body, tag="", ident="", cls=""):
    extra = f'<small>{e(tag)}</small>' if tag else ""
    anchor = f' id="{ident}"' if ident else ""
    return (f'<details{anchor} class="panel {cls}"><summary><span>{e(title)}</span>{extra}</summary>'
            f'<div class="inside">{body}</div></details>')


def comparison(rows, titles):
    h = ''.join(f'<th scope="col">{e(x)}</th>' for x in titles)
    body = ""
    for r in rows:
        cells = "".join(f'<td class="{tone(v)}">{e(v)}</td>' for v in r["d"])
        body += f'<tr><th scope="row">{e(r["name"])}<strong>{e(r["now"])}</strong></th>{cells}</tr>'
    return f'<div class="scroller"><table><thead><tr>{h}</tr></thead><tbody>{body}</tbody></table></div>'


def graph(row, full=False):
    pts = row["points"]
    vals = [v for _, _, v in pts if v is not None]
    if len(vals) < 2:
        return '<p class="hint">추세를 그릴 관측값이 부족해요.</p>' if full else ""
    lo, hi = min(vals), max(vals)
    w, h, pad = (320, 116, 10) if full else (78, 31, 4)
    def xy(i, v):
        return pad + (w - 2 * pad) * i / 12, pad + (h - 2 * pad) * (0.5 if lo == hi else (hi - v)/(hi - lo))
    path, dots, command = "", "", "M"
    for i, (_, _, v) in enumerate(pts):
        if v is None:
            command = "M"
            continue
        x, y = xy(i, v)
        path += f"{command}{x:.1f} {y:.1f} "
        command = "L"
        if full or i == 12:
            dots += f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{4 if i == 12 and full else 2.4}"/>'
    grid = ''.join(f'<path class="grid" d="M8 {y}H312"/>' for y in (10, 58, 106)) if full else ""
    desc = f'{row["name"]} 최근 13주. 최저 {lo}, 최고 {hi}'
    svg = (f'<svg class="plot" viewBox="0 0 {w} {h}" role="img" aria-label="{e(desc)}">'
           f'{grid}<path class="curve" d="{path}"/>{dots}</svg>')
    if not full:
        return svg
    unit = "원" if row["key"] == "fx" else "%"
    places = 1 if unit == "원" else 3
    val = lambda v: num(v, places) + unit
    body = "".join(f'<li><span>{e(d or target)}</span><b>{val(v) if v is not None else "미확인"}</b></li>'
                   for target, d, v in reversed(pts))
    return (f'<p class="range">최저 {val(lo)}　 최고 {val(hi)}</p>{svg}'
            f'<div class="axis"><span>{pts[0][0]}</span><span>{pts[-1][0]}</span></div>'
            f'<details class="sub"><summary>주별 관측값 보기</summary><ul>{body}</ul></details>')


def market(r, data, cfg):
    cards, options, charts, dates = "", "", "", ""
    for i, row in enumerate(r["rows"]):
        name, k, delta = row["name"], row["key"], row["d"][0]
        badge = '<small class="flag">큰 변동</small>' if row["important"] else ""
        cards += (f'<button type="button" class="ticker" data-open="{k}" aria-label="{e(name)} {e(row["now"])} '
                  f'지난주 대비 {e(delta)}, 추세 보기"><span>{e(name)}{badge}</span><span class="mini">{graph(row)}</span>'
                  f'<b>{e(row["now"])}</b><span class="chg {tone(delta)}">{e(delta)}</span></button>')
        options += f'<option value="{k}">{e(name)}</option>'
        charts += f'<div id="trend-{k}"{"" if i == 0 else " hidden"}>{graph(row, True)}</div>'
        s = data["series"][k]
        d, w = (observation(s, t)[0] or "미확인" for t in (r["asof"], r["week_start"]))
        dates += f'<li><b>{e(name)}</b><span>{d}<br>전주 {w}</span></li>'
    params = cfg["display"]
    heads = '<div class="ticker t-head"><span>주요 지표</span><span class="mini">13주</span><span>현재</span><span>지난주 대비</span></div>'
    trend = panel("13주 흐름", '<label for="indicator">지표 선택</label>'
                  f'<select id="indicator">{options}</select>{charts}'
                  '<p class="hint">매주 같은 요일을 기준으로 잡았어요. 그날 값이 없으면 앞선 6일 안의 마지막 값을 써요. 자료가 없는 주는 선을 잇지 않아요.</p>',
                  "그래프와 숫자", "trends")
    basis = (f'<ul>{dates}</ul><p>환율은 오후 3시 30분 종가예요. 제목의 시장금리는 국고채 3년물이에요. '
             f'금리 {RATE_FLAT}%p, 환율 {FX_FLAT_PCT}% 미만의 변동은 비슷한 수준으로 봐요.</p>'
             f'<p>큰 변동은 전주 대비 금리 {params["important_rate_pp"]}%p 또는 환율 {params["important_fx_pct"]}% 이상일 때 표시해요.</p>')
    return ('<section class="market"><h2 class="sr">이번 주 주요 지표</h2>' + heads + cards +
            '<p class="hint">지표 이름을 누르면 13주 흐름을 볼 수 있어요.</p></section>' + trend +
            panel("관측일과 읽는 법", basis))


def quarter(r):
    period = r["period"]
    section = "지난 분기 실적 참고" if period["closed"] else "이번 분기 누적"
    table = comparison(r["quarter_rows"], ["지표", "전분기 말 대비", "전년 동기 대비"])
    body = (f'<p class="kicker">{e(section)}</p><p>{e(r["quarter_lead"])}</p>{table}'
            f'<p class="hint">비교일은 {period["base"]}과 {period["t"]}이에요. 휴장일에는 직전 관측값을 써요.</p>')
    if r["avgs"]:
        body += ('<h3>기간 평균</h3>' + comparison(r["avgs"], ["지표", "전분기 평균 대비", "전년 동기 대비"]) +
                 '<p class="hint">관측값을 단순 평균했어요. 회사의 회계 적용 환율과 다를 수 있어요.</p>')
    body += '<h3>실적 해설과 보고서 예문</h3><p class="hint">확인한 회사 수치는 복사한 뒤 문서에서 채워 주세요.</p>'
    for i, (name, head, txt, ask, example) in enumerate(r["sections"]):
        body += (f'<details class="sub"><summary>{e(name)}</summary><b>{e(head)}</b><p>{e(txt)}</p>'
                 f'<p class="ask">{e(ask)}</p><div class="example"><b>보고서 예문</b>'
                 f'<blockquote id="q{i}">{mark(example)}</blockquote>'
                 f'<button type="button" data-q="q{i}">예문 복사</button></div></details>')
    return panel("분기 결산" if period["closed"] else "분기 중간 점검", body, period["label"], "quarter",
                 "closing" if period["closed"] else "")


def monthly(r, data):
    if not r["monthly"]:
        return ""
    rows, fresh = "", 0
    for m in r["monthly"]:
        badge = m.get("badge", "")
        fresh += int(badge == "새 발표")
        mark_ = f'<em>{e(badge)}</em>' if badge else ""
        rows += (f'<li><span>{e(m["name"])} {mark_}<small>{e(m["m"])}</small></span>'
                 f'<span><b>{e(m["v"])}</b><small class="{tone(m["d"])}">전월 {e(m["d"])}</small></span></li>')
    notes = ('<p class="hint">금리는 새로 약정한 대출·예금 기준이에요. 연체율은 은행 전체의 1개월 이상 연체 기준이에요. '
             '새 발표는 직전 게시본보다 통계의 대상 월이 바뀐 항목이에요.</p>')
    if any(m["key"] == "cpi_yoy" for m in r["monthly"]):
        src = (f'<a href="{URL}" rel="noreferrer">국가데이터처 공식 통계</a>' if data.get("cpi_source") == "official"
               else '한국은행 지수로 계산한 값으로, 공식 발표와 다를 수 있어요')
        notes += f'<p class="hint">물가 상승률은 전년 동월 대비예요. {src} ({e(data.get("cpi_basis") or "기준 확인 필요")}).</p>'
    return panel("월간 통계", f'<ul>{rows}</ul>{notes}', f"새 발표 {fresh}건" if fresh else "금리·연체율·물가", "monthly")


def extras(data, cfg, today):
    out = ""
    events = [(dt.date.fromisoformat(d), name) for d, name in sorted(cfg["events"])
              if today.isoformat() <= d <= (today + dt.timedelta(days=45)).isoformat()][:5]
    if events:
        rows = ''.join(f'<li><b>{d.month}.{d.day} ({WD[d.weekday()]})</b><span>{e(name)}</span></li>' for d, name in events)
        out += panel("다가오는 일정", f'<ul>{rows}</ul><p class="hint">한국 시간 기준 예정일이에요. 발표 일정은 바뀔 수 있어요.</p>',
                     f'{events[0][0].month}월 {events[0][0].day}일부터')
    if data.get("news_status") or data.get("news"):
        msg = {"empty": "이번에는 조건에 맞는 기사가 없어요.",
               "failed": "뉴스를 가져오지 못했어요. 경제 지표는 확인할 수 있어요.",
               "partial": "일부 기사의 날짜나 링크를 확인하지 못했어요."}.get(data.get("news_status"), "")
        rows = ''.join(f'<li><a href="{e(n["link"])}" rel="noreferrer"><small>{e(n.get("published","")[:10])} · 연합뉴스</small>{e(n["title"])}</a></li>'
                       for n in data.get("news", []) if valid_link(n["link"], cfg["news"]))
        out += panel("관련 뉴스", f'<p>{msg}</p><ul>{rows}</ul>', "수집 오류" if data.get("news_status") == "failed" else "최근 7일")
    glossary = ''.join(f'<details class="sub"><summary>{e(k)}</summary><p>{e(v)}</p></details>' for k, v in GLOSSARY)
    return out + panel("경제 용어 풀이", glossary, "쉽게 읽기", "terms")


def archive(r):
    items = ""
    for record in r.get("archive", []):
        rows = "".join(f'<li>{e(n)}<span>{e(v)} · {e(d)}</span></li>' for n,v,d in record["rows"])
        monthly_rows = "".join(f'<li>{e(n)}<span>{e(m)}<br>{e(v)} · {e(d)}</span></li>'
                               for n,m,v,d in record.get("monthly", []))
        examples = "".join(f'<h4>{e(n)}</h4><p>{e(t)}</p>' for n,t in record.get("comments", []))
        items += (f'<details class="sub"><summary>{e(record["date"])} 발행</summary><b>{e(record["headline"])}</b>'
                  f'<p>기준일 {e(record["asof"])}</p><ul>{rows}</ul><p>{e(record["quarter"])}</p>'
                  f'<ul>{monthly_rows}</ul><p class="hint">물가 지수 기준 {e(record.get("cpi_basis") or "미확인")}</p>{examples}</details>')
    return panel("지난 브리핑", items or "<p>첫 게시 이후부터 지난 호가 쌓여요.</p>", f'{len(r.get("archive", []))}주 보관', "archive")


def print_page(r, label, data):
    rows = comparison(r["rows"], ["주요 지표", "전주 대비", "전분기 말 대비", "전년 동기 대비"])
    qt = comparison(r["quarter_rows"], ["지표", "전분기 말 대비", "전년 동기 대비"])
    monthly_values = ''.join(f'<div>{e(m["name"])} <b>{e(m["v"])}</b><br>{e(m["m"])} · 전월 {e(m["d"])}</div>' for m in r["monthly"])
    notes = ''.join(f'<p><b>{e(n)}</b>　{e(q)}</p>' for n, _, _, q, _ in r["sections"])
    messages = " · ".join(data.get("warnings", []))
    return (f'<article class="paper"><b>{e(label)}</b><h1>주간 경제노트　{r["asof"]} 기준</h1>'
            f'<h2>{e(r["headline"])}</h2><p>{e(r["lead"])}</p>{rows}<h2>{e(r["period"]["label"])} 실적 참고</h2>'
            f'{qt}<h2>월간 자료와 확인할 점</h2><div class="tiles">{monthly_values}</div>{notes}'
            f'<p>{e(messages)}</p><hr>출처　한국은행 ECOS · 물가 {e(data.get("cpi_basis") or "")}'
            f'{" 국가데이터처" if data.get("cpi_source") == "official" else " 계산값 또는 미확인"}</article>')


def render(R, data, cfg, today, mode="preview"):
    if "points" not in R["rows"][0]:
        weekly_view(R, data, cfg)
    a = R["asof"]
    label = {"preview": "시험용 자료 · 예시 화면", "verify": "실자료 검증용 · 미게시", "candidate": ""}[mode]
    warnings = "".join(f'<p class="warning">{e(msg)}</p>' for msg in data.get("warnings", []))
    note = f'<div class="notice">{e(label)}</div>' if label else ""
    old = f'<p class="warning" id="old" data-date="{a}" hidden>갱신이 늦어지고 있어요. 기준일을 확인해 주세요.</p>' if mode == "candidate" else ""
    notes = ''.join(f'<li>{e(x)}</li>' for x in R["notes"])
    important = [x["name"] for x in R["rows"] if x["important"]]
    alert = f'<div class="warning">큰 변동 · {e(", ".join(important))}</div>' if important else ""
    monthly_new = [m for m in R["monthly"] if m.get("badge") == "새 발표"]
    news = ""
    if monthly_new:
        first = monthly_new[0]
        more = f' 외 {len(monthly_new)-1}건' if len(monthly_new) > 1 else ""
        news = (f'<button class="news" type="button" data-jump="monthly"><em>새 발표</em>'
                f'<span>{e(first["m"].split()[-1])} {e(first["name"])} {e(first["v"])}{more}</span><span>›</span></button>')
    since = f'{a.year}년 {a.month}월 {a.day}일 기준'
    lead = R["headline"].replace("시장금리", "국고채 3년 금리")
    if next(row for row in R["rows"] if row["key"] == "base")["d"][0] == "같음":
        lead = lead.replace("기준금리는 비슷하고", "기준금리는 그대로,")
    lead_html = e(lead).replace("그대로, 국고채", "그대로,<br>국고채")
    logo = ('<svg viewBox="0 0 36 36" width="31" height="31" aria-hidden="true"><rect width="36" height="36" rx="10" fill="#165740"/>'
            '<path fill="#ffdc86" d="M8 21a10 10 0 0 1 20 0Z"/><path d="M7 25h22M18 5v3M6 11l3 2M30 11l-3 2" stroke="white" stroke-width="2" stroke-linecap="round"/></svg>')
    return f'''<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<meta name="briefing-checked" content="{today}"><meta name="briefing-asof" content="{a}"><meta name="theme-color" content="#f6f6f0">
<title>주간 경제노트 · {a}</title><style>{CSS}</style></head><body id="top">
<div class="screen"><header>{logo}<b>주간 경제노트</b>
<button id="zoom" type="button" aria-pressed="false">큰 글씨</button>
<button id="print" type="button" aria-label="한 장 인쇄">인쇄</button></header>
{note}{old}{warnings}
<main><section class="hero"><p>{since}</p><h1>{lead_html}</h1>
<p class="lead">{e(R["short_lead"])}</p><span class="stamp">지난주 대비</span></section>{alert}
{market(R,data,cfg)}
<section class="take"><h2>이번 주에 볼 점</h2><ul>{notes}</ul></section>
{news}<h2>조금 더 살펴보기</h2>{quarter(R)}{monthly(R,data)}{extras(data,cfg,today)}{archive(R)}
</main><footer>자료 · {"입력 파일로 만든 미리보기" if label and mode=="preview" else "한국은행 ECOS · 국가데이터처 · 연합뉴스"}<br>
{today} 작성 · 한국 시간 <a href="#top" id="back">맨 위로 ↑</a></footer></div>
{print_page(R,label,data)}<script>{JS}</script></body></html>'''
