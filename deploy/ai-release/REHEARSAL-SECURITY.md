# 합성 시험 이미지 취약점 검토 (2026-11-29, Issue #335)

대상은 PR #334의 old/new/bad 합성 이미지다. 운영 코치 이미지에 대한 안전성 판정이 아니다.
기존 old Basic scan: HIGH 3, MEDIUM 11, LOW 3, UNDEFINED 1. 기존 게시·실패·원본 아카이브는 보존한다.
이번 변경은 로컬 이미지 준비와 읽기 전용 조회이며 추가 게시·GPU·운영 변경·유료 호출은 제외한다.

## 수정 및 검증 기준

- 기반 이미지: 공식 `python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016`.
  linux/amd64 manifest `sha256:4a68d3169325c47e1bafbb86425220f03fbdff6f079a419e8d39407183288217`.
- glibc `2.41-12+deb13u4` → `2.41-12+deb13u5` (libc6, libc-bin).
- zlib `1:1.3.dfsg+really1.3.1-1` → `1:1.3.dfsg+really1.3.1-1+deb13u1`.
- libzstd `1.5.7+dfsg-1` → `1.5.7+dfsg-1+deb13u1`, Debian 서명 검증 APT·정확한 버전 설치.
- dpkg `1.22.22` 유지. 수정은 unstable `1.23.12`, trixie 수정본 없음. 다른 배포판 혼합은 하지 않는다.
- `check_packages.py`가 정확한 설치 버전·amd64·dpkg-source/Dpkg::Source/nscd 부재를 빌드와
  network-none 컨테이너에서 검증한다. 버전이 바뀌어도 무조건 통과하지 않는다.
- 위 17건은 패키지 수정 버전으로 해소 예정이며 **ECR 재검사 해소 수치는 아직 확인 전**이다.
  새로운 digest마다 24시간 이내 독립 Basic scan, 모든 심각도·패키지·버전별 검토가 필요하다.
  이 문서는 whitelist 또는 배포 승인 manifest가 아니다. 새 항목은 자동 허용하지 않는다.

## 18건별 근거와 호출 경로

각 CVE 링크는 Debian Security Tracker의 trixie 수정 버전/영향 근거다. 경로 평가는 이 저장소의
`rehearsal-image/app.py`, Dockerfile, rehearsal_scope의 강제 격리 설정에 한정한 코드 분석이다.
프로세스는 Python HTTPServer의 loopback `/health`와 고정 `/variant` 읽기만 수행한다.
healthcheck urllib는 loopback 주소만 요청한다. 외부 포트·provider·실제 대화·키는 없다.
glibc 자체는 Python에서 사용하므로 패키지 전체가 미사용이라고 주장하지 않는다.

