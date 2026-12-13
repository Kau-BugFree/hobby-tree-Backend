# 잔여 런타임 보안 수정 제안 — 2026-12-14 / #476

## 변경과 범위

#475의 보안 하한을 적용해도 Trivy Medium 52 / Low 22, package findings 74건
(CVE 40개)이 남았다. Ubuntu 공식 상태는 20 Vulnerable / 20 fix deferred였다.
기존 Ubuntu 기반에 예외를 넣지 않고 runtime만 pinned Temurin Java 21 Alpine으로 전환한다.
build/auth-tests는 기존 Jammy JDK를 유지한다. Java/SQL/API/운영 설정은 변경하지 않는다.

기반 index `sha256:5d7689f47d670aca766b9503a70bccc2d73b4eb9221ae8f714ae958313c4ce70`,
amd64 `sha256:c788d7d9ddc1cf0cf38a1735e14792eb2ff4dc6886e9658771095b7e36a69523`.
Temurin 21.0.13.1+2, Alpine 3.24.4, musl 1.2.6, Python 3.14.11을 검토했다.
glibc→musl은 바이너리 호환성을 가정할 수 없으므로 실제 운영 JAR/설정 검증/TLS/Redis/DB
기능 회귀와 별도 성능 기준선이 필요하다. 운영과 같은 OS라고 표기하지 않는다.

## 스캐너 0건만으로 선택하지 않은 이유

기본 Alpine 후보도 Trivy 0건이었지만 curl 8.23.0과 Expat 2.11.0은 공개 상류 취약점이
남아 있었다. Wolfi 후보는 curl 8.24.0이지만 Expat 및 glibc 수정 근거가 부족했고,
실제 Chainguard 공급자 보안 DB에 항목이 없었다. community secdb를 실제 공급자
수정 근거로 바꾸지 않았다. 해당 후보와 실패 기록은 로컬에 보존했다.

## 공개 소스의 실제 네이티브 수정

- curl 8.24.0 공식 release source와 SHA256을 고정해 실제 `/usr/bin/curl`과
  `/usr/lib/libcurl.so.4.8.0`을 교체한다. OpenSSL/zlib를 사용하며 기존 curl의
  LDAP/SSH/HTTP2 등 옵션 전체를 유지한다고 주장하지 않는다. 제품은 고정 healthcheck와
  CI HTTP/TLS probe에 curl을 쓰므로 해당 호출을 재검증한다.
