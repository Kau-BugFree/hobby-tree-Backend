#!/bin/sh
# Ubuntu Jammy security floors; see docs/security/runtime-review-20261213.md.
# Run during image build and against the built image. Never access AWS or secrets.
set -eu
# Preserve the historical Jammy guard below; the runtime now uses reviewed APK floors.
if [ -f /etc/alpine-release ]; then
    exec python3 /usr/local/lib/hobbytree/check-runtime-alpine.py
fi
# ECR shadow/ncurses names identify sources; validate installed binary packages below.
while read -r package minimum; do
    # ECR can report the sqlite3 source package although only libsqlite3-0 is installed.
    # Never install the unused CLI just to satisfy a source-package finding.
    if installed=$(dpkg-query -W -f='${db:Status-Status} ${Version}' "$package" 2>/dev/null); then
        :
    else
        query_status=$?
        if [ "$package" = sqlite3 ] && [ "$query_status" -eq 1 ] && [ -z "$installed" ]; then
            printf 'sqlite3 absent (optional CLI)\n'
            continue
        fi
        printf 'RUNTIME_PACKAGE_QUERY_FAILED %s\n' "$package" >&2
        exit 1
    fi
    status=${installed%% *}
    version=${installed#* }
    if [ "$status" != installed ] || ! dpkg --compare-versions "$version" ge "$minimum"; then
        printf 'RUNTIME_PACKAGE_REJECTED %s expected >= %s, found %s\n' "$package" "$minimum" "$installed" >&2
        exit 1
    fi
    printf '%s %s\n' "$package" "$version"
done <<'PACKAGES'
apt 2.4.15ubuntu0.1
libapt-pkg6.0 2.4.15ubuntu0.1
libpcre2-8-0 10.39-3ubuntu0.2
perl-base 5.34.0-3ubuntu1.10
libc6 2.35-0ubuntu3.19
libc-bin 2.35-0ubuntu3.19
locales 2.35-0ubuntu3.19
libssl3 3.0.2-0ubuntu1.31
openssl 3.0.2-0ubuntu1.31
libkrb5-3 1.19.2-2ubuntu0.12
libkrb5support0 1.19.2-2ubuntu0.12
libgssapi-krb5-2 1.19.2-2ubuntu0.12
libk5crypto3 1.19.2-2ubuntu0.12
libexpat1 2.4.7-1ubuntu0.13
libsasl2-2 2.1.27+dfsg2-3ubuntu1.4
libsasl2-modules-db 2.1.27+dfsg2-3ubuntu1.4
libssh-4 0.9.6-2ubuntu0.22.04.9
libnghttp2-14 1.43.0-1ubuntu0.5
libsqlite3-0 3.37.2-2ubuntu0.10
sqlite3 3.37.2-2ubuntu0.10
login 1:4.8.1-2ubuntu2.3
passwd 1:4.8.1-2ubuntu2.3
libtinfo6 6.3-2ubuntu0.4
libncurses6 6.3-2ubuntu0.4
libncursesw6 6.3-2ubuntu0.4
ncurses-base 6.3-2ubuntu0.4
ncurses-bin 6.3-2ubuntu0.4
gcc-12-base 12.3.0-1ubuntu1~22.04.4
libgcc-s1 12.3.0-1ubuntu1~22.04.4
libstdc++6 12.3.0-1ubuntu1~22.04.4
tar 1.34+dfsg-1ubuntu0.1.22.04.7
python3.10 3.10.12-1~22.04.19
python3.10-minimal 3.10.12-1~22.04.19
libpython3.10-minimal 3.10.12-1~22.04.19
libpython3.10-stdlib 3.10.12-1~22.04.19
PACKAGES
