# Backend 잔여 보안 항목 검토 — Issue #412

## 대상과 원인

[실패 실행 47092633446](https://github.com/Kau-BugFree/hobby-tree-Backend/actions/runs/47092633446)은
main `b4bdfd5991a6a6fec2c5086242d0c6ea5b194c9b`의 검증 artifact `15712582120`을 게시한 뒤
2026-12-03 20:43:23 KST Basic scan에서 차단됐다. 대상 digest는
`sha256:9c86766b8ba226f38e48d645941b3fedf5127a226b3bd4b1d3e6c9aad3c3f601`이다.
HIGH 9 / MEDIUM 4 / LOW 2 = 15개 finding, **11개 고유 CVE**다.
SSM 배포·스냅샷·V34~V36은 실행되지 않았고 기존 V33 서버가 유지됐다.

동일 artifact의 최종 파일시스템과 `dpkg-query`를 대조했다.

| 바이너리 패키지 | 소스 패키지 | 실패 이미지 설치 버전 | 보완 최소 버전 |
|---|---|---|---|
| libc6, libc-bin | glibc | 2.35-0ubuntu3.18 | 2.35-0ubuntu3.18 유지 |
| locales | glibc | **2.35-0ubuntu3.15** | **2.35-0ubuntu3.18** |
| libssl3, openssl | openssl | **3.0.2-0ubuntu1.30** | **3.0.2-0ubuntu1.31** |

이전 #409는 libc6/libc-bin만 갱신·검증해서 `locales`를 누락했다.
ECR의 glibc `.15`는 실제 남아 있는 locales의 소스 버전과 일치한다.
따라서 전체 이미지가 `.18`이라는 해석은 잘못이었다. ECR Basic 결과는 바이너리 파일
경로나 탐지 알고리즘을 제공하지 않으므로 locales만이 탐지 근거였다고 단정하지는 않는다.
최소 버전 가드는 기존 15개에서 **18개**로 확장한다. 스캐너 예외는 추가하지 않는다.

## 수정 버전과 호출 경로

OpenSSL 개별 CVE 페이지는 Jammy를 Vulnerable/Needs evaluation로 표시하지만,
더 최신인 [USN-9466-1](https://ubuntu.com/security/notices/USN-9466-1)(2026-12-03)은
아래 4건의 Jammy 수정판을 `3.0.2-0ubuntu1.31`로 명시한다. 실제 빌드의 서명 검증된 APT
저장소에서도 이 버전을 설치했다. 버전 문자열 `OpenSSL 3.0.2`만으로 Ubuntu 백포트 여부를
판단하지 않고 dpkg의 전체 패키지 버전을 검증한다.

| CVE | finding 수 / ECR | 조건 및 현재 경로 판단 |
|---|---|---|
| [CVE-2026-107496](https://ubuntu.com/security/CVE-2026-107496) | 2 / HIGH | 공격자 EC 인증서를 사용하는 CMS 암호화의 무한 반복. 코드에서 CMS 암호화 호출 없음. 공급자는 일반 TLS 경로와 구분한다. |
| [CVE-2026-107493](https://ubuntu.com/security/CVE-2026-107493) | 2 / HIGH | 기존 스택을 전달한 PEM 읽기 실패 후 메모리 재사용. 구성 검증기는 Python SSLContext로 로컬 CA를 읽지만 기존 X509_INFO 스택을 전달하는 직접 호출은 확인되지 않음. |
| [CVE-2026-121482](https://ubuntu.com/security/CVE-2026-121482) | 2 / HIGH | CRL 검사를 켠 CMS/PKCS#7 검증의 CPU 고갈. 코드에서 CMS/PKCS#7 검증 및 해당 CRL 플래그 사용 없음. |
| [CVE-2026-84786](https://ubuntu.com/security/CVE-2026-84786) | 2 / HIGH | DANE/TLSA와 PKIX를 함께 사용하는 TLS 클라이언트 충돌. 코드에서 DANE API/옵션 사용 없음. |

실제 이미지의 `ldd`에서 curl은 libssl3/libcrypto3를 로드하고, Python `ssl`도 OpenSSL을
사용한다. Docker healthcheck는 loopback HTTP이며 구성 검증기는 로컬 CA 유효성을 검사한다.
직접 취약 호출이 검색되지 않는다는 이유로 무영향 또는 안전한 예외로 판정하지 않고
libssl3와 openssl 모두 갱신한다. Java launcher의 ldd에서는 libc가 확인되며 OpenSSL은
직접 나타나지 않는다. 이것만으로 모든 Java 동적 경로의 부재를 증명하지는 않는다.

glibc 수정 계열은 [USN-9065-1](https://ubuntu.com/security/notices/USN-9065-1)의
Jammy `2.35-0ubuntu3.18`이다. locales도 같은 소스 버전으로 정합화한다.

| CVE | ECR | 조건 및 현재 경로 판단 |
|---|---|---|
| CVE-2026-84243 | HIGH | gettext의 LANGUAGE 경로 처리. API 입력을 프로세스 LANGUAGE로 전달하는 경로는 확인되지 않았으나 locale 데이터와 기본 런타임이 존재하므로 갱신. |
| CVE-2026-86805 | MEDIUM | setuid/setgid 로더의 ORIGIN 경로 경쟁. 앱은 UID 10001로 실행. 전체 악용 조건 부재를 단정하지 않으며 패치 유지. |
| CVE-2026-18374 | MEDIUM | fopen의 ccs 옵션 처리. 직접 옵션 호출은 미확인, libc는 JVM/Python/curl 공통 의존성이므로 패치 유지. |
| CVE-2026-8674 | MEDIUM | DNS 검색 도메인 처리. 서버의 DB·외부 연동 DNS 경로가 있으므로 무영향으로 제외하지 않음. |
| CVE-2026-89092 | MEDIUM | nscd DNS 응답 처리. 이미지에 nscd 설치·실행 경로가 확인되지 않음. 이전 문서의 Jammy Not affected 기록과 별개로 이번 USN의 수정 계열을 적용하며 예외 없음. |
| CVE-2026-95818 | LOW | setuid/setgid ORIGIN 로더 처리. 위 로더 경로와 동일한 제한으로 평가. |
| CVE-2026-97399 | LOW | Power8 strncasecmp 최적화 경로. 후보는 linux/amd64이므로 해당 아키텍처 경로와 다름. glibc 전체는 수정 계열 유지. |

이는 소스 검색·동적 라이브러리 의존성·패키지 조사 결과이며, 익스플로잇 실행이나
운영 입력 전체에 대한 도달 불가능성 증명은 아니다.

## 변경·검증·재개 조건

- Dockerfile에서 `locales libssl3 openssl`을 명시적으로 갱신한다. 기존 JRE/base digest 유지.
- 가드는 세 패키지 각각의 설치 상태와 전체 Debian 버전을 확인한다.
- 격리 테스트는 정확한 최소 버전·후속 리비전 허용, 각 패키지 누락·미구성·하위 버전 거절,
  libc만 최신이고 locales/OpenSSL이 남은 실패 이미지 상태의 거절을 확인한다.
- linux/amd64 실제 빌드 후 18개 버전 가드, 비루트 실행 및 Python/curl/Java를 확인한다.
  기존 Docker CI에서 PostgreSQL TLS·JPA·인증·Redis 복구를 검증한다.
- 운영 설정·SQL·API·배포 workflow·ECR 예외는 변경하지 않는다.
- PR CI·리뷰와 사용자 병합 후 최종 main artifact를 검증한다. 별도 승인된 ECR 게시·Basic scan이
  통과해야 스냅샷·V34~V36·백엔드 교체로 진행할 수 있다. 이번 로컬 검증만으로 ECR 통과를
  주장하지 않는다. GPU 변경·유료 호출은 포함하지 않는다.