- Expat 2.11.0 공식 release source와 병합된 PR [1542](https://github.com/libexpat/libexpat/pull/1542),
  [1535](https://github.com/libexpat/libexpat/pull/1535), [1545](https://github.com/libexpat/libexpat/pull/1545)를
  순서대로 적용한다. PR1545는 release에 없는 무관한 master 테스트 등록 문맥 한 줄만
  두 hunk에서 제거했다. 수정 코드와 새 회귀 테스트는 바꾸지 않았으며 원문·조정본·각 해시를 보존한다.
- 소스/패치 SHA256 확인 후 **network=none** 빌드와 전체 Expat CTest,
  curl 상류 1~50번 테스트를 수행한다. compilers와 테스트 도구는 최종 runtime에 복사하지 않는다.
- GnuPG는 Temurin 설치 때 사용된 도구여서 `apk del gnupg`로 정상 제거한다.
  APK inventory를 지우거나 위조하지 않는다. 패키지 DB의 curl 8.23.0 / Expat 2.11.0
  표기는 유지되므로 실제 custom binary와 다를 수 있다. source/patch/license/binary 해시를
  `/usr/share/hobbytree/native-security`에 기록하고 별도 native component로 검토한다.
- 오프라인 guard는 배포판/Java vendor·major·patch, 실제 APK comparator와 패키지 하한,
  GnuPG 부재, 원본 소스 lock 해시, 3개 실제 바이너리 해시, ABI symlink, 실행 curl 버전을 검사한다.
  이 검증은 공급자 서명이나 임의 코드 변조 방지 체계의 대체물이 아니다.

## 74개 package finding의 40개 CVE 해소 경로

같은 source CVE가 여러 binary package에 반복 보고된 항목을 CVE별로 묶었다.
패키지 부재와 실제 수정, 해당 build 분기 부재를 구분하며 ignore/VEX suppression을 추가하지 않는다.

| CVE | 기존 source | 새 후보의 처리 근거 |
|---|---|---|
| CVE-2021-31879 | wget | 영향 source `wget` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2022-27943 | gcc-12 | libiberty와 nm/nm-new 미설치. libgcc/libstdc++와 취약한 demangler를 구분한다. |
| CVE-2022-41409 | pcre2 | 영향 source `pcre2` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2022-4899 | libzstd | 취약한 zstd CLI 미설치. zstd-libs 1.6.0만 남는다. |
| CVE-2024-10524 | wget | 영향 source `wget` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2024-56433 | shadow | 영향 source `shadow` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2025-66382 | expat | Expat 2.11.0은 CNA의 영향 상한 2.7.5 이후. |
| CVE-2026-102473 | dash | 영향 source `dash` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-102474 | dash | 영향 source `dash` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-104357 | libtirpc | 영향 source `libtirpc` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-105712 | gnupg2 | JRE 설치 전용 gnupg와 gpg 의존성은 apk del로 정상 제거. |
| CVE-2026-111951 | curl | 공식 curl 8.24.0 소스 빌드로 실제 curl/libcurl ABI 파일 교체. HTTP/파일 상류 테스트 50개 통과. |
| CVE-2026-112060 | rtmpdump | 영향 source `rtmpdump` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-112061 | rtmpdump | 영향 source `rtmpdump` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-114583 | python3.10 | Alpine 3.24 공식 secdb의 수정 버전 충족: 3.14.10-r0. |
| CVE-2026-120666 | openssl | Alpine 3.24 공식 secdb의 수정 버전 충족: 3.5.10-r0. |
| CVE-2026-121481 | openssl | OpenSSL 3.5.10은 CNA가 명시한 해당 안정 계열 수정 버전. |
| CVE-2026-121757 | glibc | 영향 source `glibc` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-121876 | systemd | 영향 source `systemd` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-124334 | curl | 공식 curl 8.24.0 소스 빌드로 실제 curl/libcurl ABI 파일 교체. HTTP/파일 상류 테스트 50개 통과. |
| CVE-2026-125700 | curl | 공식 curl 8.24.0 소스 빌드로 실제 curl/libcurl ABI 파일 교체. HTTP/파일 상류 테스트 50개 통과. |
| CVE-2026-127039 | gnutls28 | GnuTLS source package/공유 라이브러리 미설치. curl은 OpenSSL 3.5.10에 연결. |
| CVE-2026-141999 | libtirpc | 영향 source `libtirpc` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-145112 | glibc | 영향 source `glibc` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-145576 | sqlite3 | SQLite 3.54.1은 CNA 수정 하한 3.53.2 / 3.54.0 이후. |
| CVE-2026-145577 | sqlite3 | SQLite 3.54.1은 CNA 수정 하한 3.53.2 / 3.54.0 이후. |
| CVE-2026-148636 | perl | 영향 source `perl` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-16599 | wget | 영향 source `wget` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-40228 | systemd | 영향 source `systemd` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-40558 | perl | 영향 source `perl` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-67693 | gnutls28 | GnuTLS source package/공유 라이브러리 미설치. curl은 OpenSSL 3.5.10에 연결. |
| CVE-2026-85231 | libtirpc | 영향 source `libtirpc` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-85977 | libtirpc | 영향 source `libtirpc` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-88647 | gnutls28 | GnuTLS source package/공유 라이브러리 미설치. curl은 OpenSSL 3.5.10에 연결. |
| CVE-2026-88648 | gnutls28 | GnuTLS source package/공유 라이브러리 미설치. curl은 OpenSSL 3.5.10에 연결. |
| CVE-2026-91094 | dpkg | 영향 source `dpkg` 미설치. 다른 libc/도구의 같은 기능을 같은 CVE로 간주하지 않는다. |
| CVE-2026-95184 | gnutls28 | GnuTLS source package/공유 라이브러리 미설치. curl은 OpenSSL 3.5.10에 연결. |
| CVE-2026-95210 | gnutls28 | GnuTLS source package/공유 라이브러리 미설치. curl은 OpenSSL 3.5.10에 연결. |
| CVE-2026-95619 | gcc-12 | GCC 15.2.0 libstdc++ 실제 정렬 new는 posix_memalign 경로. 영향받는 size 반올림 분기 없음. 실제 런타임 SIZE_MAX 경계 회귀를 빌드 게이트로 강제. |
| CVE-2026-95690 | openssl | OpenSSL 3.5.10은 CNA가 명시한 해당 안정 계열 수정 버전. |

공급자 비교 자료: [Alpine 3.24 main secdb](https://secdb.alpinelinux.org/v3.24/main.json),
[community secdb](https://secdb.alpinelinux.org/v3.24/community.json),
[curl advisories](https://curl.se/docs/vulnerabilities.html),
[CNA 원문](https://cveawg.mitre.org/api/cve/CVE-2026-95619),
[GCC 15.2.0 aligned new](https://gcc.gnu.org/git/?p=gcc.git;a=blob;f=libstdc++-v3/libsupc++/new_opa.cc;hb=releases/gcc-15.2.0),
[ncurses 수정 patchlevel](https://security-tracker.debian.org/tracker/CVE-2023-50495).
다른 배포판의 패키지 버전을 Alpine 패키지 수정 버전으로 대신 쓰지 않는다.

## 검증과 부하 시험 게이트

이 문서는 수정 설계이며 각 최종 정확한 이미지의 실행 결과는 PR에 따로 기록한다.
원래 Critical/High 22개 CVE도 재유입 검사 대상이다. native overlay는 scanner package
inventory만으로 검증할 수 없어 위 상류 근거·실행 검증을 함께 요구한다.
새 미검토 취약점이나 검증 실패가 있으면 부하 게이트를 열지 않는다.

운영 동작 비교용 후보에는 정확한 운영 revision `76a36f37c569e7e37375d7b340e8a6c66aadac7f`의
JAR SHA256 `ad2cf604d75c06b2cf892c02bf690d9aa26b94cccf99e7394526faa1983ccf60`와
공개 진입점/validator를 바이트 그대로 조합하고 빌드 후 재추출 대조한다.
새 develop JAR의 분석 주기·알림 차이를 운영 성능으로 섞지 않는다.

부하 계획은 t3.small 2vCPU/2GiB(unlimited credits), backend 1GiB/1.5 CPU,
Redis 384MiB/0.5 CPU, 별도 db.t4g.micro PostgreSQL 17.11 gp3 20GiB Single-AZ,
g6f.large L4 분할 환경을 기준으로 준비한다. 새 격리 자원과 합성 데이터/모의 AI로
API p95/오류율/처리량, 60초 max50 분석 대기열·처리량·복구, CPU credits/memory/OOM을
분리 측정한다. 실제 GPU AI를 포함하려면 중단 중인 나머지 이미지 5개의 보안 검토도 필요하다.
독립 60분 이내 자동정지와 실패 복구·정리 검증 없이 기동하지 않는다.
운영 서비스·Secret·DB·기존 사본·실패 기록·예약은 보존한다.
새 ECR 게시, AWS 유료 자원 생성/실부하/실제 유료 API는 이 PR의 실행 범위에 포함하지 않는다.
