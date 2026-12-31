"""미리보기, 공개 표본 점검, 실자료 검증, 예약 게시 후보 생성을 분리한다."""
import argparse
import datetime as dt
import json
import getpass
import os
import pathlib
import re
import shutil
import sys
import tempfile
from analyze import analyze
from edition import edition
from fetch import collect, EcosError, KST, cpi_yoy
from render import render
from validate import validate

ROOT = pathlib.Path(__file__).resolve().parent


def read(p):
    return p.read_text(encoding="utf-8-sig")


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False,
                               allow_nan=False) + "\n", encoding="utf-8")


def demo_issue(data, cfg, today):
    """샘플에만 쓰는 지난 호 예시. 월간 통계는 한 달 이전 시점으로 가정한다."""
    series = {}
    for k, seq in data["series"].items():
        if not seq:
            continue
        limit = (today - dt.timedelta(days=8)).isoformat() if len(max(seq)) == 10 else max(seq)
        series[k] = {m: v for m, v in seq.items() if m <= limit and (len(m) == 10 or m != max(seq))}
    past = dict(data, series=series)
    report = {"checked_on": (today - dt.timedelta(days=7)).isoformat()}
    edition(analyze(past), past, cfg, report, None)
    return report


def authorized_publish():
    event = os.getenv("GITHUB_EVENT_NAME")
    if event == "schedule":
        return os.getenv("AUTO_PUBLISH") == "true"
    return (event == "workflow_dispatch" and os.getenv("GITHUB_RUN_ATTEMPT", "1") == "1"
            and os.getenv("PUBLISH_CONFIRM") == "지금 게시합니다"
            and os.getenv("GITHUB_REF", "").startswith("refs/heads/")
            and os.getenv("GITHUB_REF") == "refs/heads/" + os.getenv("DEFAULT_BRANCH", ""))


