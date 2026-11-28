"""A separate per-release traffic chain; never flush existing firewall rules."""
import ipaddress
import subprocess
import sys

CHAIN = "HT_AI_RELEASE"


def rules(address, port):
    ip = ipaddress.ip_address(address)
    if ip.version != 4 or not ip.is_private or port not in (8000, 8001, 8003):
        raise ValueError("PRIVATE_API_ONLY")
    return ["-p", "tcp", "-m", "conntrack", "--ctorigdst", str(ip), "--ctorigdstport", str(port),
            "--ctstate", "NEW", "-j", "REJECT"]


def main(action, address, port):
    rule = rules(address, int(port))
    def run(*args, optional=False):
        p = subprocess.run(["iptables", "-w", "10", *args], capture_output=True, timeout=20)
        if not optional and p.returncode:
            raise RuntimeError("TRAFFIC_GUARD_FAILED")
        return p.returncode == 0
    if action == "close":
        if not run("-S", CHAIN, optional=True):
            run("-N", CHAIN)
        if not run("-C", CHAIN, *rule, optional=True):
            run("-A", CHAIN, *rule)
        for parent in ("DOCKER-USER", "INPUT"):
            if not run("-C", parent, "-j", CHAIN, optional=True):
                run("-I", parent, "1", "-j", CHAIN)
    elif action == "open":
        if run("-C", CHAIN, *rule, optional=True):
            run("-D", CHAIN, *rule)
        # Keep an empty owned chain; never delete another attempt's guard.
    else:
        raise ValueError("INVALID_ACTION")


if __name__ == "__main__":
    main(*sys.argv[1:])
