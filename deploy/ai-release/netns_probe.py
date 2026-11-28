"""Real iptables probe ONLY in a newly unshared local network namespace."""
import os
import subprocess
import sys

import drain


def main():
    if sys.argv[1:] != ["--inside"]:
        return subprocess.run(["unshare", "--net", "--", sys.executable, __file__, "--inside"]).returncode
    # Never touch the caller's host firewall, even if --inside is accidentally passed manually.
    if os.readlink("/proc/self/ns/net") == os.readlink("/proc/" + str(os.getppid()) + "/ns/net"):
        raise RuntimeError("ISOLATED_NAMESPACE_REQUIRED")
    subprocess.run(["iptables", "-N", "DOCKER-USER"], check=True, capture_output=True)
    drain.main("close", "10.0.1.100", "8003")
    drain.main("close", "10.0.1.100", "8003")
    drain.main("open", "10.0.1.100", "8003")
    drain.main("open", "10.0.1.100", "8003")
    print("isolated network namespace firewall passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
