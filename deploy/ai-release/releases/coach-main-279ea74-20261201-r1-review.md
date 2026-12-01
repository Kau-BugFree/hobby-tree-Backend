# 최신 코치 main 이미지 배포 후보

Issue #377. 이 파일은 검토 증거이며 배포 완료 기록이 아니다.

## 고정 소스와 범위

- 선행 BE PR #375 head `9dde654d97854bd95d3fd3c3b4ce3b10f02470fc`.
- develop Merge Commit `a3b2723e63bd8f4108758f44fdcdd08f46c0555f`.
- AI main `279ea74ed9d54cd5d6f2548b9779b628dbc43350`(AI #32 포함).
- source export 49파일 manifest SHA-256 `a851726a159e0dd8439a27eff24363233b21f37f20c139693954e12e57399c26`.
- 새 ECR manifest `14a83d0e27d444467a4dd7c4fda5c5d5e0f967993c56beb64303e7b71ac6d785`.
- 새 config `66b9da82d311b53dd2ae2b47b76873b6737d4f93e1fbe5ef2630eb3598829d6d`.
- 이전 운영/실패 복구 manifest `db467d830849fcc590e6b00406b48dc8535d65e32cb057342c79847599724e73`.

코치 한 서비스의 코드 이미지만 교체한다. develop의 별도 백엔드 변경 29파일, 추천·준비물
API/worker/DB, Flyway, 모델/색인과 Secret은 제외한다. 새 태그를 로컬 이미지 식별자로
추정하지 않고 실제 ECR manifest 본문의 SHA-256 및 config digest까지 대조했다.

## 호환성·격리 검증

- Linux 계약62개, upstream1,169개 통과·실제 recipe 색인 실물이 없는 원래 조건1개 skip.
- 실제 후보 라우터9개·STT14개, stale index 거부, RO bind 검색·RW 합성 대화 검증 통과.
- 256MiB 임시 공간·544,888행 recipe SHA-256
  `2c9354c31228f310da9932ca7b72ff3da61592f398008e9d0ffc5cd4e81fac20` 일치.
- 기존/신규 OpenAPI `bdd71be07b8a312e2ae373410db8b9cfa9b198656ea1047b632d2247d867baea` 동일.
- 기존/신규/복구 이미지로 동일 합성 DB를 열어 새 대화·pending confirmation·cache·충돌409 보존.
- SQLite schema `6c19396d3e32a3574d1a34c46361794b995e193cf50520af087ff1528a86c257` 동일.
- source의 store.py, 임베딩 모델/차원·RO 색인 형식·실물 입력과 기존 STT wrapper 유지.
- 선행 PR #375의 CI5개 성공·조건부1개 skip, 정확한 head의 Codex 지적0.

위 검증은 실제 GPU 새 이미지 기동/메모리나 실앱·유료 응답 검증을 대신하지 않는다.
운영 직전 기존 runner의 runtime/Compose/보호 자산/승인 journal chain 검사를 다시 통과해야 한다.
차이가 나면 자동 repin·가드 완화 대신 중단한다.

## 독립 Basic scan·잔존 위험 검토

2026-12-01 16:52:55 KST 신규 digest의 독립 검사 COMPLETE.
Critical/High0, Medium1이며 기존 검토 결과와 전체 finding description/URI/attributes가 동일하다.

| 항목 | 결과 |
| --- | --- |
| CVE/패키지 | CVE-2026-91094 / dpkg1.22.22 / MEDIUM |
| 관련 경로 | 악성 quilt 소스 패키지의 symlink 및 실패한 patch 복원 처리 |
| 실제 후보 | dpkg-dev `not-installed`, dpkg-source·Dpkg/Source 모듈 부재 |
| 실행 제한 | UID10001, capability0, no-new-privileges, RO rootfs |
| 미포함 동작 | Debian source package 압축 해제/빌드 |

이는 취약점 수정/0건이라는 뜻이 아니며 위 실행 제약에 한정한 영향 검토다. dpkg-query는
미설치여도 exit0을 반환할 수 있어 실제 설치 status를 확인했다. 최초 관측 도구 실패와
후속 통과 기록을 모두 보존했다. [ECR가 보고한 CVE](https://nvd.nist.gov/vuln/detail/CVE-2026-91094).

검사 완료·취약점 DB 갱신·manifest 검토의 현 유효 한계는 **2026-12-02 16:52:55 KST**다.
실행 직전 exact digest의 최신 Basic scan을 다시 읽고 모든 심각도와 fix metadata를 대조한다.
미검토 항목·만료·검사 실패는 중단 사유이며 검토 없이 allowlist/만료 시각을 갱신하지 않는다.

## 승인형 자동배포·복구

1. main 기반 고정 후보의 develop 출처를 확인한 뒤, AI 관련19파일만 main 승격한다.
   사용자 Merge Commit·GitHub 보호 규칙은 우회하지 않는다. Backend Main Release는 실행하지 않는다.
2. 운영 직전 GPU/기존 이미지·healthy·5GiB·RO 모델/색인·RW 최신 대화 경로·policy/완료 journal,
   디스크 여유·신규 scan 및 팀원 사용 종료를 확인한다. GPU 전체 정지·재기동은 하지 않는다.
3. main의 `AI approved image release`를 `release_id=coach-main-279ea74-20261201-r1`로 수동 실행한다.
   사용자가 `hobbytree-ai-production`을 승인한 뒤 GitHub→OIDC→고정 SSM→기존 runner가 교체한다.
4. 기존 설정 그대로 신규 이미지의 startup/health·보호 자산·runtime/Compose를 검증한다.
   STT·Haiku·상품 유료 호출 없이 코치만 교체하며 중단4~15분을 예상한다.
5. 교체 중 실패하면 runner가 이전 Compose/이미지로 복구한다. 약11분을 추가로 고려한다.
   새 대화를 포함한 같은 최신 SQLite를 유지하고 과거 백업/DB를 덮어쓰지 않는다.
6. SSM/GitHub 취소·시간 초과는 command ID와 journal로 확인하고 재시도하지 않는다.
   복구 실패는 공개 차단과 증거를 유지한다. 완료 release를 실패 recovery 명령으로 되돌리지 않는다.

## Agent는 별도 설정 전환

사용자는 Agent 활성화까지 준비하도록 선택했다. 이번 manifest는 **기존 Agent 비활성 설정**을
유지하는 image-only 전환이다. #32의 되묻기 보호는 Agent를 켰을 때 동작한다.
`compose.agent.yml`은 true/판단30초/턴60초의 후보 설정만 제공하며 자동 적용하지 않는다.
Agent 활성화는 runtime/Compose 계약을 바꾸므로 별도 버전의 baseline 설치·복구 도구 검증과
실제 변경 범위 확정이 필요하다. 기존 C1/providerSettingsChangeAllowed=false를 덮어쓰지 않는다.
기존 키와 `claude-haiku-5-5`만 사용하며 질문당 판단 호출이 최대1회 늘 수 있다. 직접 유료 검증은 제외한다.
