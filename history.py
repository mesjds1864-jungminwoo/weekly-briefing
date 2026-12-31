"""GitHub Actions에서만 사용. 성공한 예약·수동 게시 기록을 읽는다."""
import datetime as dt
import json
import os
import pathlib
import subprocess
import sys

KST = dt.timezone(dt.timedelta(hours=9))


def last_success():
    result = subprocess.run(
        ["gh", "run", "list", "--workflow", "publish.yml",
         "--status", "success", "--limit", "20", "--json", "databaseId,createdAt"],
        check=True, capture_output=True, text=True)
    runs = json.loads(result.stdout)
    if not isinstance(runs, list):
        raise ValueError("게시 이력 응답 오류")
    # 워크플로 조건 때문에 전체 작업이 건너뛰어진 실행은 이전 게시본이 아니다.
    for run in runs:
        detail = subprocess.run(["gh", "run", "view", str(int(run["databaseId"])), "--json", "jobs"],
                                check=True, capture_output=True, text=True)
        jobs = json.loads(detail.stdout)["jobs"]
        if any(j["name"] == "deploy" and j["conclusion"] == "success" for j in jobs):
            return run
        if not jobs or any(j["conclusion"] != "skipped" for j in jobs):
            raise ValueError("게시 성공 이력을 확인할 수 없습니다.")
    if len(runs) >= 20:
        raise ValueError("최근 이력에서 게시본을 찾지 못했습니다. 이전 기록을 확인하세요.")
    return None


def this_week(run, now):
    if not run:
        return False
    start = now.astimezone(KST)
    start = (start - dt.timedelta(days=start.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return dt.datetime.fromisoformat(run["createdAt"].replace("Z", "+00:00")) >= start


def previous(run):
    if run:
        subprocess.run(["gh", "run", "download", str(int(run["databaseId"])), "--name",
                        "run-record", "--dir", "previous"], check=True)
        if not pathlib.Path("previous/status.json").is_file():
            raise ValueError("직전 게시 기록을 읽지 못했습니다.")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        print("first=" + ("false" if run else "true"), file=f)


if __name__ == "__main__":
    if sys.argv[1:] == ["monitor"]:
        if not this_week(last_success(), dt.datetime.now(KST)):
            sys.exit("::error::이번 주 게시 성공 기록이 없습니다. 예약 상태와 실행 로그를 확인하세요.")
    elif sys.argv[1:] == ["previous"]:
        previous(last_success())
    else:
        sys.exit("history.py previous | monitor")
