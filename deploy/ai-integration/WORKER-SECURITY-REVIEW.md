# 활성 수집 worker 잔여 취약점 검토 — Issue #415

2026-12-03 KST. API와 수집 worker가 공유하는 AI `cb21fa89d8d325cfb5176a8e142fda5d6b34eb87`의
고정 이미지에 한정한다. 이전 문서의 `worker off` 가정을 이 문서의 활성 경로 분석으로 보완한다.
AI 저장소와 운영 설정은 변경하지 않았다. 잔여 취약점의 수정 완료나 운영 설치 승인이 아니다.

## 고정 입력과 수정 버전

- 로컬 API/worker 이미지 ID: `sha256:2fd37f8ff7914c0ae81b0bf594673b637020c8a91365dde977ebe0ddf5376cf4`.
- source-lock의 파일 56개 중 batch.py, cli.py, config.py, tests/test_batch.py만 이전 revision과 다르다.
  provider.py, provider_state.py, SQL, 의존성은 동일하다.
- 로컬 Trivy 잔여 High 53 / Critical 0. 패키지별 중복을 포함한 수치이며 ECR의 전체 심각도 목록과 다르다.
  기존 ECR API 16개 항목은 과거 결과다. 이번 이미지의 ECR 검사는 아직 실행하지 않았다.
- 임시 로컬 컨테이너에서 서명 검증을 유지한 APT 갱신을 성공시킨 후 설치/후보 버전을 대조했다.
  OpenSSL `3.5.9-1~deb13u1`, SQLite `3.46.1-7+deb13u2`, SASL `2.1.28+dfsg1-9`가 각각 동일했다.
  정식 upstream 수정과 현재 Debian trixie 설치 가능 버전을 구분한다. 배포판을 혼합하지 않는다.

| 항목 | 확인한 수정 버전 | 활성 worker의 실제 경로와 제한 |
|---|---|---|
| OpenSSL 14건 | **3.5.10 정식 출시(12/1)**. 현재 trixie 후보는 3.5.9 | HTTPX의 일반 TLS 인증에 사용된다. HTTP/1.1 TCP이며 QUIC·DTLS·DANE·CMS·직접 AES-GCM-SIV·대용량 EVP_EncodeBlock·Suite B 설정은 없다. CRL flag는 꺼짐, CA/호스트 검증은 켜짐. 공식 PEM 공지의 non-NULL stack 조건과 내부 CA loader의 NULL 사용을 구분했다. |
| SQLite CVE-2026-119373·119374·119379 | upstream 3.54.0; Debian sid 최초 3.54.1-1. trixie 미수정 | **provider-state에서 실제 사용**한다. 고정 ordinary table/index와 바인딩 SQL만 사용하며 FTS5·changeset 적용·외부 DB 업로드가 없다. 로컬 상태 파일 변조나 임의 SQL 기능 추가 시 재검토한다. |
| SASL CVE-2026-107161 | sid 2.1.28+dfsg1-12; bookworm 별도 수정. trixie 미수정 | DIGEST-MD5 challenge 처리 문제. 이미지에 해당 plugin이 없고 기존 runtime 검사로 libpq의 해당 메커니즘 거절을 확인한다. worker 공급자 연결은 HTTPX TLS다. |
| ncurses CVE-2025-69720 | 6.5-20251213; sid 6.6+20251231-1 | infocmp 제거를 기존 runtime 검사로 강제한다. |
| systemd CVE-2026-16742 | 258.10 / 261.2; sid 261.2-1 | systemd-homed가 이미지에 없다. |
| ACL CVE-2026-54369 | 2.4.0 | worker에 ACL 관리 경로가 없다. UID10001, capabilities 없음, no-new-privileges 유지. |
| util-linux CVE-2026-76642·78409·78410 | sid 2.42.3-1 | mount hook·subdir·bind mount의 권한/경로 조건. SUID/SGID 제거, host namespace 미공유, capabilities 제거. |
| util-linux CVE-2026-78408 | sid 2.42.4-1 | nsenter cgroup 합류 경로. 위 격리 조건을 유지한다. |
| Perl CVE-2026-9538 | Archive::Tar 3.10; sid perl 5.42.3-1 | 공급자 응답은 크기 제한 JSON이며 Perl archive 해제 호출이 없다. |
| dpkg CVE-2026-91094 | sid 1.23.12 | dpkg-source가 없고 외부 source package를 처리하지 않는다. |

