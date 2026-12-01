"""Exercise a running isolated candidate over loopback, using only synthetic records."""
import argparse
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def request(path, payload=None, token=None, expected=200):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request("http://127.0.0.1:8010" + path, data=data, headers=headers)
    try:
        with urlopen(req, timeout=5) as response:
            status, body = response.status, response.read()
    except HTTPError as exc:
        status, body = exc.code, exc.read()
    if status != expected:
        raise RuntimeError(f"{path}: expected {expected}, got {status}")
    return json.loads(body)


def check(first_stage):
    token = Path("/run/secrets/next_activity_token").read_text(encoding="ascii").rstrip("\n")
    assert request("/healthz")["status"] == "ok"
    analyze = "/internal/v2/activity-feedback/analyze"
    feedback = {"recordId": 401, "status": "COMPLETED", "satisfactionScore": 4,
                "perceivedDifficulty": "APPROPRIATE", "memo": "시간이 너무 오래 걸렸어요."}
    request(analyze, feedback, expected=401)
    analysis = request(analyze, feedback, token)
    record = {"userHobbyId": 77, "recordId": analysis["recordId"],
              "completedAt": "2026-11-25T19:00:00+09:00",
              "reportedDifficulty": analysis["reportedDifficulty"],
              "aspects": [{k: a[k] for k in ("category", "polarity", "signal")} for a in analysis["aspects"]]}
    profile = request("/internal/v3/activity-feedback/profile", {"userHobbyId": 77, "records": [record]}, token)
    assert "PREFER_SHORTER" in profile["signals"]
    rank = "/internal/v2/next-activities/rank"
    for stage in (first_stage, first_stage + 5, first_stage - 1, first_stage + 6):
        candidates = [{"activityId": aid, "hobbyId": 10, "stageId": 101, "stageNumber": stage,
                       "title": f"합성 활동 {aid}", "durationMinutes": minutes, "published": True, "startable": True}
                      for aid, minutes in ((1001, 40), (1002, 10))]
        body = {"treeStatus": "ACTIVE", "hobbyId": 10, "currentStageNumber": stage,
                "candidates": candidates, "signals": profile["signals"],
                "groupPreferences": profile["groupPreferences"], "preferredDifficulty": profile["preferredDifficulty"]}
        if first_stage <= stage <= first_stage + 5:
            result = request(rank, body, token)
            assert result["status"] == "RECOMMENDED" and result["items"][0]["activityId"] == 1002
            assert result["items"][0]["stageNumber"] == stage
        else:
            request(rank, body, token, expected=422)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--upstream-one-based", action="store_true", help="diagnose the legacy AI contract")
    args = parser.parse_args()
    check(1 if args.upstream_one_based else 0)
    print("PASS: authentication, analysis, profile, ranking, stage boundaries")
