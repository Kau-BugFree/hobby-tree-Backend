"""Assemble a small Debian root from installed, signed packages with their actual dpkg records."""
from pathlib import Path
import shutil
import subprocess

root = Path("/minimal")
packages = """
base-files ca-certificates gcc-14-base libc6 libc-bin libbz2-1.0 libcrypt1 libdb5.3t64
libffi8 libgcc-s1 libgdbm6t64 liblzma5 libssl3t64 libstdc++6 libzstd1
netbase openssl openssl-provider-legacy tzdata zlib1g
""".split()

def dpkg(*args):
    return subprocess.check_output(["dpkg-query", *args], text=True)


def install(path):
    source = Path(path)
    if not source.is_absolute() or ".." in source.parts:
        raise ValueError(path)
    if source.is_symlink() or source.is_file():
        dest = root / source.relative_to("/")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.is_symlink() and not dest.exists():
            shutil.copy2(source, dest, follow_symlinks=False)


records = []
for package in packages:
    status = dpkg("--status", package)
    if "Status: install ok installed" not in status:
        raise ValueError(package)
    records.append(status.rstrip())
    for name in dpkg("--listfiles", package).splitlines():
        if name.startswith(("/usr/", "/etc/", "/lib/", "/lib64/")):
            install(name)
for name in ("/etc/ssl/certs", "/etc/ca-certificates"):
    if Path(name).is_dir():
        shutil.copytree(name, root / name[1:], symlinks=True, dirs_exist_ok=True)
for name in ("/etc/nsswitch.conf", "/etc/localtime", "/etc/host.conf", "/etc/os-release",
             "/etc/debian_version", "/etc/ssl/openssl.cnf"):
    install(name)
status_file = root / "var/lib/dpkg/status"
status_file.parent.mkdir(parents=True, exist_ok=True)
status_file.write_text("\n\n".join(records) + "\n\n")
for path in root.rglob("*"):
    if not path.is_symlink() and path.is_file() and path.stat().st_mode & 0o6000:
        path.chmod(path.stat().st_mode & 0o777)
