"""Preflight before building the pinned Debian overlays. Fail if the source inventory changes."""
from pathlib import Path
import re
import subprocess

CHECK = """
from pathlib import Path
expected = {
    'lib': {'apt', 'dpkg', 'misc', 'pam', 'shells.state', 'systemd'},
    'cache': {'adduser', 'apt', 'debconf', 'ldconfig'},
    'log': {'alternatives.log', 'apt', 'btmp', 'dpkg.log', 'lastlog', 'wtmp'},
    'backups': set(),
    'spool': {'mail'},
}
for folder, names in expected.items():
    path = Path('/var') / folder
    if path.resolve() != path or set(p.name for p in path.iterdir()) != names:
        raise ValueError('unexpected content in ' + folder)
for path in ('/var/lib/misc', '/var/backups'):
    if any(Path(path).iterdir()):
        raise ValueError('unexpected state')
"""
if __name__ == "__main__":
    dockerfile = Path(__file__).with_name("runtime.Dockerfile").read_text()
    refs = re.findall(r"^FROM (\S+@sha256:[0-9a-f]{64}) AS \w+-base$", dockerfile, re.M)
    if len(set(refs)) != 3:
        raise ValueError("Unexpected base set")
    for image in refs:
        subprocess.run(["docker", "run", "--rm", "--pull", "never", "--read-only", "--network", "none",
                        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                        "--entrypoint", "python", image, "-IB", "-c", CHECK], check=True, timeout=45)
