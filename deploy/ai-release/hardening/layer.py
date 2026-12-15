"""Build-only. Replace the Debian userland while retaining immutable application and CUDA layers."""
import os
from pathlib import Path
import shutil
import sys

root = Path("/minimal")
if (os.getuid() != 0 or not (root / "var/lib/dpkg/status").is_file()
        or not Path("/run/ai-image-build").is_file() or not Path("/usr/local/bin/python").is_file()):
    raise RuntimeError("Expected an isolated build stage")

# This is a container overlay. The application, CUDA wheels, user identities, and Docker
# mounts (resolv.conf, hostname and hosts) stay in place. Do not copy package metadata
# without its files or discard metadata for code retained in the final root.
for folder in ("bin", "sbin", "lib", "lib64", "libexec", "share", "include", "src", "games"):
    path = Path("/usr") / folder
    if path.is_dir():
        shutil.rmtree(path)
for folder in ("lib", "cache", "log", "backups", "spool"):
    path = Path("/var") / folder
    if path.is_dir():
        shutil.rmtree(path)
for path in Path("/etc").iterdir():
    if path.name in ("hosts", "hostname", "resolv.conf", "passwd", "group"):
        continue
    if path.is_symlink() or not path.is_dir():
        path.unlink()
    else:
        shutil.rmtree(path)
for folder in ("usr", "etc", "var"):
    shutil.copytree(root / folder, Path("/") / folder, symlinks=True, dirs_exist_ok=True)
# No installer, bundled wheel, or optional Python extension that needs ncurses/libuuid.
stdlib = Path("/usr/local/lib") / ("python%d.%d" % sys.version_info[:2])
for pattern in ("lib-dynload/_uuid.*.so", "lib-dynload/_curses*.so", "lib-dynload/readline.*.so",
                "ensurepip/_bundled/*.whl", "site-packages/pip", "site-packages/pip-*.dist-info"):
    for path in stdlib.glob(pattern):
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
for path in Path("/usr/local/bin").glob("pip*"):
    if path.name in ("pip", "pip3", "pip%d.%d" % sys.version_info[:2]):
        path.unlink()
