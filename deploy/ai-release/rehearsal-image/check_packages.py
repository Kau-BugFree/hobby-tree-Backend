"""Offline image contract; fail builds rather than silently accept an old package."""
import json
from pathlib import Path
import platform
import shutil
import subprocess

EXPECTED = {'libc6': '2.41-12+deb13u5', 'libc-bin': '2.41-12+deb13u5',
            'zlib1g': '1:1.3.dfsg+really1.3.1-1+deb13u1',
            'libzstd1': '1.5.7+dfsg-1+deb13u1', 'dpkg': '1.22.22'}


def check():
    if platform.machine() != 'x86_64':
        raise ValueError('REVIEWED_AMD64_ONLY')
    actual = {name: subprocess.check_output(['dpkg-query', '-W', '-f=${Version}', name],
              text=True).strip() for name in EXPECTED}
    if actual != EXPECTED:
        raise ValueError('PACKAGE_REVIEW_CHANGED')
    if shutil.which('dpkg-source') or shutil.which('nscd') or Path('/usr/share/perl5/Dpkg/Source').exists():
        raise ValueError('UNREVIEWED_SOURCE_UNPACK_OR_NSCD')
    return actual


if __name__ == '__main__':
    print(json.dumps(check(), sort_keys=True))
