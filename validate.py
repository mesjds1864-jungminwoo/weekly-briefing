"""실자료를 게시용 HTML로 넘기기 전에 실행하는 검사."""
import datetime as dt
from analyze import NAMES, observation, qend_before, year_ago, period
from fetch import EcosError


def working_lag(start, end, closed):
    count = 0
    while start < end:
        if start.weekday() < 5 and start.isoformat() not in closed:
            count += 1
        start += dt.timedelta(days=1)
    return count


def validate(data, cfg, today, previous=None, probe=False):
    policy = cfg["validation"]
    series = data["series"]
    errors = data.setdefault("errors", {})
    required = cfg["required"]
    if set(required) != set(NAMES):
        raise EcosError("필수 지표 목록 불일치")
    latest, observations = {}, {}
    for k in required:
        if not series.get(k):
            raise EcosError(f"{k} 필수 관측값 없음")
        last = dt.date.fromisoformat(max(series[k]))
        if not 0 <= (today - last).days <= policy["max_calendar_days"]:
            raise EcosError(f"{k} 최신일 오류 ({last})")
        if working_lag(last + dt.timedelta(days=1), today, policy["market_closures"]) > policy["max_weekdays"]:
            raise EcosError(f"{k} 미갱신 ({last})")
        latest[k] = last.isoformat()
    # 기준금리는 휴장일의 시장 기준일을 바꾸지 않는다. 실제 관측일은 별도로 남긴다.
    asof = dt.date.fromisoformat(min(latest[k] for k in required if k != "base"))
    if previous is not None:
        if previous["asof"] > asof.isoformat():
            raise EcosError("기준일이 직전 게시본보다 이전입니다")
        for k in required:
            if previous["latest"][k] > latest[k]:
                raise EcosError(f"{k} 최신일이 직전 게시본보다 이전입니다")
    p = period(asof)
    targets = {"now": asof, "week": asof - dt.timedelta(days=7),
               "previous_quarter": qend_before(asof), "year": year_ago(asof),
               "period_end": p["t"], "period_start": p["base"]}
    for k in required:
        s = series[k]
        checks = {}
        for label, target in targets.items():
            date, value = observation(s, target, policy["max_calendar_days"])
            checks[label] = {"date": date, "value": value}
        observations[k] = checks
        if checks["now"]["value"] is None:
            raise EcosError(f"{k} 기준일 관측값 없음")
        if probe:
            continue
        for label in ("week", "previous_quarter", "period_end", "period_start"):
            if checks[label]["value"] is None:
                raise EcosError(f"{k} 비교 관측값 없음 ({label})")
        if checks["week"]["date"] >= checks["now"]["date"]:
            raise EcosError(f"{k} 전주와 이번 주 관측일 중복")
        delta = abs(checks["now"]["value"] - checks["week"]["value"])
        abnormal = (delta / checks["week"]["value"] * 100 > policy["max_weekly_fx_pct"]
                    if k == "fx" else delta > policy["max_weekly_rate_pp"])
        if abnormal:
            raise EcosError(f"{k} 주간 변동폭 검토 필요")

    for k, spec in cfg["series"].items():
        if spec["cycle"] != "M" or k not in series:
            continue
        s = series[k]
        month = max(s)
        latest[k] = month
        age = (today.year - int(month[:4])) * 12 + today.month - int(month[5:])
        if not 0 <= age <= spec["max_age_months"]:
            errors[k] = f"공표 지연 또는 대상 월 오류 ({month})"
        elif previous and previous["latest"].get(k, "") > month:
            errors[k] = "직전 게시본보다 이전 월"
        else:
            prev = (dt.date.fromisoformat(month + "-01") - dt.timedelta(days=1)).isoformat()[:7]
            if k != "cpi" and prev in s and abs(s[month] - s[prev]) > policy["max_monthly_change_pp"]:
                errors[k] = "월간 변동폭 검토 필요"
            if k == "cpi" and data.get("cpi_source") != "official" and not probe and month not in series.get("cpi_yoy", {}):
                errors[k] = "전년 동월 지수 없음"
        if k in errors:
            series.pop(k, None)
            if k == "cpi" and data.get("cpi_source") != "official":
                series.pop("cpi_yoy", None)
            latest.pop(k, None)

    warnings = [f"{k} · {v}" for k, v in errors.items()]
    if data.get("cpi_source") == "calculated":
        warnings.append("공식 물가표를 확인하지 못해 한국은행 지수로 계산했어요.")
    if data.get("news_status") in ("failed", "partial"):
        warnings.append("뉴스 수집 또는 형식 확인 필요")
    if not cfg.get("events") or max(e[0] for e in cfg["events"]) <= (
            today + dt.timedelta(days=policy["event_warning_days"])).isoformat():
        warnings.append("경제 일정 갱신 필요")
    data["warnings"] = warnings
    return {"asof": asof.isoformat(), "latest": latest, "observations": observations,
            "checked_on": today.isoformat(), "warnings": warnings,
            "cpi_source": data.get("cpi_source"), "cpi_basis": data.get("cpi_basis"),
            "cpi_yoy": series.get("cpi_yoy", {}),
            "news_status": data.get("news_status"), "news_count": len(data.get("news", [])),
            "series": {k: {"stat": s["stat"], "items": s["items"], "names": s["names"],
                           "cycle": s["cycle"], "unit": data.get("metadata", {}).get(k, {}).get("unit", s["unit"]), "count": len(series[k]),
                           "latest_value": series[k][latest[k]]}
                       for k, s in cfg["series"].items() if k in latest}}
