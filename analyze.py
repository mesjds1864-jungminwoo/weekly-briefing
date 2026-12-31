"""증감 계산과 문장 선택. AI를 쓰지 않고 정해진 규칙만 따른다."""
import datetime as dt
from decimal import Decimal as D, ROUND_HALF_UP

DAY = dt.timedelta(days=1)
RATE_FLAT, FX_FLAT_PCT = 0.05, 0.5   # 이보다 작은 변화는 "비슷"으로 본다
NAMES = {"fx": "원/달러 환율", "base": "한은 기준금리", "cd": "CD 91일", "ktb3": "국고채 3년", "ktb10": "국고채 10년"}


def rnd(x, n):
    return D(repr(round(x, 6))).quantize(D(1).scaleb(-n), ROUND_HALF_UP)


def num(x, n=2):
    return f"{rnd(x, n):,}"


def signed(x, n, unit):
    v = rnd(x, n)
    return "같음" if v == 0 else f"{'+' if v > 0 else '−'}{abs(v):,}{unit}"


def qend_before(d, strict=True):
    """d 이전의 마지막 분기 말. strict가 False면 d 당일도 포함한다."""
    c = d if not strict else d - DAY
    while not (c.month % 3 == 0 and (c + DAY).day == 1):
        c -= DAY
    return c


def year_ago(d):
    try:
        return d.replace(year=d.year - 1)
    except ValueError:
        return d.replace(year=d.year - 1, day=28)


def observation(s, d, tol=10):
    """비교 대상일과 실제 관측일을 구분한다."""
    k = max((k for k in s if k <= d.isoformat()), default=None)
    if k and (d - dt.date.fromisoformat(k)).days <= tol:
        return k, s[k]
    return None, None


def at(s, d, tol=10):
    return observation(s, d, tol)[1]


def avg(s, a, b):
    v = [x for k, x in s.items() if a.isoformat() < k <= b.isoformat()]
    return sum(v) / len(v) if len(v) >= 40 else None


def way(x, flat=RATE_FLAT):
    return "flat" if x is None or abs(rnd(x, 6)) < D(repr(flat)) else "up" if x > 0 else "down"


def last_weekday(d):
    while d.weekday() > 4:
        d -= DAY
    return d


def period(asof):
    """실적 기간. 분기 말 뒤 45일까지는 막 끝난 분기, 그 뒤에는 진행 중인 분기."""
    nq = asof
    while not (nq.month % 3 == 0 and (nq + DAY).day == 1):
        nq += DAY
    q = nq if asof >= last_weekday(nq) else qend_before(asof)
    closed = (asof - q).days <= 45
    t = q if closed else asof
    base = qend_before(q) if closed else q
    label = f"{q.year}년 {q.month // 3}분기" if closed else f"{nq.year}년 {nq.month // 3}분기"
    return {"closed": closed, "t": t, "base": base, "label": label}


def month_pair(s):
    if not s:
        return None
    m = max(s)
    y, k = int(m[:4]), int(m[5:])
    p = f"{y - (k == 1)}-{(k - 2) % 12 + 1:02d}"
    return {"m": f"{y}년 {k}월", "month": m, "v": s[m], "prev": s.get(p), "yago": s.get(f"{y - 1}-{k:02d}")}


def places(s, most=6):
    """메타데이터가 없는 이전 입력 파일에 한해 숫자로 자릿수를 추정한다."""
    return min(most, max([1] + [-D(str(v)).as_tuple().exponent for v in s.values()]))


def precision(data, key, pair, offset=0):
    period = dt.date.fromisoformat(pair["month"] + "-01")
    if offset == 1:
        period -= DAY
    if offset == 12:
        period = year_ago(period)
    month = period.isoformat()[:7]
    meta = data.get("metadata", {}).get(key, {}).get("precision", {})
    if month in meta:
        return max(0, min(6, int(meta[month])))
    return places({month: data["series"][key].get(month, 0)})


