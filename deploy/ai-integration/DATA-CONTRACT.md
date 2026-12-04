# 준비물 API·worker 데이터 호환성 계약 — Issue #419

이 문서는 고정 이미지 두 개의 데이터 호환성 검토다. 운영 데이터 덤프나 변경 승인이 아니다.
기존 B 실패는 `dataContract=null`에서 서비스 변경 전에 중단했으며 그 기록은 보존한다.

## 고정 범위

- 기존 AI source `0920a3ada3b50700af61bf792c859c3606a4a1be`, API/worker image `c12c7d2b…`.
- 후보 AI source `cb21fa89d8d325cfb5176a8e142fda5d6b34eb87`, 실행 image `4547e210…`.
- 유지할 PostgreSQL catalog image `ba447a05…`. 정확한 digest와 파일 해시는
  `data-contract-review.json`에 고정한다. 다른 이미지로 자동 확대하지 않는다.
- 온디스크 대화·모델·색인과 코치 Agent는 이 계약의 대상이 아니다.

## 호환성 근거

SQL 001/002/003, catalog_store/catalog_domain, provider_state, domain/models, material_export,
matching/service/main/provider, 의존성 명세 및 BE의 entrypoint/import_export가 동일해야 한다.
이미지 안의 실제 파일을 검증하며 source label만으로 통과시키지 않는다.
운영 경로의 변경은 검토한 batch.py/cli.py/config.py 세 파일뿐이다. timeout 기본 5→10초,
작업별 재시도 대기 및 worker poll 변경이며 PostgreSQL/SQLite 테이블·직렬화 형식 변경은 없다.
이 세 파일도 구·신 exact hash를 모두 고정한다. 새 변경은 재검토한다.

합성 provider-state volume을 구→신→구 이미지로 열어 quota 호출 수 1→2→3,
실패 누적 2·generation 7 및 회로 시각 0, SQLite integrity=ok 보존을 확인한다.
모든 컨테이너는 network=none이고 운영 mount/키를 사용하지 않는다.
PostgreSQL은 기존 `check_containers.py`의 임시 DB·least privilege·import/replay/restart 및
고정 AI PostgreSQL 회귀를 함께 통과해야 한다. 실제 운영 DB의 백업 복원 완료를 뜻하지 않는다.

## 발급과 설치 전 검증

`check_data_contract.py`는 고정된 이전·후보 이미지의 파일과 합성 상태 왕복을 검증하고
새 파일에만 계약 artifact를 쓴다. 이미지 reference에 해당하는 Docker Id를 고정하여 태그 변경을 피한다.
Docker 저장소 방식에 따른 index/manifest/config Id 차이는 검토한 값만 허용한다.
artifact의 `dataContract`는 이미지·DB·보존 규약·이 검토 문서와 고정 spec에 연결된 정규 JSON의 SHA-256이다.
이 값은 단순한 임의 문자열이나 DB 데이터 자체의 해시가 아니다.

`verify_policy`는 이미지 pull·백업·service stop·설정 쓰기 **전에** null/빈 값/잘못된 형식 및
artifact와 다른 hash를 차단한다. `candidate_policy`는 메모리 안에서 해당 값만 채우는 제안이며
호스트 정책을 쓰지 않고 다른 서비스·enabled·기존 이미지 ledger는 그대로 둔다.
이미 확정된 다른 계약을 덮어쓰지 않는다. artifact는 검토 증거이며 서명된 승인 토큰이 아니다.

실제 설치는 현재 이미지·DB digest·원본 Compose/runtime·state mount와 고정 계약을 다시 대조한다.
ECR scan과 검토 유효기간도 별도 통과해야 한다. 기존 null 정책·Compose·journal·실패 기록을
root 전용 백업에 보존하고 승인된 설치 절차에서만 `dataContract`를 확정한다.
API/worker 두 이미지 변경으로 발생하는 Compose 계약 변경은 데이터 계약과 별도로 검증한다.
자동배포의 다른 서비스 계약을 임의 갱신하거나 기존 journal을 수정하지 않는다.

## 실패·복구

운영 적용 전 검증 실패는 변경 없이 중단한다. 서비스 중지 후 실패 시 기존 정책·Compose·이미지를
복구한다. 현재 상품·provider-state를 과거 백업으로 자동 덮어쓰지 않는다. schema 변경이 없다는
근거와 백업 무결성을 모두 보존한다. 수집창 밖에서 작업하고 실제 수집/유료 호출은 이 검사에 없다.