| CVE | 심각도 | 취약 경로 및 합성 시험의 영향 | trixie 수정 버전 |
|---|---|---|---|
| [2026-19499](https://security-tracker.debian.org/tracker/CVE-2026-19499) | HIGH | strfmon 우측 정렬; 화폐 서식 함수 호출 없음 | glibc 2.41-12+deb13u5 |
| [2026-5435](https://security-tracker.debian.org/tracker/CVE-2026-5435) | HIGH | DNS 디버그 TSIG 출력; ns_printrr 계열 사용 없음 | glibc 2.41-12+deb13u5 |
| [2026-85091](https://security-tracker.debian.org/tracker/CVE-2026-85091) | HIGH | 실패한 gz 쓰기 후 버퍼 처리; gz 파일 쓰기 없음 | zlib 1:1.3.dfsg+really1.3.1-1+deb13u1 |
| [2026-6791](https://security-tracker.debian.org/tracker/CVE-2026-6791) | MEDIUM | wordexp 사용자명 확장; 셸 확장 호출 없음 | glibc 2.41-12+deb13u5 |
| [2026-19542](https://security-tracker.debian.org/tracker/CVE-2026-19542) | MEDIUM | 깊은 tdelete 트리; 해당 자료구조/호출 없음 | glibc 2.41-12+deb13u5 |
| [2026-8674](https://security-tracker.debian.org/tracker/CVE-2026-8674) | MEDIUM | DNS search 목록 초기화; HTTPServer 초기화가 호스트명 조회를 사용할 수 있어 미도달 단정 금지. network none·고정 환경으로 제한하고 패치 | glibc 2.41-12+deb13u5 |
| [2026-18374](https://security-tracker.debian.org/tracker/CVE-2026-18374) | MEDIUM | fopen ccs 모드 입력; 고정 Path 읽기에 해당 모드 없음 | glibc 2.41-12+deb13u5 |
| [2026-27171](https://security-tracker.debian.org/tracker/CVE-2026-27171) | MEDIUM | crc32_combine 계열; 요청 압축·CRC 결합 없음 | zlib 1:1.3.dfsg+really1.3.1-1+deb13u1 |
| [2026-86805](https://security-tracker.debian.org/tracker/CVE-2026-86805) | MEDIUM | setuid 로더 경로 경쟁; rootfs RO·no-new-privileges·고정 Python 실행, 패치 병행 | glibc 2.41-12+deb13u5 |
| [2026-77117](https://security-tracker.debian.org/tracker/CVE-2026-77117) | MEDIUM | SHIFT_JISX0213 iconv; 해당 인코딩 변환 없음 | glibc 2.41-12+deb13u5 |
| [2026-91094](https://security-tracker.debian.org/tracker/CVE-2026-91094) | MEDIUM | dpkg-source quilt 소스 압축 해제; dpkg-dev/소스 해제 모듈 부재, 런타임 패키지 설치·소스 해제 없음. binary dpkg 존재만으로 호출 가능 판정하지 않음 | 없음; unstable 1.23.12 |
| [2026-89092](https://security-tracker.debian.org/tracker/CVE-2026-89092) | MEDIUM | nscd의 거대 DNS 응답; nscd 미설치·서비스 없음 | glibc 2.41-12+deb13u5 |
| [2026-80489](https://security-tracker.debian.org/tracker/CVE-2026-80489) | MEDIUM | EUC_JISX0213 iconv; 해당 인코딩 변환 없음 | glibc 2.41-12+deb13u5 |
| [2026-6238](https://security-tracker.debian.org/tracker/CVE-2026-6238) | MEDIUM | DNS 디버그 RDATA 출력; 디버그 출력 함수 없음 | glibc 2.41-12+deb13u5 |
| [2026-95818](https://security-tracker.debian.org/tracker/CVE-2026-95818) | LOW | setuid 로더 ORIGIN; 위 로더 제약 및 패치 | glibc 2.41-12+deb13u5 |
| [2026-97399](https://security-tracker.debian.org/tracker/CVE-2026-97399) | LOW | Power8 strncasecmp; 대상은 linux/amd64 | glibc 2.41-12+deb13u5 |
| [2026-6368](https://security-tracker.debian.org/tracker/CVE-2026-6368) | LOW | wordexp APPEND; 셸 확장 호출 없음 | glibc 2.41-12+deb13u5 |
| [2026-124851](https://security-tracker.debian.org/tracker/CVE-2026-124851) | UNDEFINED | zstd 악성 압축 입력; 압축 요청 처리 없음. APT와 공유 라이브러리 포함을 고려해 패치 | libzstd 1.5.7+dfsg-1+deb13u1 |

## UTF-8 조회 회귀

Windows AWS CLI가 설명의 NBSP(U+00A0)를 CP949로 출력하다 실패했다. 자식 환경에만
PYTHONIOENCODING=utf-8/PYTHONUTF8=1을 적용하고 stdout bytes를 엄격한 UTF-8로 읽는다.
문자를 삭제하거나 description을 제외하지 않는다. 부모 환경·AWS 설정·Docker 자격증명은 변경하지 않는다.
원본 bytes를 먼저 보존하며 비정상 종료·손상 JSON/UTF-8·게이트 실패는 passed=false다.
성공 표시는 기존 scan_gate 통과 후에만 생성하고 만료는 검사·취약점 데이터·리뷰의 최솟값이다.

## 재개 조건

병합본과 검토 소스 일치 확인 후 **새 세 이미지**를 기존 coach ECR의 새 시험 태그에
old → new → bad 순으로 게시하고 각각 검사한다. 이전 old 태그·실패 증거는 보존한다.
이전 이미지/새 이미지 혼용, 과거 승인/검사 재사용, 검사 결과를 상정한 자동 허용은 금지한다.
GPU 설치·재시작·운영 전환·유료 호출은 별도 승인이다.
