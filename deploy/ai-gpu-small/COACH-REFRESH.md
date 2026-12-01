# 코치 main 최신화·Agent 활성화 준비

Issue #373. AI main `279ea74ed9d54cd5d6f2548b9779b628dbc43350`(AI #32)을
고정한다. 소스 export 49파일의 manifest SHA-256은
`a851726a159e0dd8439a27eff24363233b21f37f20c139693954e12e57399c26`이다.
현재 운영 AI source `9364bfa`, 코치 C3 digest `db467d83…`와 구분한다.
이 문서는 운영 적용 완료 기록이 아니다.

## 코드와 기존 설정의 관계

- 새 main에는 코치 구조·상태 판단·완료 확인·STT가 누적돼 있다. #32의 5파일만
  구버전에 덮어쓰지 않는다. 현재 준비물 source `0920a3a` 이후 준비물/추천 코드 변경은 없다.
- `app/store.py`·대화 모델·임베딩 모델/차원·recipe fingerprint 코드와 기존 index 입력은
  유지한다. 세션 DB를 복사·복원·마이그레이션하지 않는다. 새 `pending_confirmation`은
  세션 JSON의 추가 필드이며 구버전 재열기·재전송 호환성을 합성 DB로 검증한다.
- 최신 native STT는 기존 GPU wrapper와 같은 경로를 선언한다. 고정 source의
  `app/main.py`에서 backend router 포함을 검토한 helper로 바꾼다. native STT만
  APIRouter에서 제거한 후 나머지 backend 경로를 포함하고, 기존 최상위 STT wrapper를
  한 번 등록한다. FastAPI의 lazy included router 내부 객체는 수정하지 않는다.
  기존 STT vendor·키 권한·프로젝트·long/global·7MiB·동시2·단절 취소·전체40초를 유지한다.
- 기존 RO index adapter의 세 파일 변경에 `app/main.py` binding만 추가한다.
  고정 원본의 before/after hash를 기록하며, 원본 저장소·모델·색인·store.py는 수정하지 않는다.

합성 평가 fixture `recipe_eval_cases.jsonl`은 Git 원문의 LF hash가 `e3c92887…`이지만
upstream 테스트는 원래 Windows CRLF hash `e0a508e0…`를 고정한다. 테스트 전용 export에서
이 두 고정 hash를 대조해 원본 CRLF bytes를 복원한다. 내용·기대 hash·upstream 테스트는
수정하지 않는다. 다른 bytes는 거절하고 production build context는 바꾸지 않는다.
실제 544,888행 recipe 색인이 없는 upstream 평가의 원본 대조 1건은 원래 조건대로
skip되며, 별도 GPU/recipe loader 검증과 구분한다.

## Agent 활성화

사용자가 Agent 활성화까지 준비하도록 선택했다. 실제 외부 유료 검증은 하지 않는다.
코드만 배포하면 `COACH_AGENT_ENABLED` 기본값은 false다. 별도 overlay
`compose.agent.yml`은 해당 coach에만 true·판단30초·backend 한 턴60초를 명시한다.
기존 Secret loader는 `claude-haiku-5-5`·노력 medium·재시도0·호출별30초를 유지한다.
Agent true는 기존 Haiku true 및 고정 모델과 함께일 때만 허용하며, 잘못된 flag/시간은
조용히 교정하지 않고 거절한다. 판단은 턴당 최대1회 추가되므로 팀원 요청의 Haiku 사용량은
증가할 수 있다. 키나 다른 모델로 대체하지 않는다.

Agent overlay는 runtime/Compose 계약을 바꾸므로 **기존 image-only runner에 그대로
밀어 넣을 수 없다**. 현재 baseline 가드·C1 호환 문서·성공 journal을 덮어쓰거나 완화하지 않는다.

## 운영 전환 순서와 남은 검증

1. 이 고정 source·adapter·합성 regression·CUDA 이미지·보안 검사·Codex 리뷰를 완료한다.
2. 사용자 Merge Commit 후 동일 이미지 게시·독립 scan, 새 digest와 복구 digest를 고정한다.
3. 기존 GPU가 실제 사용 중인지 확인하고, 현재 policy/journal/Compose·Secret·실행 이미지와
   대화 schema·모델/색인 해시를 읽기 전용으로 다시 확인한다. 새 코드의 시작/health는
   외부 호출이나 모델/색인 rebuild를 하지 않아야 한다.
4. 기존·신규 생성 OpenAPI/대화 상태·RO index·새 대화의 역호환성과 GPU 메모리를 검증한다.
   C1 계약 차이와 Agent runtime 변경은 새 증거·버전으로 검토하고 별도 활성화 절차를 준비한다.
   **이 PR은 새 호환성 digest·host policy·release manifest를 임의로 만들지 않는다.**
5. 합의한 유지보수 시간에 승인된 image-only 전환과 별도 Agent 활성화 단계를 실행한다.
   사용자 main Merge Commit 및 GitHub `hobbytree-ai-production` 승인은 사용자가 수행한다.
   새 환경 설정과 호환성 baseline 설치는 실제 hash·검증 결과를 보여 준 뒤 확정한다.
6. 실패 시 직전 Compose·이미지·설정으로 복구하되 같은 최신 RW 대화 DB를 사용한다.
   과거 DB/스냅샷을 덮어쓰지 않는다. 모든 실패 journal과 원본/신규 결과를 보존한다.

현재 코치만 대상으로 하며 준비물 API/worker/DB·추천·백엔드는 재배포하지 않는다.
운영 메모리 제한 5GiB와 RO nested bind를 유지한다. 초기 후보 Compose의 6GiB 값을
운영 설정으로 다시 적용하지 않는다.
GPU 전체 기동·정지나 공개 방화벽 변경을 전제로 하지 않는다. 실제 변경 창의 코치/STT
중단은 기존 runner 기준 4~15분, 복구 시 약11분 추가를 기준으로 직전 실측과 함께 제시한다.
유료 STT/Haiku/상품 검증은 실행하지 않는다. 실GPU·실앱 검증을 합성 테스트로 대체해
통과했다고 표시하지 않는다.
