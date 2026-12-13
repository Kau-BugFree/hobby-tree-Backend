#!/bin/sh
set -eu
cd /src
curl --fail --show-error --location --proto '=https' --tlsv1.2 --output expat-2.11.0.tar.xz https://github.com/libexpat/libexpat/releases/download/R_2_11_0/expat-2.11.0.tar.xz
curl --fail --show-error --location --proto '=https' --tlsv1.2 --output curl-8.24.0.tar.xz https://curl.se/download/curl-8.24.0.tar.xz
sha256sum -c SHA256SUMS
