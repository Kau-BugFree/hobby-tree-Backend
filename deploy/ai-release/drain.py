"""A separate per-release traffic chain; never flush existing firewall rules."""
import ipaddress
import shlex
import subprocess
import sys

def rules(address, port):
    ip = ipaddress.ip_address(address)
    if ip.version != 4 or not ip.is_private or port not in (8000, 8001, 8003):
        raise ValueError("PRIVATE_API_ONLY")
    return ["-p", "tcp", "-m", "conntrack", "--ctorigdst", str(ip), "--ctorigdstport", str(port),
            "--ctstate", "NEW", "-j", "REJECT"]


def main(action, address, port):
    rule = rules(address, int(port))
    chain = "HT_AI_REL_" + str(int(port))
    def run(*args):
        p = subprocess.run(["iptables", "-w", "10", *args], capture_output=True, timeout=20)
        if p.returncode:
            raise RuntimeError("TRAFFIC_GUARD_FAILED")
        return [shlex.split(line) for line in p.stdout.decode().splitlines()]
    def chain_exists():
        # A successful full listing distinguishes absence from lock/permission/inspection errors.
        return ["-N", chain] in run("-S")
    def owned_rules():
        entries = [row for row in run("-S", chain) if row[:2] == ["-A", chain]]
        for row in entries:
            expected = {"-p": "tcp", "-m": "conntrack", "--ctstate": "NEW", "--ctorigdst": address,
                        "--ctorigdstport": str(int(port)), "-j": "REJECT"}
            tokens = row[2:]
            if len(tokens) % 2:
                raise RuntimeError("UNEXPECTED_GUARD_RULE")
            actual = dict(zip(tokens[::2], tokens[1::2]))
            if len(actual) * 2 != len(tokens):
                raise RuntimeError("UNEXPECTED_GUARD_RULE")
            # iptables -S appends the default REJECT type and may reorder conntrack arguments.
            reject = actual.pop("--reject-with", "icmp-port-unreachable")
            if actual != expected or reject != "icmp-port-unreachable":
                raise RuntimeError("UNEXPECTED_GUARD_RULE")
        if len(entries) > 1:
            raise RuntimeError("DUPLICATE_GUARD_RULE")
        return entries
    if action == "close":
        if not chain_exists():
            run("-N", chain)
        if not owned_rules():
            run("-A", chain, *rule)
        if len(owned_rules()) != 1:
            raise RuntimeError("GUARD_NOT_INSTALLED")
        for parent in ("DOCKER-USER", "INPUT"):
            hook = ["-A", parent, "-j", chain]
            if hook not in run("-S", parent):
                run("-I", parent, "1", "-j", chain)
            if hook not in run("-S", parent):
                raise RuntimeError("GUARD_HOOK_NOT_INSTALLED")
    elif action == "open":
        if not chain_exists():
            return
        if owned_rules():
            run("-D", chain, *rule)
        if owned_rules():
            raise RuntimeError("GUARD_NOT_REMOVED")
        # Keep an empty owned chain; never delete another attempt's guard.
    else:
        raise ValueError("INVALID_ACTION")


if __name__ == "__main__":
    main(*sys.argv[1:])
