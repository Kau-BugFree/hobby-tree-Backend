"""GitHub environment-approved dispatch of a checked-in release manifest. No shell interpolation."""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.request import Request, urlopen

from contracts import REGISTRY, require, scan_gate, validate_manifest

REPOSITORY = "Kau-BugFree/hobby-tree-Backend"
ENVIRONMENT = "hobbytree-ai-production"


def manifest_path(release_id):
    require(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", release_id), "RELEASE_ID")
    return Path(__file__).parent / "releases" / (release_id + ".json")


def github_gate():
    require(os.environ.get("GITHUB_REPOSITORY") == REPOSITORY
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch", "MAIN_MANUAL_ONLY")
    require(os.environ.get("AI_RELEASE_ENABLED") == "true", "NOT_ACTIVATED")
    request = Request("https://api.github.com/repos/" + REPOSITORY + "/environments/" + ENVIRONMENT,
                      headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                               "Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=30) as response:
        environment = json.load(response)
    require(any(r.get("type") == "required_reviewers" and r.get("reviewers")
                for r in environment.get("protection_rules", [])), "ENVIRONMENT_REVIEW_REQUIRED")
    branch = environment.get("deployment_branch_policy")
    require(branch and branch.get("custom_branch_policies"), "ENVIRONMENT_BRANCH_POLICY_REQUIRED")


def aws(*args):
    p = subprocess.run(["aws", *args, "--region", "ap-northeast-2", "--output", "json"],
                       capture_output=True, timeout=60)
    require(p.returncode == 0, "AWS_REQUEST_FAILED")
    return json.loads(p.stdout)


def main(release_id):
    github_gate()
    raw = manifest_path(release_id).read_bytes()
    require(len(raw) <= 6000, "MANIFEST_TOO_LARGE")
    m = validate_manifest(json.loads(raw))
    require(m["id"] == release_id, "MANIFEST_ID_MISMATCH")
    instance = os.environ["AI_INSTANCE_ID"]
    require(re.fullmatch(r"i-[0-9a-f]{17}", instance), "INSTANCE_ID")
    version = os.environ["AI_SSM_DOCUMENT_VERSION"]
    require(re.fullmatch(r"[1-9][0-9]*", version), "PINNED_DOCUMENT_VERSION")
    state = aws("ec2", "describe-instances", "--instance-ids", instance)["Reservations"][0]["Instances"][0]
    require(state["State"]["Name"] == "running", "GPU_MUST_ALREADY_BE_RUNNING")
    repo, digest = m["image"].split("/", 1)[1].split("@")
    report = aws("ecr", "describe-image-scan-findings", "--repository-name", repo,
                 "--image-id", "imageDigest=" + digest, "--no-paginate")
    scan_gate(m, report)
    sent = aws("ssm", "send-command", "--document-name", "HobbyTree-AIImageRelease",
               "--document-version", version, "--instance-ids", instance,
               "--parameters", json.dumps({"Manifest": [base64.b64encode(raw).decode()]}),
               "--timeout-seconds", "60", "--comment", "AI image release " + release_id)
    command_id = sent["Command"]["CommandId"]
    # Record identifier before polling; runner cancellation must not imply remote rollback/success.
    print(json.dumps({"commandId": command_id, "releaseId": release_id}), flush=True)
    Path("ai-command.json").write_text(json.dumps({"commandId": command_id, "releaseId": release_id}))
    for _ in range(240):
        time.sleep(15)
        result = aws("ssm", "list-command-invocations", "--command-id", command_id, "--details")
        invocations = result["CommandInvocations"]
        if not invocations:
            continue
        status = invocations[0]["Status"]
        if status in ("Pending", "InProgress", "Delayed", "Cancelling"):
            continue
        # Never echo raw SSM output: host journal is private.
        print(json.dumps({"commandId": command_id, "status": status}))
        require(status == "Success", "HOST_FAILED_CHECK_JOURNAL")
        return
    raise ValueError("REMOTE_STATUS_UNKNOWN_DO_NOT_RETRY")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as error:
        print(json.dumps({"status": "FAILED_CHECK_COMMAND_AND_HOST_JOURNAL", "type": type(error).__name__}))
        raise SystemExit(1)
