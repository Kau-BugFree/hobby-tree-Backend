# The only build context is deploy/ai-release/hardening.
FROM 494915081306.dkr.ecr.ap-northeast-2.amazonaws.com/hobbytree/ai-recommender@sha256:e75b221c6a1a240003065d2e149f80297b8ab17d01f3e4b3c17f1fca5a726d80 AS rec-base
FROM 494915081306.dkr.ecr.ap-northeast-2.amazonaws.com/hobbytree/ai-coach@sha256:f3a87a945a90489909a9fc153388623404b8e892ad87e34613092885ef52c5bb AS coach-base
FROM 494915081306.dkr.ecr.ap-northeast-2.amazonaws.com/hobbytree/ai-items@sha256:1905fd7fc7b6c42b634a5169731f78b32e2a8e69512b00e95908d135822bc49c AS item-base

FROM rec-base AS patched
USER 0:0
WORKDIR /build
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=3 -o APT::Update::Error-Mode=any update \
    && DEBIAN_FRONTEND=noninteractive apt-get -y upgrade \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libc6)" ge 2.41-12+deb13u6 \
    && dpkg --compare-versions "$(dpkg-query -W -f='${Version}' libssl3t64)" ge '3.5.10-1~deb13u1'

FROM patched AS native
RUN apt-get install -y --no-install-recommends gcc make libc6-dev libssl-dev bison flex bzip2 perl
COPY sources.py .
RUN python sources.py sqlite \
    && mkdir /sqlite \
    && gcc -O2 -fstack-protector-strong -D_FORTIFY_SOURCE=2 -fPIC -shared -Wl,-z,relro,-z,now,-soname,libsqlite3.so.0 \
       -DSQLITE_ENABLE_FTS5 -DSQLITE_ENABLE_RTREE -DSQLITE_ENABLE_COLUMN_METADATA -DSQLITE_ENABLE_MATH_FUNCTIONS \
       -DSQLITE_ENABLE_DBSTAT_VTAB -DSQLITE_ENABLE_FTS3 -DSQLITE_ENABLE_FTS3_PARENTHESIS \
       -DSQLITE_SECURE_DELETE -DSQLITE_THREADSAFE=1 -DSQLITE_USE_URI=1 \
       -o /sqlite/libsqlite3.so.0 sqlite-amalgamation-3550000/sqlite3.c -lm -ldl -lpthread

FROM native AS postgres
# TLS and SCRAM stay enabled. No LDAP, GSSAPI or SASL plugin dependency.
RUN python sources.py postgres && cd postgresql-17.12 \
    && ./configure --without-icu --without-readline --without-zlib --with-ssl=openssl \
    && make -j2 -C src/interfaces/libpq \
    && mkdir /pg && cp -L src/interfaces/libpq/libpq.so.5 /pg/libpq.so.5 \
    && cp COPYRIGHT /pg/COPYRIGHT && ! ldd /pg/libpq.so.5 | grep -E 'sasl|ldap|not found'

FROM patched AS root
COPY minimal.py .
RUN python minimal.py
COPY --from=native /sqlite /minimal/usr/lib/x86_64-linux-gnu/
RUN echo 'SQLite 3.55.0' > /minimal/usr/share/native-versions

FROM root AS item-root
COPY --from=postgres /pg/libpq.so.5 /minimal/usr/lib/x86_64-linux-gnu/
COPY --from=postgres /pg/COPYRIGHT /minimal/usr/share/doc/libpq/COPYRIGHT
RUN echo 'PostgreSQL libpq 17.12 (OpenSSL, no LDAP)' >> /minimal/usr/share/native-versions

FROM item-base AS item
USER 0:0
RUN --mount=type=bind,from=item-root,source=/minimal,target=/minimal \
    --mount=type=bind,source=layer.py,target=/run/ai-image-build \
    ["python", "-IB", "/run/ai-image-build"]
USER 10001:10001
RUN ["python", "-IB", "-c", "import ssl,sqlite3,uuid,zoneinfo; assert ssl.create_default_context().get_ca_certs() and sqlite3.sqlite_version == '3.55.0' and uuid.uuid4() and zoneinfo.ZoneInfo('Asia/Seoul'); from psycopg import pq; assert pq.version() == 170012"]

FROM rec-base AS rec
USER 0:0
RUN --mount=type=bind,from=root,source=/minimal,target=/minimal \
    --mount=type=bind,source=layer.py,target=/run/ai-image-build \
    ["python", "-IB", "/run/ai-image-build"]
RUN ["python", "-IB", "-c", "from pathlib import Path; import shutil; d=Path('/usr/local/lib/python3.11/site-packages'); [shutil.rmtree(p) for pat in ('setuptools', 'setuptools-*.dist-info', 'pkg_resources', '_distutils_hack', 'wheel', 'wheel-*.dist-info') for p in d.glob(pat)]; (d/'distutils-precedence.pth').unlink(missing_ok=True); Path('/usr/local/bin/wheel').unlink(missing_ok=True)"]
LABEL org.opencontainers.image.revision="9364bface2638fb62c54edef6782ea58d5d73df9"
USER appuser
RUN ["python", "-IB", "-c", "import ssl,sqlite3,uuid,zoneinfo; assert ssl.create_default_context().get_ca_certs() and sqlite3.sqlite_version == '3.55.0' and uuid.uuid4() and zoneinfo.ZoneInfo('Asia/Seoul')"]

FROM coach-base AS coach
USER 0:0
RUN --mount=type=bind,from=root,source=/minimal,target=/minimal \
    --mount=type=bind,source=layer.py,target=/run/ai-image-build \
    ["python", "-IB", "/run/ai-image-build"]
USER 10001:10001
RUN ["python", "-IB", "-c", "import ssl,sqlite3,uuid,zoneinfo; assert ssl.create_default_context().get_ca_certs() and sqlite3.sqlite_version == '3.55.0' and uuid.uuid4() and zoneinfo.ZoneInfo('Asia/Seoul')"]
