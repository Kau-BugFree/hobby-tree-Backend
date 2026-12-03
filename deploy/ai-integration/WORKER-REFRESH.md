# 준비물 API·worker 코드 교체 준비

Issue #415. 로컬·CI 검증 범위이며 이 문서는 운영 변경 승인이 아니다.

## 고정 입력과 변화

- AI main `cb21fa89d8d325cfb5176a8e142fda5d6b34eb87` (#35).
- 기존 `0920a3a` 대비 allowlist 56개 중 batch.py, cli.py, config.py, tests/test_batch.py만 변경됐다.
- HTTP timeout 기본값은 5초에서 10초, worker guard는 timeout+2초 이내다.
  05:00 시간창 종료는 guard보다 우선하며 lease 기본 30초를 유지한다.
- 동일 검색어 timeout 후 60초·120초 대기하고 기본 최초 포함 3회까지 시도한다.
  이 대기는 해당 검색어에만 적용하고 worker는 기본 10초 poll로 다른 작업을 처리한다.
- 분당 6회, 회로 차단·Retry-After, Asia/Seoul 03~05시 창과 보관 기간은 유지한다.
- SQL·DB schema·의존성·API 계약은 동일하다. 기존 DB 이미지를 교체할 필요가 없다.
- AI develop #38의 분당 10회 확대는 포함하지 않는다. AI 저장소는 변경하지 않는다.

## 검증

source-lock 전체 hash 확인 후 production 및 tests 이미지를 빌드한다.
상위 AI 테스트는 network none에서 모의 공급자로 실행한다. 운영 Secret을 넣지 않는다.
완성된 production 이미지에서도 timeout/poll/lease/rate 기본값을 확인한다.
기존 격리 API·PostgreSQL 검증은 export 동기화, 재시도, 인증, DB 권한과 schema 호환성을 확인한다.
CI에서 OS·언어 패키지 보안 검사와 기존 fail-closed 기준을 유지한다.
미검토 취약점·수정 가능한 취약점·검토 만료가 있으면 게시 및 설치 후보로 통과시키지 않는다.
기존 보안 검토의 `worker off` 가정은 현재 수집 worker 운영을 포괄하지 않는다.
외부 HTTPS·provider-state 사용 경로 및 최신 수정 버전은
[활성 worker 보안 검토](WORKER-SECURITY-REVIEW.md)로 보완했다.
실제 이미지의 무네트워크 경계 검증을 CI에 추가했으며 DB의 검토 기한은 연장하지 않았다.
잔여 취약점의 수정 완료가 아니며, 로컬 검사만으로 게시·운영 설치를 승인하지 않는다.

## 승인 단계

1. PR 검증·리뷰 및 사용자 병합 후 동일 API/worker 이미지 1개 ECR 게시·독립 검사 승인.
2. 검사 통과 후 API와 worker 교체를 별도 승인한다. API 자동배포만으로 worker가 바뀌지 않는다.
   현 runner의 worker 보존 계약을 우회하지 않고, worker 교체와 새 runtime 계약을 함께 검토한다.
3. 기존 source·Compose·unit·digest·파일 보호 hash·실패 기록을 보존하고,
   catalog DB 및 provider-state의 일관된 백업을 확보한다.
   최신 운영 설정과 후보를 대조하여 API storage=true/filtering=false,
   worker true/true·provider-egress·분당 6회·기존 mount 경로를 유지한다.
4. 03~05시 수집창 밖에서 작업한다. worker만 먼저 중지하고 진행 중 lease를 확인한다.
   DB와 코치·STT·추천기·다음 활동 추천기는 중지하거나 재생성하지 않는다.
   후보는 API/worker만 교체한다. sync 및 수동 수집 명령은 실행하지 않는다.
5. 예상 API 중단 2~5분, 백업·검증 포함 15~30분을 계획값으로 둔다.
   실제 disk·백업 크기·이미지 다운로드 결과에 따라 설치 승인 직전에 다시 산정한다.

## 복구 및 완료 기준

- API health·인증·저장 데이터 조회·worker 설정·volume·네트워크·이미지 hash를 확인한다.
  수집창 밖 worker는 외부 요청 없이 대기해야 한다. 실제 수집 검증은 별도 승인 범위다.
- 실패하면 API/worker를 멈추고 보존한 Compose·이미지·runtime 계약으로 복구한다.
  schema 변경이 없으므로 DB 및 provider-state를 과거 백업으로 자동 덮어쓰지 않는다.
  새 상품·quota·lease 상태를 보존하고 복구한 코드의 호환성을 확인한다.
- 현재 코치 전용 자동배포 승인으로 이 worker 교체를 대신하지 않는다.
  운영 반영 전 ECR 검사 유효기간과 변경 후 보호 hash를 다시 확인한다.