OpenSSL 14개 ID: 88823, 121482, 107493, 84786, 107496, 95692, 95691, 107494,
124709, 121481, 88822, 95690, 35190, 84785 (모두 CVE-2026- 접두어).
심각도를 낮추거나 검출 항목을 삭제하지 않았다. 실제 exploit 재현이나 외부 TLS 연결 시험은 수행하지 않았다.

## 새 격리 검증

`check_containers.py`가 실제 production 이미지에서 `check_worker_runtime.py`를 반드시 실행한다.
네트워크 none·읽기 전용 root·cap-drop ALL·no-new-privileges와 임시 합성 SQLite만 사용한다.
source-lock hash, UID10001, CapEff=0을 먼저 확인한다.

- 실제 고정 HTTPX transport의 CA/호스트 검증, CRL 미설정, HTTP/1.1, trust_env=false, retries=0 확인.
  I/O만 mock으로 바꾸고 DNS/socket 연결도 차단하여 실제 공급자 요청이 발생하지 않는다.
- HTTPS 고정 origin, 10초 timeout, Accept-Encoding identity, redirect 거절, gzip 거절,
  256KiB 초과 응답 거절을 확인한다.
  검사 실패를 provider의 예외 변환과 별도로 기록하며, redirect를 따르도록 변이시킨
  transport에서도 검증이 실패하는 회귀 테스트를 포함한다.
- provider-state는 일반 quota/circuit table만 만들고 query·key 원문을 저장하지 않는다.
  integrity_check와 분당 6회 예약 후 7번째 요청이 transport 도달 전에 거절되는지 확인한다.
- 기존 Postgres·SASL·runtime·API 인증 및 upstream worker 회귀 검증도 유지한다.

검증은 합성 환경의 호출 경계 증거다. 운영 mount/네트워크/실제 설정의 동일성을 대신하지 않는다.
설치 전에는 현재 worker의 provider-state 경로·권한·네트워크·분당 6회 계약을 별도 대조해야 한다.

## 검사 유효기간과 재개 조건

API/worker 전용 검토 구간만 갱신한다. Trivy는 UTC 12/3~12/4, ECR은
`2026-12-03T13:44:24Z` 이상 `2026-12-04T15:00:00Z` 미만(12/5 00:00 KST 전)이다.
DB의 기존 검토 구간과 exact finding 목록은 변경하지 않는다. DB 검토를 갱신한 것으로 취급하지 않는다.
ECR 검사와 feed는 기존대로 24시간 이내여야 하며, 새 검출·버전·심각도·수정 메타데이터는 중단한다.

사용자 병합 후 동일 API/worker 이미지 **1개** 게시·독립 Basic scan만 별도 승인받는다.
검사 통과 후에도 운영 API/worker 교체는 별도 승인이다. DB 이미지·코치·STT·추천기는 교체하지 않는다.
새 패키지 수정 후보가 나오거나 source/transport/SQLite 사용 범위가 바뀌면 이 검토를 재사용하지 않는다.
공급자 수집·저장 허용 여부는 보안 검토로 대신 확정하지 않는다.

## 공식 근거

- OpenSSL [정식 릴리스](https://openssl-library.org/source/), [11/10](https://openssl-library.org/news/secadv/20261110.txt),
  [11/17](https://openssl-library.org/news/secadv/20261117.txt), [11/24](https://openssl-library.org/news/secadv/20261124.txt)
- Debian [OpenSSL](https://security-tracker.debian.org/tracker/CVE-2026-107494),
  [SQLite 119373](https://security-tracker.debian.org/tracker/CVE-2026-119373),
  [119374](https://security-tracker.debian.org/tracker/CVE-2026-119374),
  [119379](https://security-tracker.debian.org/tracker/CVE-2026-119379),
  [SASL](https://security-tracker.debian.org/tracker/CVE-2026-107161)
- Debian [ncurses](https://security-tracker.debian.org/tracker/CVE-2025-69720),
  [systemd](https://security-tracker.debian.org/tracker/CVE-2026-16742),
  [ACL](https://security-tracker.debian.org/tracker/CVE-2026-54369),
  [util-linux 76642](https://security-tracker.debian.org/tracker/CVE-2026-76642),
  [78408](https://security-tracker.debian.org/tracker/CVE-2026-78408),
  [78409](https://security-tracker.debian.org/tracker/CVE-2026-78409),
  [78410](https://security-tracker.debian.org/tracker/CVE-2026-78410),
  [Perl](https://security-tracker.debian.org/tracker/CVE-2026-9538),
  [dpkg](https://security-tracker.debian.org/tracker/CVE-2026-91094)
