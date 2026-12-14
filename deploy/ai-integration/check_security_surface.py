"""Verify removed vulnerable entry points in the actual production image, offline."""
import argparse
import json
import subprocess


def check(image, role):
    uid = '999:999' if role == 'db' else '10001:10001'
    command = '''
for executable in mount umount nsenter unshare infocmp; do
  if command -v "$executable" >/dev/null 2>&1; then exit 10; fi
done
test ! -e /usr/lib/systemd/systemd-homed
test ! -e /usr/lib/gnupg/tpm2daemon
if perl -MArchive::Tar -e 1 >/dev/null 2>&1; then exit 11; fi
test -z "$(find /usr /bin /sbin -xdev -type f -perm /6000 -print)"
grep -q '^CapEff:[[:space:]]*0000000000000000$' /proc/self/status
grep -q '^NoNewPrivs:[[:space:]]*1$' /proc/self/status
dpkg-query -W -f='${Package}=${Version}\\n' libsqlite3-0 libacl1 libxml2 libsystemd0 2>/dev/null || test "$?" = 1
'''
    result = subprocess.run(['docker', 'run', '--rm', '--network', 'none', '--read-only',
                             '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true',
                             '--user', uid, '--entrypoint', 'sh', image, '-ec', command],
                            capture_output=True, text=True, encoding='utf8', timeout=60)
    if result.returncode:
        raise ValueError('SECURITY_SURFACE_PROBE_FAILED:' + role)
    report = {'role': role, 'image': image, 'removedEntryPointsVerified': True,
              'probeNetwork': 'none', 'probeUser': uid,
              'packages': result.stdout.splitlines(), 'deploymentApproved': False}
    print(json.dumps(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--image', required=True)
    parser.add_argument('--role', choices=('api', 'db', 'matching'), required=True)
    args = parser.parse_args()
    check(args.image, args.role)
