"""첫 화면의 주간 정보와 발행본별 기록. 개인 자료와 인증 정보는 보관하지 않는다."""
import datetime as dt
from analyze import at, observation, rnd


def trend(s, end):
    points = []
    for i in range(12, -1, -1):
        target = end - dt.timedelta(weeks=i)
        date, val = observation(s, target, 6)
        points.append((target.isoformat(), date, val))
    return points


def weekly_view(result, data, cfg):
    current = result["asof"]
    policy = cfg["display"]
    moves = {}
    for row in result["rows"]:
        k = row["key"]
        s = data["series"][k]
        a = at(s, current)
        b = at(s, result["week_start"])
        row["points"] = trend(s, current)
        row["important"] = False
        if b is None or row["d"][0] == "미확인":
            continue
        change = a - b
        moves[k] = change
        val = abs(change / b * 100) if k == "fx" and b else abs(change)
        bound = policy["important_fx_pct" if k == "fx" else "important_rate_pp"]
        row["important"] = float(rnd(val, 6)) >= bound
    notes = []
    if rnd(moves.get("ktb3", 0), 2):
        direction = "올라" if moves["ktb3"] > 0 else "내려"
        price = "내릴" if moves["ktb3"] > 0 else "오를"
        notes.append(f"국고채 3년 금리가 {direction} 보유 중인 고정금리 채권의 시가가 {price} 수 있어요. 만기별 잔액을 확인하세요.")
    if rnd(moves.get("fx", 0), 1):
        verb = "늘" if moves["fx"] > 0 else "줄"
        notes.append(f"달러 잔액이 같다면 달러 자산의 원화 환산액이 {verb} 수 있어요. 외화부채와 환헤지 효과도 함께 살펴보세요.")
    if not notes and rnd(moves.get("cd", 0), 2):
        notes.append("CD 금리가 바뀌었어요. 연동 대출의 금리 변경일과 예금 조달금리를 함께 확인하세요.")
    if not notes:
        notes.append("순이자이익을 점검할 때는 대출과 예금의 평균 잔액, 적용 금리를 함께 비교해 보세요.")
    # 같은 값과 작은 변동을 구별해 본문에서는 방향과 금액을 쉽게 읽을 수 있게 한다.
    delta = moves.get("fx")
    if delta is None:
        result["short_lead"] = result["lead"]
    elif rnd(delta, 1) == 0:
        result["short_lead"] = "원/달러 환율은 지난주와 같아요."
    else:
        change = "올랐어요" if delta > 0 else "내렸어요"
        result["short_lead"] = f"원/달러 환율은 지난주보다 {abs(rnd(delta, 1))}원 {change}."
    result["notes"] = notes
    return result


def monthly_changes(result, data, previous):
    old = (previous or {}).get("monthly_state", {})
    states = dict(old)
    for m in result["monthly"]:
        k = m["key"]
        now = {"month": m["month"], "value": data["series"][k][m["month"]]}
        if k == "cpi_yoy":
            now.update(source=data.get("cpi_source"), basis=data.get("cpi_basis"))
        prior = old.get(k)
        m["badge"] = ""
        if prior:
            if now["month"] > prior["month"]:
                m["badge"] = "새 발표"
            elif now["month"] == prior["month"] and now != prior:
                m["badge"] = "값 수정" if prior.get("basis") == now.get("basis") else "기준 변경"
            elif now["month"] < prior["month"]:
                m["badge"] = "이전 자료"
        elif previous:
            old_month = previous.get("latest", {}).get("cpi" if k == "cpi_yoy" else k)
            if old_month and now["month"] > old_month:
                m["badge"] = "새 발표"
            elif not old_month:
                m["badge"] = "첫 확인"
        if not prior or prior["month"] <= now["month"]:
            states[k] = now
    return states


def edition(result, data, cfg, report, previous):
    weekly_view(result, data, cfg)
    report["monthly_state"] = monthly_changes(result, data, previous)
    report["asof"] = result["asof"].isoformat()
    # 전 주간지에 이미 실린 기록만 이어받는다. 같은 주 재게시 때는 해당 주 최신본을 남긴다.
    week = dt.date.fromisoformat(report["checked_on"]).isocalendar()[:2]
    entries = []
    for item in (previous or {}).get("editions", []):
        if dt.date.fromisoformat(item["date"]).isocalendar()[:2] < week:
            entries.append(item)
    record = {
        "date": report["checked_on"], "asof": report["asof"], "headline": result["headline"],
        "rows": [[r["name"], r["now"], r["d"][0]] for r in result["rows"]],
        "monthly": [[m["name"], m["m"], m["v"], m["d"]] for m in result["monthly"]],
        "quarter": result["quarter_lead"], "comments": [[s[0], s[4]] for s in result["sections"]],
        "cpi_basis": data.get("cpi_basis", "")
    }
    limit = cfg["display"]["archive_weeks"]
    result["archive"] = entries[:limit]
    report["editions"] = ([record] + entries)[:limit]
    return result
