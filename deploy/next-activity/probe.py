"""Exercise a running isolated candidate over loopback, using only synthetic records."""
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


def to_ai_stage(stage):
    if type(stage) is not int or not 0 <= stage <= 5:
        raise ValueError("Backend stage must be an integer from 0 to 5")
    return stage + 1


def to_backend_stage(stage):
    if type(stage) is not int or not 1 <= stage <= 6:
        raise ValueError("AI stage must be an integer from 1 to 6")
    return stage - 1


def check():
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
    stage_pairs = [(stage, stage) for stage in range(6)] + [(5, 4)]
    for current_stage, candidate_stage in stage_pairs:
        candidates = [{"activityId": aid, "hobbyId": 10, "stageId": 101 + candidate_stage, "stageNumber": candidate_stage,
                       "title": f"합성 활동 {aid}", "durationMinutes": minutes, "published": True, "startable": True}
                      for aid, minutes in ((1001, 40), (1002, 10))]
        body = {"treeStatus": "ACTIVE", "hobbyId": 10, "currentStageNumber": to_ai_stage(current_stage),
                "candidates": [dict(c, stageNumber=to_ai_stage(c["stageNumber"])) for c in candidates],
                "signals": profile["signals"],
                "groupPreferences": profile["groupPreferences"], "preferredDifficulty": profile["preferredDifficulty"]}
        result = request(rank, body, token)
        assert result["status"] == "RECOMMENDED" and result["items"][0]["activityId"] == 1002
        for item in result["items"]:
            assert item["stageId"] == 101 + candidate_stage and to_backend_stage(item["stageNumber"]) == candidate_stage

    # Keep the other field valid so neither field's validation masks a regression in the other.
    for invalid in (0, 7):
        request(rank, dict(body, currentStageNumber=invalid), token, expected=422)
        request(rank, dict(body, candidates=[dict(body["candidates"][0], stageNumber=invalid)]), token, expected=422)
    for convert, invalid_values in ((to_ai_stage, (-1, 6, None, True)), (to_backend_stage, (0, 7, None, True))):
        for value in invalid_values:
            try:
                convert(value)
            except ValueError:
                continue
            raise AssertionError("Out-of-contract stage accepted")


if __name__ == "__main__":
    check()
    print("PASS: authentication, analysis, profile, ranking and six synthetic backend/AI stage round trips")