def build(argv=None, today=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--data", type=pathlib.Path, help="로컬 파일로 시험용 화면 생성")
    source.add_argument("--verify", action="store_true", help="ECOS 실자료 검증만 수행 (기본)")
    source.add_argument("--probe", action="store_true", help="공개 sample 키로 단기 응답만 검사")
    source.add_argument("--candidate", action="store_true", help="GitHub 게시 작업 전용")
    parser.add_argument("--ask-key", action="store_true", help="로컬 실자료 검증용 키를 숨김 입력")
    parser.add_argument("--previous", type=pathlib.Path, help="직전 성공한 게시의 status.json")
    args = parser.parse_args(argv)
    mode = "preview" if args.data else "probe" if args.probe else "candidate" if args.candidate else "verify"
    today = today or dt.datetime.now(KST).date()
    cfg = json.loads(read(ROOT / "config.json"))
    dest = ROOT / "out" / mode
    if args.ask_key and (mode != "verify" or not sys.stdin.isatty()):
        parser.error("--ask-key는 대화형 터미널에서 실자료를 검증할 때만 쓸 수 있습니다.")
    if args.candidate:
        if not authorized_publish():
            raise EcosError("게시 권한과 실행 조건을 확인하세요.")
        if dest.exists():
            raise EcosError("이전 게시 후보가 있습니다. 깨끗한 작업 폴더가 필요합니다.")
        if not args.previous and os.getenv("FIRST_PUBLICATION") != "true":
            raise EcosError("직전 게시 기록이 필요합니다.")
    if args.previous and mode not in ("verify", "candidate"):
        parser.error("--previous는 실자료 검증과 게시 후보 생성에만 쓸 수 있습니다.")
    previous = json.loads(read(args.previous)) if args.previous else None
    if args.previous and (not isinstance(previous, dict) or previous.get("mode") != "candidate"):
        raise EcosError("직전 게시 기록 형식 오류")
    if args.data:
        data = json.loads(read(args.data))
        if "cpi" in data["series"] and data.get("cpi_source") != "official":
            data["series"]["cpi_yoy"] = cpi_yoy(data["series"]["cpi"])
            data["cpi_source"] = "calculated"
            data.setdefault("cpi_basis", cfg["series"]["cpi"]["unit"])
        today = dt.date.fromisoformat(data.get("today", today.isoformat()))
        report = {"mode": mode, "checked_on": today.isoformat()}
        if data.get("demo_previous"):
            previous = demo_issue(data, cfg, today)
    else:
        key = "sample" if args.probe else os.environ.get("ECOS_API_KEY", "").strip()
        if args.ask_key:
            key = getpass.getpass("ECOS 인증키 (저장하지 않음) > ").strip()
        if not args.probe and (not key or key == "sample"):
            raise EcosError("실자료 검증에는 ECOS_API_KEY가 필요합니다. 공개 표본은 --probe로 점검하세요.")
        expected = os.getenv("EXPECTED_CPI_MONTH", "").strip() if args.candidate else ""
        if expected and not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", expected):
            raise EcosError("게시 확인용 물가 대상 월은 YYYY-MM 형식으로 입력하세요.")
        prior = (previous or {}).get("monthly_state", {}).get("cpi_yoy", {})
        data = collect(key, cfg, today, probe=args.probe, publish=args.candidate,
                       expected_month=expected, previous_month=prior.get("month", "") if args.candidate else "")
        if args.candidate:
            month = max(data["series"].get("cpi_yoy", {}), default="")
            if (data.get("cpi_source") != "official" or not month or month < prior.get("month", "")
                    or (expected and month != expected)):
                raise EcosError("공식 물가와 대상 월을 확인할 수 없어 게시를 중단합니다.")
        report = validate(data, cfg, today, previous=previous, probe=args.probe)
        report["mode"] = mode
        for msg in report["warnings"]:
            print("주의 · " + msg)
    if not args.probe:
        result = analyze(data)
        if not args.data and result["asof"].isoformat() != report["asof"]:
            raise EcosError("검증 기준일과 분석 기준일이 다릅니다.")
        edition(result, data, cfg, report, previous)
        html = render(result, data, cfg, today, mode=mode)
    dest.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = pathlib.Path(tmp) / mode
        audit = stage / "audit"
        audit.mkdir(parents=True)
        save_json(audit / "status.json", report)
        if not args.probe:
            save_json(audit / "numbers.json", {"series": data["series"], "today": today.isoformat(),
                                                  "metadata": data.get("metadata", {}),
                                                  "cpi_source": data.get("cpi_source"),
                                                  "cpi_basis": data.get("cpi_basis", "")})
            site = stage / "site"
            site.mkdir()
            (site / "index.html").write_text(html, encoding="utf-8")
            if args.candidate:
                save_json(site / "health.json", {"schema": 1, "checked_on": report["checked_on"],
                                                "asof": report["asof"], "warnings": len(report["warnings"])})
            for name in ("pretendard.woff2", "OFL.txt"):
                shutil.copyfile(ROOT / "assets" / name, site / name)
        if not dest.exists():
            stage.rename(dest)
        else:
            # 미리보기와 검증은 생성에 성공한 파일만 교체한다.
            for path in sorted(stage.rglob("*")):
                if path.is_file():
                    target = dest / path.relative_to(stage)
                    target.parent.mkdir(exist_ok=True, parents=True)
                    path.replace(target)
    print(f"완료 · {dest.relative_to(ROOT)} (외부 게시 없음)")
    if args.probe:
        print("공개 표본만 점검했습니다. 장기 이력과 전년 동월 비교는 --verify로 확인하세요.")
    return report


def main():
    try:
        build()
    except EcosError as exc:
        sys.exit(f"중단 · {exc}")
    except (OSError, KeyError, AttributeError, TypeError, ValueError, ArithmeticError) as exc:
        sys.exit(f"중단 · 입력 자료 또는 파일 확인 필요 ({type(exc).__name__})")


if __name__ == "__main__":
    main()
