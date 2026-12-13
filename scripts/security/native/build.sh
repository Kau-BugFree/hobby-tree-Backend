#!/bin/sh
set -eu
cd /src
tar -xf expat-2.11.0.tar.xz
cd expat-2.11.0
patch --batch --fuzz=0 -p2 < ../CVE-2026-139881.patch
patch --batch --fuzz=0 -p2 < ../CVE-2026-141595.patch
patch --batch --fuzz=0 -p2 < ../CVE-2026-141596-release-context.patch
cmake -S . -B /expat-build -G Ninja -DCMAKE_BUILD_TYPE=Release -DEXPAT_BUILD_TESTS=ON -DEXPAT_BUILD_EXAMPLES=OFF -DEXPAT_BUILD_TOOLS=OFF -DEXPAT_SHARED_LIBS=ON
cmake --build /expat-build -j2
ctest --test-dir /expat-build --output-on-failure --timeout 180
cd /src
tar -xf curl-8.24.0.tar.xz
cmake -S curl-8.24.0 -B /curl-build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON -DBUILD_STATIC_LIBS=OFF -DCURL_USE_OPENSSL=ON -DCURL_USE_LIBPSL=OFF -DCURL_BROTLI=OFF -DCURL_ZSTD=OFF -DCURL_USE_LIBSSH2=OFF -DBUILD_TESTING=ON
cmake --build /curl-build -j2
cmake --build /curl-build --target testdeps -j2
TFLAGS="1 to 50" cmake --build /curl-build --target test-quiet
mkdir -p /artifact/files /artifact/provenance /artifact/tests
g++ -std=c++17 -O0 /src/aligned-new-test.cpp -o /artifact/tests/aligned-new-test
/artifact/tests/aligned-new-test
cp /expat-build/libexpat.so.1.14.0 /artifact/files/
cp /curl-build/src/curl /artifact/files/
cp -L /curl-build/lib/libcurl.so.4 /artifact/files/libcurl.so.4.8.0
cp /src/expat-2.11.0/COPYING /artifact/provenance/EXPAT-COPYING
cp /src/curl-8.24.0/COPYING /artifact/provenance/CURL-COPYING
cp /src/*lock.json /src/backport-adjustment.json /src/SHA256SUMS /artifact/provenance/
cd /artifact/files
sha256sum curl libcurl.so.4.8.0 libexpat.so.1.14.0 > /artifact/provenance/BINARY-SHA256SUMS
