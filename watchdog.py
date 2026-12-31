"""GitHub 밖에서도 단독 실행할 수 있는 읽기 전용 공개 페이지 점검기."""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request

KST = dt.timezone(dt.timedelta(hours=9))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(url):
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache", "User-Agent": "Briefing-health/1"})
    with urllib.request.build_opener(NoRedirect).open(req, timeout=15) as resp:
        data = resp.read(4_000_001)
    if len(data) > 4_000_000:
        raise ValueError("페이지 크기 초과")
    return data.decode("utf-8")


def check(url, now=None):
    loc = urllib.parse.urlsplit(url)
    if loc.scheme != "https" or not loc.hostname or loc.username or loc.password or loc.query or loc.fragment:
        raise ValueError("공개 사이트의 HTTPS 기본 주소를 입력하세요.")
    prefix = url.removesuffix("index.html").rstrip("/") + "/"
    now = (now or dt.datetime.now(KST)).astimezone(KST)
    monday = now.date() - dt.timedelta(days=now.weekday())
    if now < dt.datetime.combine(monday, dt.time(9, 17), KST):
        monday -= dt.timedelta(weeks=1)
    query = "?check=" + str(int(now.timestamp()))
    state = json.loads(download(prefix + "health.json" + query))
    if state["schema"] != 1:
        raise ValueError("알 수 없는 상태 파일")
    posted = dt.date.fromisoformat(state["checked_on"])
    observed = dt.date.fromisoformat(state["asof"])
    if not monday <= posted <= now.date() or not 0 <= (posted - observed).days <= 10:
        raise ValueError("게시 누락 또는 관측일 오류")
    html = download(prefix + "index.html" + query)
    if (f'<meta name="briefing-checked" content="{posted}">' not in html or
            f'<meta name="briefing-asof" content="{observed}">' not in html):
        raise ValueError("공개 페이지와 상태 파일 불일치")
    return f"정상 · 게시 확인일 {posted}, 시장 기준일 {observed}, 참고 사항 {int(state['warnings'])}건"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", default=os.getenv("BRIEFING_URL", ""))
    parser.add_argument("--popup", action="store_true", help="Windows에서 실패할 때만 창으로 알림")
    args = parser.parse_args()
    try:
        print(check(args.url))
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
        message = "주간 브리핑의 갱신을 확인할 수 없어요. 공개 주소와 게시 이력을 확인하세요."
        if args.popup and sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, "주간 경제노트", 0x30)
        sys.exit(f"::error::{message} ({type(exc).__name__})")


if __name__ == "__main__":
    main()
