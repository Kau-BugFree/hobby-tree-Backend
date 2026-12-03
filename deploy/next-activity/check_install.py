"""Validate the rendered Compose inputs before an operator starts this service."""
import argparse
import ipaddress
import json
from pathlib import Path
import re
import subprocess


def validate(config, repository, digest):
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("Supply the approved sha256 digest")
    services = config["services"]
    if set(services) != {"next-activity"}:
        raise ValueError("Expected only the next-activity service")
    service = services["next-activity"]
    if service["image"] != f"{repository}@{digest}" or service["pull_policy"] != "never":
        raise ValueError("Compose must use the approved, locally pulled image")
    ports = service["ports"]
    if len(ports) != 1:
        raise ValueError("Expected one TCP port")
    port = ports[0]
    ip = ipaddress.ip_address(port.get("host_ip", "0.0.0.0"))
    private_ranges = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if ip != ipaddress.ip_address("127.0.0.1") and not any(ip in ipaddress.ip_network(r) for r in private_ranges):
        raise ValueError("Bind to loopback or the approved host private IPv4")
    if port["target"] != 8010 or str(port["published"]) != "8010" or port["protocol"] != "tcp":
        raise ValueError("Expected TCP 8010 on the host and container")
    token_file = Path(config["secrets"]["next_activity_token"]["file"])
    if not token_file.is_absolute() or not token_file.is_file():
        raise ValueError("Missing dedicated token file")
    return service["image"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", help="Approved ECR repository URI without tag or digest")
    parser.add_argument("digest", help="Digest from the reviewed ECR scan")
    args = parser.parse_args()
    compose = Path(__file__).resolve().with_name("compose.yml")
    config = json.loads(subprocess.check_output(["docker", "compose", "-f", str(compose), "config", "--format", "json"]))
    try:
        image = validate(config, args.repository, args.digest)
    except (ValueError, KeyError) as exc:
        parser.exit(1, f"Install preflight failed: {exc}\n")
    subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", image], check=True)
    print("PASS: pinned local image, private interface, service port and token file present")