def headline(b, m, f, base_unchanged=False):
    if b == m == "flat":
        return {"up": "금리는 비슷하고 환율은 올랐어요", "down": "금리는 비슷하고 환율은 내렸어요", "flat": "금리와 환율 모두 큰 변화가 없어요"}[f]
    v = {"up": "올랐어요", "down": "내렸어요", "flat": "비슷해요"}
    if b == m:
        return f"기준금리와 국고채 3년 금리가 함께 {v[b]}"
    if b == "flat":
        prefix = "기준금리는 그대로," if base_unchanged else "기준금리는 비슷하고"
        return f"{prefix} 국고채 3년 금리는 {v[m]}"
    if m == "flat":
        return f"기준금리는 {'올랐지만' if b == 'up' else '내렸지만'} 국고채 3년 금리는 비슷해요"
    return f"기준금리는 {'올랐는데' if b == 'up' else '내렸는데'} 국고채 3년 금리는 {v[m]}"


def moved(x, n, unit, flat=RATE_FLAT):
    """보고서 문장용: '0.19%p 상승' 꼴."""
    w = way(x, flat)
    return "비슷한 수준" if w == "flat" else f"{num(abs(x), n)}{unit} {'상승' if w == 'up' else '하락'}"


def analyze(data, asof=None):
    S = data["series"]
    asof = asof or min(dt.date.fromisoformat(max(S[k])) for k in ("fx", "cd", "ktb3", "ktb10"))
    P = period(asof)
    t, b, qb, ya = P["t"], P["base"], qend_before(asof), year_ago(asof)
    now = {k: at(S[k], asof) for k in NAMES}
    if any(x is None for x in now.values()):
        raise ValueError("실제 관측일이 기준일에서 너무 멉니다.")
    week = {k: at(S[k], asof - 7 * DAY) for k in NAMES}
    for k in NAMES:
        if observation(S[k], asof)[0] == observation(S[k], asof - 7 * DAY)[0]:
            week[k] = None
    dif = lambda x, y: None if x is None or y is None else x - y
    rows = []
    for k, name in NAMES.items():
        n, u = (1, "원") if k == "fx" else (2, "%p")
        rows.append({"key": k, "name": name, "now": num(now[k], 1) + "원" if k == "fx" else num(now[k], 3 if k in ("cd", "ktb3", "ktb10") else 2) + "%",
                     "d": ["미확인" if (x := dif(now[k], week[k] if d == asof - 7 * DAY else at(S[k], d))) is None else signed(x, n, u) for d in (asof - 7 * DAY, qb, ya)]})
    q = {k: (at(S[k], t), at(S[k], b)) for k in NAMES}
    if any(v is None for p in q.values() for v in p):
        raise ValueError("분기 비교값이 없어 멈춥니다.")
    dq = {k: v[0] - v[1] for k, v in q.items()}
    fxp = dq["fx"] / q["fx"][1] * 100
    w = {k: way(dq[k]) for k in ("cd", "ktb3")}
    w["fx"] = way(fxp, FX_FLAT_PCT)
    # 분기 평균
    yq, yb = year_ago(t), year_ago(b)
    A = {k: (avg(S[k], b, t), avg(S[k], qend_before(b), b), avg(S[k], yb, yq)) for k in ("fx", "cd", "ktb3")}
    avgs = []
    for k in ("fx", "cd", "ktb3"):
        a, p, y = A[k]
        if a is not None and p is not None:
            n, u = (1, "원") if k == "fx" else (2, "%p")
            avgs.append({"name": NAMES[k], "now": num(a, n) + ("원" if k == "fx" else "%"), "d": [signed(a - p, n, u), "미확인" if y is None else signed(a - y, n, u)]})
    when = "분기 말" if P["closed"] else f"{t.month}월 {t.day}일"
    bl = "전분기 말"
    avn = "분기 평균" if P["closed"] else "분기 중 평균"
    sec = []

    # 이자이익
    x = dq["cd"]
    head = {"up": "단기금리가 올라 대출 이자가 늘 수 있어요", "down": "단기금리가 내려 대출 이자가 줄 수 있어요", "flat": "단기금리는 큰 변화가 없어요"}[w["cd"]]
    txt = {"up": f"CD금리가 {bl}보다 {num(abs(x))}%p 올랐어요. CD금리에 연동된 대출은 이자가 늘어날 수 있어요.",
           "down": f"CD금리가 {bl}보다 {num(abs(x))}%p 내렸어요. CD금리에 연동된 대출은 이자가 줄어들 수 있어요.",
           "flat": f"CD금리는 {num(q['cd'][0])}%로 {bl}과 비슷해요. 이자이익을 설명하려면 대출과 예금 잔액, 조달금리, 금리 재산정 시차를 함께 확인하세요."}[w["cd"]]
    ln, dp = month_pair(S.get("loan")), month_pair(S.get("deposit"))
    if ln and dp and ln["month"] == dp["month"] and ln["prev"] is not None and dp["prev"] is not None:
        sp, sd = ln["v"] - dp["v"], (ln["v"] - dp["v"]) - (ln["prev"] - dp["prev"])
        sv = rnd(sd, 2)
        txt += f" {ln['m']} 은행권 신규 대출과 예금의 금리차는 {num(sp)}%p로 전달" + ("과 같아요." if sv == 0 else f"보다 {abs(sv)}%p {'커졌어요' if sv > 0 else '줄었어요'}.")
    c = f"{when} CD 91일물 금리는 {num(q['cd'][0])}%로 {bl} 대비 {moved(x, 2, '%p')}" + ("이었습니다." if w["cd"] == "flat" else "했습니다.")
    if A["cd"][0] is not None and A["cd"][1] is not None:
        c = c[:-1] + f"({avn} {num(A['cd'][0])}%, 전분기 평균 {num(A['cd'][1])}%)."
    c += " 대출 이자수익은 [금액] [증가/감소], 예금 등 이자비용은 [금액] [증가/감소]하여 순이자이익은 전분기 대비 [금액] [증가/감소]했습니다."
    sec.append(("이자이익", head, txt, "대출·예금 잔액, 조달금리와 금리 재산정 시차가 순이자이익에 각각 얼마나 영향을 줬나요?", c))

    # 유가증권
    x, y0 = dq["ktb3"], at(S["ktb3"], year_ago(t))
    y = None if y0 is None else q["ktb3"][0] - y0
    wy = way(y)
    gain = {"up": "평가손실", "down": "평가이익"}
    if w["ktb3"] == "flat":
        head = "국고채 3년 금리 변화가 작아요. 보유 채권의 만기별 잔액을 확인하세요"
    elif y is not None and wy != "flat" and wy != w["ktb3"]:
        head = f"전분기와 비교하면 {gain[w['ktb3']]}, 1년 전과 비교하면 {gain[wy]} 방향이에요"
    else:
        head = f"국고채 3년 금리가 {'올라' if w['ktb3'] == 'up' else '내려'} 채권 {gain[w['ktb3']]} 방향이에요"
    txt = "다른 조건이 같다면 금리가 오를 때 고정금리 채권 가격이 하락하고, 내릴 때 상승해요. " + (
        f"국고채 3년 금리는 {bl}과 비슷해요." if w["ktb3"] == "flat" else f"국고채 3년 금리는 {bl}보다 {num(abs(x))}%p {'높아요' if x > 0 else '낮아요'}.")
    if y is not None:
        txt += " 1년 전과는 비슷해요." if wy == "flat" else f" 1년 전보다는 {num(abs(y))}%p {'높아요' if y > 0 else '낮아요'}."
        if wy != "flat" and w["ktb3"] != "flat" and wy != w["ktb3"]:
            txt += " 비교 기간에 따라 설명이 반대가 되니 주의하세요."
    spread = q["ktb10"][0] - q["ktb3"][0]
    old_spread = q["ktb10"][1] - q["ktb3"][1]
    spread_delta = signed(spread - old_spread, 2, "%p")
    txt += f" 국고채 장단기 금리차(10년−3년)는 {num(spread, 2)}%p예요(전분기 말 대비 {spread_delta})."
    c = f"{when} 국고채 3년물 금리는 {num(q['ktb3'][0])}%로 {bl} 대비 {moved(x, 2, '%p')}" + ("이었습니다." if w["ktb3"] == "flat" else "했습니다.")
    c += " 보유 채권의 평가손익은 전분기 대비 [금액] [증가/감소]했으며, [금리 변동/보유 규모/매매] 영향이 주된 요인입니다."
    sec.append(("유가증권", head, txt, "보유 채권의 만기·잔액·헤지 내역과 당기손익·기타포괄손익 구분을 확인했나요?", c))

    # 외환·파생
    x = dq["fx"]
    head = {"up": "환율이 올랐다고 외환 이익이 꼭 늘지는 않아요", "down": "환율이 내렸다고 외환 이익이 꼭 줄지는 않아요", "flat": "환율 수준보다 거래량을 먼저 보세요"}[w["fx"]]
    txt = {"up": "달러 잔액이 같다면 원화 환산액은 늘어요. ", "down": "달러 잔액이 같다면 원화 환산액은 줄어요. ", "flat": f"{when} 환율은 {bl}과 비슷해요. "}[w["fx"]]
    txt += "손익을 검토할 때는 기간 평균환율과 거래량을, 잔액을 검토할 때는 기말환율과 순외화 포지션을 함께 살펴보세요."
    c = f"{when} 원/달러 환율은 {num(q['fx'][0], 1)}원으로 {bl} 대비 " + (
        "비슷한 수준이었습니다." if w["fx"] == "flat" else f"{num(abs(x), 1)}원({num(abs(fxp), 1)}%) {'상승' if x > 0 else '하락'}했습니다.")
    if A["fx"][0] is not None and A["fx"][1] is not None:
        a, p = A["fx"][:2]
        ap = (a - p) / p * 100
        wa = way(ap, FX_FLAT_PCT)
        c = c[:-1] + f"({avn} {num(a, 1)}원, 전분기 평균 {num(p, 1)}원)."
        if {wa, w["fx"]} == {"up", "down"}:
            txt += f" 이번에는 기말 환율은 {'올랐' if w['fx'] == 'up' else '내렸'}지만 평균 환율은 {'올랐' if wa == 'up' else '내렸'}으니 특히 구분해 주세요."
    c += " 외환·파생 관련 이익은 전분기 대비 [금액] [증가/감소]했으며, [고객 거래량/마진/평가손익] 변동이 주된 요인입니다."
    sec.append(("외환·파생", head, txt, "거래량, 마진, 순외화 포지션과 환헤지 효과를 각각 확인했나요?", c))

    # 대손비용
    co, ho = month_pair(S.get("npl_corp")), month_pair(S.get("npl_home"))
    if co and ho and co["month"] == ho["month"] and co["prev"] is not None and ho["prev"] is not None:
        nc, nh = precision(data, "npl_corp", co), precision(data, "npl_home", ho)
        dc = max(nc, precision(data, "npl_corp", co, 1))
        dh = max(nh, precision(data, "npl_home", ho, 1))
        d1 = rnd(co["v"] - co["prev"], dc)
        d2 = rnd(ho["v"] - ho["prev"], dh)
        mv = lambda d: "전달과 같아요" if d == 0 else f"전달보다 {abs(d)}%p {'올랐어요' if d > 0 else '내렸어요'}"
        head = ("연체율이 올라 충당금 설명이 필요할 수 있어요" if d1 > 0 and d2 > 0 else "연체율이 내렸지만 이유를 함께 확인하세요" if d1 < 0 and d2 < 0
                else "연체율은 전달과 같아요" if d1 == d2 == 0 else "기업과 가계 연체율 흐름이 달라요")
        txt = f"{co['m']} 말 은행권 1개월 이상 연체율은 기업대출 {num(co['v'], nc)}%로 {mv(d1)}. 가계대출은 {num(ho['v'], nh)}%로 {mv(d2)}. 분기 말 상각·매각과 신규 연체 발생액을 따로 확인하세요."
        c = f"{co['m']} 말 은행권 1개월 이상 연체율은 기업대출 {num(co['v'], nc)}%, 가계대출 {num(ho['v'], nh)}%입니다. 당행의 대손비용은 [금액]으로 전분기 대비 [금액] [증가/감소]했으며, [업종/차주/일회성 충당금] 영향이 주된 요인입니다."
        if co["yago"] is not None:
            yd = rnd(co["v"] - co["yago"], max(nc, precision(data, "npl_corp", co, 12)))
            txt += f" 1년 전과 비교하면 기업대출 연체율은 " + ("같아요." if yd == 0 else f"{abs(yd)}%p {'높아요' if yd > 0 else '낮아요'}.")
        if ho["yago"] is not None:
            txt += f" 가계대출 연체율도 확인하세요(전년 동월 대비 {signed(ho['v'] - ho['yago'], max(nh, precision(data, 'npl_home', ho, 12)), '%p')})."
        sec.append(("대손비용", head, txt, "우리 은행 연체율도 같은 방향인가요, 일회성 충당금이 있나요?", c))

    monthly = []
    cpi_label = "소비자물가 상승률" if data.get("cpi_source") == "official" else "소비자물가 상승률(계산값)"
    for k, name in (("cpi_yoy", cpi_label), ("loan", "신규 대출금리"), ("deposit", "저축성 수신금리"), ("loan_home", "신규 가계대출 금리"), ("npl_corp", "기업대출 연체율"), ("npl_home", "가계대출 연체율")):
        mp = month_pair(S.get(k))
        if mp:
            n = 1 if k == "cpi_yoy" else precision(data, k, mp) if k.startswith("npl") else 2
            dn = max(n, precision(data, k, mp, 1)) if k.startswith("npl") else n
            monthly.append({"key": k, "month": mp["month"], "name": name, "m": mp["m"], "v": num(mp["v"], n) + "%", "d": "미확인" if mp["prev"] is None else signed(mp["v"] - mp["prev"], dn, "%p")})
    quarter_rows = []
    for k, name in NAMES.items():
        value, prior = q[k]
        year_val = at(S[k], year_ago(t))
        n, unit = (1, "원") if k == "fx" else (2, "%p")
        quarter_rows.append({"name": name, "now": num(value, n) + ("원" if k == "fx" else "%"),
                             "d": [signed(value - prior, n, unit),
                                   signed(value - year_val, n, unit) if year_val is not None else "미확인"]})
    complete = all(v is not None for v in week.values())
    weekly_chart = []
    if complete:
        change = {k: now[k] - week[k] for k in NAMES}
        title = headline(way(change["base"]), way(change["ktb3"]),
                         way(change["fx"] / week["fx"] * 100, FX_FLAT_PCT),
                         base_unchanged=change["base"] == 0)
        weekly_chart = [(NAMES[k].replace("한은 ", ""), now[k], week[k])
                        for k in ("base", "cd", "ktb3", "ktb10")]
        weekly_lead = (f"국고채 3년 금리는 {num(week['ktb3'], 3)}%에서 {num(now['ktb3'], 3)}%로, "
                       f"원/달러 환율은 {num(week['fx'], 1)}원에서 {num(now['fx'], 1)}원으로 바뀌었어요.")
    else:
        title = "일부 지표의 전주 비교값이 없어요"
        weekly_lead = "아래 표에서 확인할 수 있는 변동만 표시했어요."
    lead = f"{P['label']}{'' if P['closed'] else ' 들어'} 국고채 3년 금리는 {num(q['ktb3'][1])}%에서 {num(q['ktb3'][0])}%로, 원/달러 환율은 {num(q['fx'][1], 1)}원에서 {num(q['fx'][0], 1)}원으로 바뀌었어요."
    return {"asof": asof, "period": P, "quarter_rows": quarter_rows, "headline": title, "lead": weekly_lead, "quarter_lead": lead,
            "weekly_chart": weekly_chart, "week_start": asof - 7 * DAY, "rows": rows, "qb": qb,
            "chart": [(NAMES[k].replace("한은 ", ""), *q[k]) for k in ("base", "cd", "ktb3", "ktb10")], "avgs": avgs, "sections": sec, "monthly": monthly}
