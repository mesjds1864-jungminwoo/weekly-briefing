"""ECOS 원계열과 연합뉴스 RSS 수집. 외부 응답 본문과 키는 로그에 남기지 않는다."""
import datetime as dt
import email.utils
import json
import math
import re
import time
import official
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from decimal import Decimal, ROUND_HALF_UP

API = "https://ecos.bok.or.kr/api"
RSS = "https://www.yna.co.kr/rss/economy.xml"
KST = dt.timezone(dt.timedelta(hours=9))
MAX_BYTES = 4 * 1024 * 1024


class EcosError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _get(url, tries=3):
    if not (url.startswith(API + "/StatisticSearch/") or url in (RSS, official.URL)):
        raise EcosError("허용되지 않은 수집 경로")
    opener = urllib.request.build_opener(NoRedirect)
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 weekly-briefing/2"})
            with opener.open(req, timeout=15) as response:
                data = response.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise EcosError("응답 크기 제한 초과")
                return data
        except EcosError:
            raise
        except Exception as exc:
            if isinstance(exc, urllib.error.HTTPError) and 300 <= exc.code < 500 and exc.code != 429:
                raise EcosError(f"HTTP {exc.code}") from None
            if i == tries - 1:
                raise EcosError("접속 실패") from None
            time.sleep(2 * (i + 1))


def _call(service, key, path):
    token = urllib.parse.quote(key, safe="")
    try:
        d = json.loads(_get(f"{API}/{service}/{token}/json/kr/{path}"))
        if service not in d:
            code = d.get("RESULT", {}).get("CODE")
            raise EcosError("조회 자료 없음" if code == "INFO-200" else "ECOS 조회 거절 또는 오류")
        table = d[service]
        rows = table["row"]
        if not isinstance(rows, list) or int(table["list_total_count"]) != len(rows):
            raise EcosError("ECOS 응답 누락 또는 요청 범위 초과")
        return rows
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise EcosError("ECOS 응답 형식 오류") from None


def _search(key, s, start, end):
    fmt = "%Y%m%d" if s["cycle"] == "D" else "%Y%m"
    limit = "10" if key == "sample" else "5000"
    fields = ["1", limit, s["stat"], s["cycle"], start.strftime(fmt), end.strftime(fmt), *s["items"]]
    return _call("StatisticSearch", key, "/".join(urllib.parse.quote(i, safe="") for i in fields))


def _label(name):
    # ECOS가 이름 끝에 붙이는 각주 번호만 무시한다. 만기·시각은 유지한다.
    return re.sub(r"\s+", "", re.sub(r"\s+\d+\)\s*$", "", (name or "").strip()))


def series(key, s, start, end, meta=None):
    """정확한 코드와 명칭이 모두 맞을 때만 채택한다. 코드 변경은 수동 확인한다."""
    meta = {} if meta is None else meta
    rows = _search(key, s, start, end)
    daily = s["cycle"] == "D"
    fmt = "%Y%m%d" if daily else "%Y%m"
    result = {}
    for r in rows:
        unit = r.get("UNIT_NAME")
        if unit != meta.setdefault("unit", unit):
            raise EcosError("단일 계열에 기준 단위 혼재")
        if r.get("STAT_CODE") != s["stat"] or unit not in s.get("allowed_units", [s["unit"]]):
            raise EcosError("통계표 또는 단위 불일치")
        if s["cycle"] not in ("D", "M") or r.get("CYCLE", s["cycle"]) != s["cycle"]:
            raise EcosError("주기 불일치")
        for i in range(4):
            expected = s["items"][i] if i < len(s["items"]) else ""
            name = s["names"][i] if i < len(s["names"]) else ""
            if (r.get(f"ITEM_CODE{i+1}") or "") != expected or _label(r.get(f"ITEM_NAME{i+1}")) != _label(name):
                raise EcosError("항목 코드·만기·명칭 불일치")
        raw = r["TIME"]
        if not isinstance(raw, str) or len(raw) != (8 if daily else 6):
            raise EcosError("관측 주기 불일치")
        date = dt.datetime.strptime(raw, fmt).date()
        if not (start.strftime(fmt) <= raw <= end.strftime(fmt)):
            raise EcosError("조회 기간 밖 관측일")
        value = r.get("DATA_VALUE")
        if value in (None, "", "-"):
            continue
        v = float(value)
        lo, hi = s["range"]
        if not math.isfinite(v) or not lo <= v <= hi:
            raise EcosError("수치 범위 오류")
        stamp = date.isoformat() if daily else date.isoformat()[:7]
        if s.get("precision_from_source"):
            d = Decimal(str(value).strip())
            precision = min(6, max(0, -d.as_tuple().exponent))
            meta.setdefault("precision", {})[stamp] = precision
        if result.setdefault(stamp, v) != v:
            raise EcosError("동일 관측일 값 충돌")
    if not result:
        raise EcosError("유효 관측값 없음")
    return result


def valid_link(link, cfg):
    try:
        u = urllib.parse.urlsplit(link)
        return (u.scheme == "https" and u.netloc.lower() in cfg["hosts"]
                and u.hostname in ("www.yna.co.kr", "yna.co.kr")
                and u.path.startswith("/view/") and not re.search(r"[\s\\]", link))
    except ValueError:
        return False


