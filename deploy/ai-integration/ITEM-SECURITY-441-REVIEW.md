# 준비물 9906ade 이미지 보안 재검토 — Issue #441

2026-12-05 01:22 KST. #440 병합 후 ECR에 게시한 API·worker 공통 이미지에 한정한다.
기존 만료 실패와 원본 검토는 보존한다. 이 문서는 잔여 취약점의 수정 완료나 운영 설치 승인이 아니다.

## 고정 이미지와 검사

- AI main `9906ade78c5740f658d2333ef3d773c3d6d2675c`; source-lock 56파일과 OCI revision label 일치.
- ECR `hobbytree/ai-items:items-9906ade`: OCI index 및 로컬 이미지 ID
  `sha256:3701c88f01ef6613587c31a8206bf711f620a8ad746f472fe34270e965713ec3`.
  linux/amd64 실행 manifest `sha256:e3a30b936a2da950e2bc2b364f4c0f41aaccabf174bd04ba6413ab98602c4f3b`.
- 2026-12-05 01:16 KST ECR Basic scan COMPLETE, High 5·Medium 2. 7개 전부 기존 정확한
  CVE/패키지/설치버전/심각도 목록에 있다. 새 항목·수정 메타데이터·불완전 페이지 없음.
  전체 원본 영수증은 저장소 밖 `output/ai-main-438-ecr-scan.json`, SHA-256
  `73afb5cd8aa1b78fd6f5befe115c0bdc427b794f6b124432461fe14da11e082d`에 보존한다.
- 동일 로컬 이미지 Trivy OS·Python 결과: High 47·Critical 0, 전부 정확한 기존 목록에 있고
  `FixedVersion`이 비어 있다. 원본 SHA-256
  `b221cc609bd46b20c460a02588cee0f7d21429ef093a7d4a2e868f6748bac397`.
  Trivy 결과와 Debian 배포판의 신규 보안 후보는 별도로 대조한다.
- 새 이미지의 설치 OpenSSL 및 libssl3t64는 `3.5.10-1~deb13u1`이며 Debian trixie-security
  후보와 같다. 이전 `3.5.9-1~deb13u1`의 OpenSSL 항목을 새 이미지의 잔여 항목으로 세지 않는다.

## 잔여 항목과 실제 경계

| 그룹 | 이번 검사 | 현재 Debian trixie 및 실행 경로 |
| --- | --- | --- |
| Cyrus SASL DIGEST-MD5 | ECR High 1 | trixie `2.1.28+dfsg1-9` 취약, 수정은 forky/sid. 이미지에 해당 plugin 없음과 libpq 메커니즘 거절 검사를 유지한다. |
| util-linux mount/nsenter | ECR High 4, Trivy의 패키지별 36행 | trixie `2.41.5-0+deb13u1` 취약, 수정은 forky/sid. 비루트 UID 10001·capability 0·no-new-privileges·SUID 제거·host namespace 미공유를 강제한다. worker에 privileged mount/nsenter 호출이 없다. |
| util-linux login `-h` | ECR Medium 1 | trixie 취약. 앱 인증은 PAM login을 사용하지 않으며 SSH/telnet/rlogin daemon 부재를 검사한다. |
| dpkg-source quilt | ECR Medium 1 | trixie `1.22.22` 취약. runtime은 외부 source package를 풀지 않으며 `dpkg-source`를 실행하지 않는다. |
| SQLite FTS5/changeset | Trivy High 3 | trixie `3.46.1-7+deb13u2` 취약. provider-state는 고정된 ordinary table·바인딩 SQL만 사용하고 외부 DB·FTS5·changeset을 받지 않는다. 실제 SQLite 경로이므로 상태 파일 쓰기 경계가 바뀌면 재검토한다. |
| ncurses, systemd, ACL, Perl | Trivy 잔여 8행 | infocmp 제거, systemd-homed/ACL 관리/Perl archive 처리 경로 부재를 기존 고정 이미지 검사로 확인한다. |

OpenSSL 수정 후보는 [Debian 107494](https://security-tracker.debian.org/tracker/CVE-2026-107494),
잔여 항목은 [SASL](https://security-tracker.debian.org/tracker/CVE-2026-107161),
[util-linux 76642](https://security-tracker.debian.org/tracker/CVE-2026-76642),
[78408](https://security-tracker.debian.org/tracker/CVE-2026-78408),
[78409](https://security-tracker.debian.org/tracker/CVE-2026-78409),
[78410](https://security-tracker.debian.org/tracker/CVE-2026-78410),
[3184](https://security-tracker.debian.org/tracker/CVE-2026-3184),
[dpkg](https://security-tracker.debian.org/tracker/CVE-2026-91094),
[SQLite](https://security-tracker.debian.org/tracker/CVE-2026-119373)를 12/5 KST에 다시 확인했다.
trixie에서 수정되지 않은 패키지를 다른 Debian 배포판과 섞지 않는다. 공급자 실호출이나
취약점 exploit 재현은 하지 않았다.

## 새 소스와 검증 범위

이전 이미지 대비 실행 변경은 `batch.py`, `catalog_domain.py`, `catalog_store.py`, `cli.py`,
`config.py` 다섯 파일이다. SQL 001~003, `provider_state.py`, `provider.py`, 모델·요청/응답
형식과 이미지 권한 경계는 그대로다. worker는 분당 10회이고 timeout 10초·비동기 재시도
기본값을 유지한다. 실제 production 이미지에서 무네트워크·읽기 전용 root·cap-drop ALL의
합성 worker probe가 TLS 검증, redirect 거절, 262144바이트 응답 상한, 외부 호출 0,
분당 10회를 확인했다. 기존 이미지→새 이미지→기존 이미지의 합성 provider-state 왕복은
외부 호출 없이 통과했다. 이 결과는 운영 DB 무손실 검증을 대신하지 않는다.

## 재개 조건

- ECR 검토는 `2026-12-04T16:26:00Z` 이상 `2026-12-05T15:00:00Z` 미만,
  이번 실행 manifest digest에만 유효하다. Trivy API/worker 검토는 UTC 12/4~12/5이다.
  기존 DB의 검토 기한은 연장하지 않는다.
- ECR scan 완료·feed가 24시간 이내여야 한다. 새 취약점, 수정 메타데이터,
  설치 버전, 심각도, 소스, 실행 digest 또는 권한 경계가 달라지면 다시 중단한다.
- PR 검증·사용자 병합 후에도 새 데이터 계약·Compose/runtime 보호 계약 및 복구 절차가
  통과해야 GPU API·worker 교체를 진행한다. 03:00~05:00 KST 수집창에는 worker를 교체하지 않는다.
  상품 DB·provider-state·코치 대화·모델·색인·기존 이미지와 실패 기록은 보존한다.
- Agent 활성화는 별도 Compose/보호 계약과 모델 `claude-haiku-5-5` 고정 검증이 필요하다.
  이 보안 검토는 Agent나 유료 호출을 승인하지 않는다.
