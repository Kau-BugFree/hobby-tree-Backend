# Backend runtime 보안 검토 — 2026-12-03 / Issue #409

## 범위와 결정

main `4d6e31768ff01ee98bf42162fd8a1c0936b14f55`의 배포 실행
[47071488376](https://github.com/Kau-BugFree/hobby-tree-Backend/actions/runs/47071488376)은
게시 후 Basic scan에서 미검토 항목을 발견해 SSM 배포 전에 중단됐다.
검사 완료 시각은 `2026-12-03T10:12:28Z`, 대상 digest는
`sha256:ca52e35a7a5fdadd98730c66f4019d3658d6c323eac7471410f8a8ffd4de6e56`이다.

HIGH 44 / MEDIUM 57 / LOW 8 / UNDEFINED 1 = **110개 패키지 finding, 33개 고유 공지**다.
소스 패키지와 여러 바이너리가 함께 집계되므로 이를 110개의 서로 다른 CVE로 해석하지 않는다.
JRE 21과 베이스 digest를 유지하고 영향받는 Ubuntu 패키지를 명시적으로 갱신한다.
보안 검사 예외 목록은 변경하지 않는다. 아래 영향 판단은 예외 승인이나 재검사 통과를 의미하지 않는다.
새 이미지의 ECR 게시·재검사는 별도 승인 후 필요하며, DB/운영 설정/GPU/유료 API는 변경하지 않는다.

## 실행 경로와 영향

이전 배포 artifact를 로컬 Docker에서 조사했다. JVM launcher는 `libc`에 직접 연결되며,
`/usr/bin/python3`는 `libexpat`에 연결된다. `curl`은 nghttp2·libssh·Kerberos·LDAP·SASL을
전이 의존성으로 로드한다. 단순히 애플리케이션에서 직접 import하지 않는다는 이유로 무시하지 않는다.

| 계열 | 실제 경로 및 위험 판단 | 갱신 전 → 빌드 최소 버전 |
|---|---|---|
| glibc | JVM/Python/curl의 기본 C 런타임. DNS·로더·환경변수 관련 경로가 있어 패치 필요. Power8 전용 결함은 amd64와 다르고, nscd 데몬은 실행하지 않지만 계열 전체를 갱신 | 2.35-0ubuntu3.15 → 2.35-0ubuntu3.18 |
| krb5 | curl의 GSS 의존성. 코드 검색에서 Kerberos/GSS 인증 및 KDC/kadmind 서버 경로를 확인하지 못함. 공격 경로 미확인은 무영향 증명이 아니므로 설치된 라이브러리 4개 갱신 | 1.19.2-2ubuntu0.10 → 1.19.2-2ubuntu0.12 |
| expat | Python 구성 검증기의 런타임 의존성. 검증기는 properties/JSON을 다루며 사용자 XML 파서 호출은 확인되지 않음. XML 증폭·범위 초과·문자열 처리 결함을 패치 | 2.4.7-1ubuntu0.9 → 2.4.7-1ubuntu0.11 |
| cyrus-sasl2 | curl→LDAP→SASL 의존성. DIGEST-MD5/SCRAM 서버를 제공하지 않음. PostgreSQL JDBC의 Java 인증과 동일 구현으로 간주하지 않음. 두 설치 바이너리 갱신 | 2.1.27+dfsg2-3ubuntu1.2 → 2.1.27+dfsg2-3ubuntu1.4 |
| libssh | curl 의존성. 현재 healthcheck는 loopback HTTP이며 SSH/SFTP/ProxyCommand를 호출하지 않음. 공급자 수정 버전 .8 이상이지만 새 빌드는 저장소 후보 .9 이상 요구 | 0.9.6-2ubuntu0.22.04.8 → 0.9.6-2ubuntu0.22.04.9 |
| nghttp2 | curl 의존성. nghttpx 서버를 실행하지 않으며 healthcheck는 HTTP/1.1. 수정 후 연결 정체 회귀를 고친 공지도 적용 | 1.43.0-1ubuntu0.4 → 1.43.0-1ubuntu0.5 |

`src`와 `scripts/validate-ec2-config.py`에서 Kerberos/GSS/SASL/LDAP/ProcessBuilder/
DocumentBuilder/SAXParser를 검색했고 직접 경로가 확인되지 않았다. 이는 동적 의존성 전체의
도달 불가능성을 증명하는 분석이 아니며, 패치를 대신하지 않는다.

## 공급자 공지 대조

각 링크는 Ubuntu의 Jammy 상태다. SASL CVE 페이지는 `Vulnerable`로 남아 있었으나
[2026-12-02 USN-9463-1](https://ubuntu.com/security/notices/USN-9463-1)은 `.4` 수정판을 명시하고
실제 APT 저장소에서도 `.4`를 확인했다. glibc CVE-2026-89092는 공급자가 Jammy를
`Not affected`로 분류한다. libssh의 ECR 판정도 공급자 .8 수정 상태와 다르다.
이 불일치는 기록만 남기고 자동 허용하지 않으며, 새 digest 재검사에서 잔존하면 다시 중단한다.

| 공지 | ECR 심각도 | 중복 finding 수 | Ubuntu Jammy 수정/상태 |
|---|---|---:|---|
| [CVE-2026-107161](https://ubuntu.com/security/CVE-2026-107161) | HIGH | 3 | Fixed in 2.1.27+dfsg2-3ubuntu1.3 |
| [CVE-2026-107778](https://ubuntu.com/security/CVE-2026-107778) | MEDIUM | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-112314](https://ubuntu.com/security/CVE-2026-112314) | HIGH | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-112315](https://ubuntu.com/security/CVE-2026-112315) | MEDIUM | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-112316](https://ubuntu.com/security/CVE-2026-112316) | MEDIUM | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-112317](https://ubuntu.com/security/CVE-2026-112317) | MEDIUM | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-112318](https://ubuntu.com/security/CVE-2026-112318) | MEDIUM | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-112319](https://ubuntu.com/security/CVE-2026-112319) | MEDIUM | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-112320](https://ubuntu.com/security/CVE-2026-112320) | HIGH | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-112321](https://ubuntu.com/security/CVE-2026-112321) | HIGH | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-112322](https://ubuntu.com/security/CVE-2026-112322) | HIGH | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-112323](https://ubuntu.com/security/CVE-2026-112323) | HIGH | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-115506](https://ubuntu.com/security/CVE-2026-115506) | HIGH | 2 | Fixed in 2.4.7-1ubuntu0.10 |
| [CVE-2026-117610](https://ubuntu.com/security/CVE-2026-117610) | MEDIUM | 2 | Fixed in 2.4.7-1ubuntu0.10 |
| [CVE-2026-118370](https://ubuntu.com/security/CVE-2026-118370) | MEDIUM | 2 | Fixed in 2.4.7-1ubuntu0.10 |
| [CVE-2026-119079](https://ubuntu.com/security/CVE-2026-119079) | HIGH | 5 | Fixed in 1.19.2-2ubuntu0.12 |
| [CVE-2026-124317](https://ubuntu.com/security/CVE-2026-124317) | MEDIUM | 2 | Fixed in 2.4.7-1ubuntu0.10 |
| [CVE-2026-128241](https://ubuntu.com/security/CVE-2026-128241) | MEDIUM | 2 | Fixed in 2.4.7-1ubuntu0.10 |
| [CVE-2026-132138](https://ubuntu.com/security/CVE-2026-132138) | MEDIUM | 3 | USN-9463-1: 2.1.27+dfsg2-3ubuntu1.4 (CVE 페이지 지연) |
| [CVE-2026-134703](https://ubuntu.com/security/CVE-2026-134703) | MEDIUM | 2 | Fixed in 2.4.7-1ubuntu0.10 |
| [CVE-2026-137992](https://ubuntu.com/security/CVE-2026-137992) | HIGH | 2 | Fixed in 2.4.7-1ubuntu0.11 |
| [CVE-2026-18374](https://ubuntu.com/security/CVE-2026-18374) | MEDIUM | 3 | Fixed in 2.35-0ubuntu3.18 |
| [CVE-2026-59846](https://ubuntu.com/security/CVE-2026-59846) | LOW | 2 | Fixed in 0.9.6-2ubuntu0.22.04.8 |
| [CVE-2026-59848](https://ubuntu.com/security/CVE-2026-59848) | MEDIUM | 2 | Fixed in 0.9.6-2ubuntu0.22.04.8 |
| [CVE-2026-77214](https://ubuntu.com/security/CVE-2026-77214) | HIGH | 2 | Fixed in 2.4.7-1ubuntu0.10 |
| [CVE-2026-84243](https://ubuntu.com/security/CVE-2026-84243) | HIGH | 3 | Fixed in 2.35-0ubuntu3.18 |
| [CVE-2026-8674](https://ubuntu.com/security/CVE-2026-8674) | MEDIUM | 3 | Fixed in 2.35-0ubuntu3.18 |
| [CVE-2026-86805](https://ubuntu.com/security/CVE-2026-86805) | MEDIUM | 3 | Fixed in 2.35-0ubuntu3.18 |
| [CVE-2026-89092](https://ubuntu.com/security/CVE-2026-89092) | MEDIUM | 3 | Not affected |
| [CVE-2026-93990](https://ubuntu.com/security/CVE-2026-93990) | HIGH | 2 | Fixed in 2.4.7-1ubuntu0.10 |
| [CVE-2026-95818](https://ubuntu.com/security/CVE-2026-95818) | LOW | 3 | Fixed in 2.35-0ubuntu3.18 |
| [CVE-2026-97399](https://ubuntu.com/security/CVE-2026-97399) | LOW | 3 | Fixed in 2.35-0ubuntu3.18 |
| [USN-8495-2](https://ubuntu.com/security/notices/USN-8495-2) | UNDEFINED | 1 | nghttp2 – 1.43.0-1ubuntu0.5 |

## 검증 및 재개 조건

- `check-runtime-packages.sh`는 설치 상태와 Debian 버전 비교로 기존 APT/PCRE2/Perl 및 신규 11개 패키지의 최소 버전을 강제한다. 누락·미구성·하위 버전이면 빌드 실패다.
- Linux 격리 테스트는 15개 패키지 각각 하위 버전·누락·config-files 상태를 거절하고 정확한 최소 버전·후속 보안 리비전을 허용하는지 확인한다.
- 실제 linux/amd64 이미지 빌드에서 모든 최소 버전을 검증한다. 비루트 실행, Java/Python/curl 동작, PostgreSQL TLS·Redis·Spring 기동과 인증 경계는 기존 Docker CI로 검증한다.
- 기존 ECR gate의 미검토 finding/실패 차단 테스트를 유지한다. 예외 추가·검사 우회·자동 게시 트리거 변경은 없다.
- 머지 후 최종 SHA에서 검증한 동일 artifact를 별도 승인으로 게시하고 Basic scan 통과 후에만 배포 가능하다. 이 문서만으로 ECR 해소 또는 운영 적용을 주장하지 않는다.
