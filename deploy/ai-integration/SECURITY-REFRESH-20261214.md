# 준비물 API·DB·매칭 이미지 보안 재검토 (#478)

검토일 2026-12-14 UTC, 범위는 백엔드 PR #479의 로컬/CI 이미지다. 운영 변경·ECR 게시·실제 수집·Secret 조회 없음.
기존 검토의 날짜만 바꾸지 않았다. 실패 원문, 최신 스캔, 실제 바이너리 존재, 제거 후 회귀를 구분했다.

## 실패 원인과 새 검사

[이전 실패 실행](https://github.com/Kau-BugFree/hobby-tree-Backend/actions/runs/49295658284)의 API 원문은 HIGH 47건,
수정 버전 제공 0건이었다. 실패는 `roleReviews.api.expiresOn=2026-12-05`에 따른
`REVIEW_EXPIRED_OR_FUTURE`이며 DB도 2026-12-06에 만료된 상태였다. 이전 ZIP·JSON·로그는 보존했다.

공식 최신 [Trivy 0.77.0](https://github.com/aquasecurity/trivy/releases/tag/v0.77.0)의 고정 digest를 사용했다.
취약점 DB UpdatedAt은 2026-12-14 13:06:27 UTC, DownloadedAt은 같은 날 13:56:48 UTC다.
API·DB·매칭 이미지를 고정 base에서 `--no-cache --pull`과 서명된 APT 최신 인덱스로 다시 빌드했다.
전체 OS·언어 패키지를 검사하고 ignorefile은 `/dev/null`이다. `--ignore-unfixed`나 VEX suppression은 사용하지 않았다.

| 역할 | 최신 HIGH / CRITICAL | 수정 버전 제공 | 기존 검토 튜플과 비교 |
|---|---:|---:|---|
| API, upstream 9906ade | 47 / 0 | 0 | 53개 중 47개, 신규 조합 0 |
| DB, PostgreSQL16 | 65 / 1 | 0 | 73개 중 66개, 신규 조합 0 |
| 매칭 보정, upstream 7efac75 + backend478 | 47 / 0 | 0 | API와 패키지 튜플 동일, 별도 이미지로 검사 |

정확한 패키지×CVE×설치 버전×심각도는 `security-review.json`, 검사 image ID·report SHA256·시각·DB metadata와
출처 URL은 `security-refresh-20261214.json`에 기록했다. 원문 전체 JSON은 로컬과 CI artifact에 보존한다.
로컬 image ID와 CI image ID는 별개이며 각각 실제 스캔 입력과 대조한다.

## 실제 수정과 확인

1. API·DB 이미지에 `mount`, `umount`, `nsenter`, `unshare`가 실제 남아 있음을 확인하고 production에서 제거했다.
   이 도구는 컨테이너 밖에서 Docker가 수행하는 mount에 필요하지 않다. 공식 DB entrypoint는 gosu·chown·find를 사용하며 이 도구에 의존하지 않는다.
2. DB의 `/usr/share/perl/5.40/Archive/Tar.pm`이 실제 존재함을 확인하고 제거했다. API에는 해당 모듈이 원래 없었다.
   제거 후 두 이미지에서 `perl -MArchive::Tar` 실패와 모듈 부재를 검사한다. Perl 전체나 PostgreSQL 필수 라이브러리를 무리하게 삭제하지 않는다.
3. `check_security_surface.py`는 실제 production 이미지의 위 도구, infocmp, homed, tpm2daemon, SUID/SGID 부재를 검사한다.
   별도 network=none·read-only·비루트·cap_drop ALL·no-new-privileges probe의 조건도 확인한다.
   이 probe의 강제 실행 옵션을 DB 운영 Compose의 현재 모든 옵션과 같다고 주장하지 않는다.
4. `check_scan_freshness.py`를 추가해 0.77.0 외 스캐너, 24시간 초과/미래 scan·DB 다운로드,
   48시간 초과 DB 및 NextUpdate가 지난 DB를 거부한다. CI는 보고서뿐 아니라 해당 실행의 DB metadata도 보존한다.
5. 기존 새 CVE·패키지/버전/심각도 변경·수정 버전 제공·검토 만료·OS/언어 scan 누락·image ID 불일치 차단을 유지한다.
   매칭 production도 독립 role로 같은 최신 스캔·하드닝 게이트를 통과해야 한다.

제거 후 패키지 metadata를 조작하거나 감추지 않았다. source-package 단위 검출 수는 유지되며
CLI/모듈 실행 경로 제거를 라이브러리의 패치 완료라고 표시하지 않는다.

## 잔여 위험 재평가

2026-12-14 Debian tracker의 각 CVE를 대조했다. trixie 수정 패키지가 제공되지 않은 항목만 현재 목록에 있다.
sid/forky의 수정 버전은 알려져 있으나 배포판 라이브러리·ABI를 혼합 설치하거나 package metadata를 위조하지 않는다.
아래 내용은 제한된 입력·격리 조건의 평가이며 취약점 0건·운영 위험 수용을 뜻하지 않는다.

| CVE 그룹 | 실제 영향과 현재 조건 |
|---|---|
| util-linux 76642/78408/78409/78410 | mount helper·nsenter의 특권 namespace/경로 조건. 이번에 관련 CLI를 제거했다. source-package의 여러 라이브러리·도구 metadata 검출은 남는다. 라이브러리 자체를 패치했다고 주장하지 않는다. |
| ncurses 2025-69720 | infocmp 처리 경로이며 기존 제거 상태를 다시 검사했다. 터미널 라이브러리/데이터는 유지한다. |
| Perl 9538 | 공격자 tar를 Archive::Tar로 읽는 경로. DB Tar.pm을 실제 제거했고 API는 원래 모듈이 없었다. DB import는 JSON이며 사용자 tar 처리 경로를 추가하면 재검토한다. |
| systemd 16742 / GnuPG 24882 | homed 사용자 관리와 TPM daemon 경로. 바이너리 부재·TPM 미주입을 확인한다. 관련 라이브러리 source-package 검출은 유지한다. |
| ACL 54369 | 특권 pathname ACL 작업의 symlink 조건. 요청자가 호스트 경로나 root ACL 작업을 지정하는 API는 없다. 신뢰되지 않은 공유 디렉터리를 DB bootstrap에 사용하면 이 판단은 유효하지 않다. |
| SQLite 119373/119374/119379 | 각각 FTS5 병합·secure-delete·changeset 처리. PostgreSQL catalog 강제, worker의 로컬 provider-state는 고정 SQL/신뢰된 전용 경로이며 FTS5/changeset/외부 SQLite 업로드를 제공하지 않는다. 라이브러리는 실제 취약 버전으로 남아 있다. state 파일/임의 SQL 입력 경로가 추가되면 차단·재검토한다. |
| libxml2 74860 | Python SAX binding 경로. DB 이미지의 Python libxml2 binding을 사용하지 않으며 API/worker는 JSON 계약이다. |
| libxml2 86138/86140/86142/86143/86144 | XML dictionary/validation/XPointer/output/XInclude 경로. PostgreSQL은 `--with-libxml`이며 라이브러리를 실제 유지한다. API/importer는 고정 SQL과 바인딩 JSON 값만 처리하고 XML 함수·사용자 SQL을 노출하지 않는다. DB는 전용 internal 망·미공개 포트·제한된 app role 전제다. |
| libxml2 **6653(CRITICAL)** | XML 내부 subset 해제 후 사용 위험. PostgreSQL XML 기능이 존재하므로 **미수정 Critical 1건이 실제 남는다**. XML·임의 SQL·DB 자격증명 침해가 생기면 격리 전제는 충분하지 않다. CI의 제한된 잔여 위험 검토와 운영 위험 수용은 별개이며 운영 배포는 승인하지 않는다. |

일차 출처는 `security-refresh-20261214.json.primarySources`의 19개 Debian tracker URL이다.
대표: [libxml2 Critical](https://security-tracker.debian.org/tracker/CVE-2026-6653),
[SQLite FTS5](https://security-tracker.debian.org/tracker/CVE-2026-119373),
[nsenter](https://security-tracker.debian.org/tracker/CVE-2026-78408),
[Perl Archive::Tar](https://security-tracker.debian.org/tracker/CVE-2026-9538).

## 회귀·운영 경계

제거 후 실제 API 인증·JSON import preview/apply/replay·DB 재시작 보존·권한·XML/SQL 문자열의 literal 보존을 격리 검증했다.
TLS/libpq·gosu·SASL 거부·worker 공급자 경계도 API와 매칭 production에서 재확인했다.
스캔 최신성의 누락·과거·미래·naive 시각·스캐너 변경 거부와 기존 보안 gate 회귀를 실행한다.
검토 유효기간은 기존 단기 정책처럼 **2026-12-14~2026-12-15 UTC**로 제한한다.
이 기간에도 매 실행의 fresh DB/scan과 정확한 모든 튜플을 검사하므로 날짜만으로 통과하지 않는다.

DB 데이터·SQL·마이그레이션·provider-state·서비스 토큰·저장/필터링 플래그·분당10회 정책은 변경하지 않았다.
출력은 계속 `REVIEWED_RESIDUALS_ONLY`, `deploymentApproved:false`다.
운영 이미지 교체·DB 재기동·ECR 게시·실제 수집은 이 PR의 수행 결과에 포함되지 않는다.
