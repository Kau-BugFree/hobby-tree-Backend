# 준비물 API·worker 전환 준비 — Issue #446

## 고정 범위

- 기존 `cb21fa89` API·worker 실행 이미지만 AI `9906ade`의 동일 이미지로 교체한다.
  worker의 `ADPICK_RATE_LIMIT_PER_MINUTE`만 `6`에서 `10`으로 바꾼다.
- 상품 PostgreSQL 이미지·데이터, provider-state SQLite, item-sync, 다른 AI 서비스,
  코치 대화·모델·색인, Secret·네트워크·cron은 유지한다.
- `dataContract`는 검토한 이전 해시에서 새 해시로, `composeContract`는 검증한
  현재 Compose에서 후보 Compose의 해시로만 이전한다. 이전/후보 계약과 이미지
  출처는 `data-contract-transition-review.json`에 고정한다.
- ECR 실행 manifest, 보안 검토 시각·만료, 실제 GPU 구성과 모든 보호 해시는
  설치 직전 재검사한다. 검토 기한은 2026-12-06 00:00 KST **미만**이다.
  검사 항목이나 설정이 변하면 중단하고 새 검토를 수행한다.
- CI 재빌드의 `opentelemetry-api`는 검토된 ECR 이미지의 설치 버전
  `1.45.3`으로 고정한다. 새로 풀린 `1.46.0`은 고정 FastAPI `0.162.0`의
  테스트 요청 처리에서 `get_logger` 인자 불일치를 일으켰다. 이 변경은 기존
  ECR digest를 교체하지 않는다.

## 절차와 실패 경계

1. `cutover/package.py`가 고정 소스·합성 호환성 artifact·실제 읽기 전용 GPU
   해시로 불변 패키지를 만든다. 패키지와 실패 기록은 별도 경로에 남긴다.
2. `cutover/preflight.py`가 package 무결성, 정책·Compose·컨테이너와 peer,
   ECR Basic scan, 실제 이미지 설정·소스 파일, 디스크 여유를 확인하고 후보만
   기록한다. 이 단계는 컨테이너를 교체하지 않는다.
3. `cutover/install.py`는 01:30~05:00 KST에 실행을 거부해 02:00 수집 시작 전
   설치와 실패 복구 시간을 확보한다. 보호 락 아래에서
   worker를 중지하고 활성 수집 lease가 없음을 확인한 뒤, PostgreSQL dump와
   provider-state SQLite 백업·지문을 보존한다. API와 worker만 함께 교체한다.
4. 인증 거절 401과 저장된 상품 조회 200을 로컬로 확인한다. 공급자 요청이나
   Haiku·STT 호출을 하지 않는다. 런타임·다른 서비스·상품 DB·SQLite 지문과
   정책/Compose를 재확인한다.
5. 오류가 나면 기존 이미지·Compose·정책으로 API/worker를 복구하되 현재
   DB 위에 과거 백업을 덮지 않는다. 데이터 보존 여부가 입증되지 않으면
   `recovery_required`로 중단하고 기록을 남긴다.

현재 이 도구는 패키지와 격리 시험까지만 준비되었다. 실제 GPU 설치·서비스
재시작·운영 Agent 활성화·유료 호출은 이 PR에 포함되지 않는다.
