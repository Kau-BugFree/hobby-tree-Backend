# 준비물 AI 9906ade 데이터 호환성 사전 검토

이 문서는 운영 데이터나 설정을 변경하지 않는 소스 대조 결과다. 기존 `cb21fa89`의
`data-contract-review.json`과 새 `9906ade`의 `source-lock.json`에서 실행 파일을 비교한다.

- 변경된 실행 파일은 `batch.py`, `catalog_domain.py`, `catalog_store.py`, `cli.py`,
  `config.py` 다섯 개다. `sql/001_catalog.sql`~`003_sync_activity_materials.sql`,
  `provider_state.py`, `material_export.py`, 모델·요청/응답 형식 파일은 동일하다.
- 새 `catalog_store.py`는 기존 공급자 호출 예약 테이블과 SQL을 유지하면서 허용
  상한을 분당 6에서 10으로 높인다. `config.py` 기본 제한도 10으로 바꾸고,
  `cli.py`는 완료된 작업의 시작 간격을 최소 6초로 조절한다. 명시적인
  `WORKER_POLL_SECONDS`를 설정한 경우에는 기존 대기값을 따른다.
- `batch.py`의 DB 오류 재시도값은 새 `poll_interval` 속성을 사용한다.
  PostgreSQL·SQLite의 DDL, 공급자 상태 파일명·테이블·직렬화 형식은 바뀌지 않는다.

격리 테스트는 위 다섯 파일 이외의 실행 파일 해시가 달라지면 실패한다.
이는 **소스 수준의 사전 검토**다. 기존 `cb21fa89` 데이터 계약을 새 이미지에
재사용하는 것을 `data_contract.review()`가 계속 차단한다. 새 이미지의 실제 digest와
파일 해시를 고정하고, 구 이미지 → 새 이미지 → 구 이미지의 합성 provider-state
왕복·PostgreSQL import/replay를 통과한 뒤 새 계약을 발급해야 한다. 실제 상품
데이터나 운영 DB를 복원·수정하지 않는다.
