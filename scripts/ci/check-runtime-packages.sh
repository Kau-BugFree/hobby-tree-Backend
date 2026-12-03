#!/bin/sh
# Ubuntu Jammy security floors; see docs/security/runtime-review-20261203.md.
# Run during image build and against the built image. Never access AWS or secrets.
set -eu
while read -r package minimum; do
    installed=$(dpkg-query -W -f='${db:Status-Status} ${Version}' "$package")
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
libc6 2.35-0ubuntu3.18
libc-bin 2.35-0ubuntu3.18
locales 2.35-0ubuntu3.18
libssl3 3.0.2-0ubuntu1.31
openssl 3.0.2-0ubuntu1.31
libkrb5-3 1.19.2-2ubuntu0.12
libkrb5support0 1.19.2-2ubuntu0.12
libgssapi-krb5-2 1.19.2-2ubuntu0.12
libk5crypto3 1.19.2-2ubuntu0.12
libexpat1 2.4.7-1ubuntu0.11
libsasl2-2 2.1.27+dfsg2-3ubuntu1.4
libsasl2-modules-db 2.1.27+dfsg2-3ubuntu1.4
libssh-4 0.9.6-2ubuntu0.22.04.9
libnghttp2-14 1.43.0-1ubuntu0.5
PACKAGES