def relevant_news(title, keywords):
    """기관명만 포함된 제목은 빼고 경제 지표가 명시된 기사만 고른다."""
    compact = "".join(title.split()).casefold()
    if compact.startswith(("[인사]", "[부고]")):
        return False
    terms = ("".join(word.split()).casefold() for word in keywords)
    return any(term in compact for term in terms if term not in {"", "은행", "한국은행", "한은"})


def news(cfg, today, now=None):
    """한국 시간으로 오늘을 포함한 최근 N일의 기사만 최신순으로 반환한다."""
    now = now or dt.datetime.now(KST)
    earliest = today - dt.timedelta(days=cfg["days"] - 1)
    items, failed = [], False
    for url in cfg["feeds"]:
        try:
            raw = _get(url, 2)
            if b"<!DOCTYPE" in raw.upper():
                raise EcosError("RSS 형식 오류")
            channel = ET.fromstring(raw).find("channel")
            if channel is None:
                raise EcosError("RSS 형식 오류")
            for it in channel.findall("item"):
                title = (it.findtext("title") or "").strip()
                link = (it.findtext("link") or "").strip()
                if not relevant_news(title, cfg["keywords"]):
                    continue
                try:
                    pub = email.utils.parsedate_to_datetime(it.findtext("pubDate") or "")
                    if not pub or pub.tzinfo is None or not valid_link(link, cfg):
                        raise ValueError
                    pub = pub.astimezone(KST)
                except (TypeError, ValueError, OverflowError):
                    failed = True
                    continue
                if earliest <= pub.date() <= today and pub <= now:
                    items.append({"title": title, "link": link, "published": pub.isoformat()})
        except (EcosError, ET.ParseError, LookupError, ValueError):
            failed = True
    out = []
    for item in sorted(items, key=lambda n: n["published"], reverse=True):
        if not any(n["title"] == item["title"] or n["link"] == item["link"] for n in out):
            out.append(item)
    status = ("partial" if out else "failed") if failed else ("ok" if out else "empty")
    return out[:cfg["max"]], status


def cpi_yoy(values):
    out = {}
    for month, v in values.items():
        prev = values.get(f"{int(month[:4]) - 1}{month[4:]}")
        if prev:
            delta = (Decimal(str(v)) / Decimal(str(prev)) - 1) * 100
            out[month] = float(delta.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    return out


def official_rates(today, earliest="", expected=""):
    """접속과 표 해석을 합쳐 총 네 번까지 시도한다. 매번 원문을 다시 받는다."""
    delays = (0, 3, 6, 12)
    for attempt, delay in enumerate(delays, 1):
        if delay:
            print(f"국가데이터처 물가표 재조회 · {delay}초 대기 후 {attempt}번째 시도", flush=True)
            time.sleep(delay)
        try:
            rates, basis = official.read_cpi(_get(official.URL, tries=1), today)
            latest = max(rates)
            if latest < earliest or (expected and latest != expected):
                raise ValueError("공식 물가 대상 월 불일치")
            return rates, basis
        except (EcosError, ValueError, TypeError, IndexError, OverflowError):
            if attempt == len(delays):
                raise EcosError("국가데이터처 공식 물가표 또는 대상 월 확인 실패") from None


def collect(key, cfg, today, probe=False, *, publish=False, expected_month="", previous_month=""):
    series_data, errors, metadata = {}, {}, {}
    for k, s in cfg["series"].items():
        days = (9 if s["cycle"] == "D" else 180) if probe else 830
        try:
            series_data[k] = series(key, s, today - dt.timedelta(days=days), today, meta=metadata.setdefault(k, {}))
            print(f"{k}: {len(series_data[k])}개, 최근 {max(series_data[k])}")
        except (EcosError, KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
            reason = str(exc) if isinstance(exc, EcosError) else "응답 데이터 형식 오류"
            if k in cfg["required"]:
                raise EcosError(f"필수 지표 {k} 수집 불가 ({reason})") from None
            errors[k] = reason
    basis = metadata.get("cpi", {}).get("unit", "")
    source = "missing"
    index = series_data.get("cpi", {})
    try:
        earliest = max(previous_month, max(index, default=""))
        rates, official_basis = official_rates(today, earliest, expected_month)
        series_data["cpi_yoy"] = rates
        source, basis = "official", official_basis
    except EcosError:
        if publish:
            raise EcosError("공식 물가 또는 대상 월을 확인하지 못해 게시를 중단합니다. 기존 화면을 유지합니다.") from None
        calculated = cpi_yoy(index) if not probe else {}
        if calculated:
            source = "calculated"
            series_data["cpi_yoy"] = calculated
        elif not probe:
            errors.setdefault("cpi", "물가 상승률 확인 불가")
    print(f"물가 · {source} {basis}")
    articles, status = news(cfg["news"], today)
    print(f"RSS: {status}, 기사 {len(articles)}건")
    return {"series": series_data, "metadata": metadata, "cpi_source": source, "cpi_basis": basis,
            "news": articles, "news_status": status, "errors": errors,
            "today": today.isoformat(), "source": "한국은행 경제통계시스템(ECOS)"}
