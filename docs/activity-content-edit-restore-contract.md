# 콘텐츠 편집·버전 증가·복원 규약 — Issue #130

기준: develop `2909e1821ad4d8608a5b2f692fb536d06aab7628`, V1~V33. 이 문서는 개발 계약과 격리 검증 절차다. 운영 역할 부여·DB 쓰기·백업 복원·서비스 중단·배포 승인이 아니다. 준비물 **추천 서비스**는 범위 밖이다. 아래 activity_materials는 활동 상세의 기존 카탈로그 자식 테이블이다.

## 1. 편집 대상과 버전 의미

`contentVersion`은 활동 실행 콘텐츠의 aggregate 버전이다. 기록의 `version`(진행 저장 CAS), 성장 단계 번호(0~5), Flyway V 번호와 다르다.

| 항목 | 확정 규약 |
| --- | --- |
| V18 도입 이전 데이터 | baseline 1, contentUpdatedAt=null은 과거 변경 시각 미상. 현재 시각으로 백필하지 않음 |
| 새 활동 생성 | 버전 1, DB 실제 생성 시각. 같은 트랜잭션의 단계·준비물 입력도 버전 1 |
| 이후 유효 변경 | 해당 활동별 최상위 트랜잭션당 버전 +1. 여러 SQL/자식 변경도 +1 |
| no-op | 같은 값으로 갱신하면 버전·콘텐츠 변경 시각 유지 |
| rollback | 콘텐츠·버전·시각 모두 이전 상태 유지. 실패 증거는 DB 밖에 보존 |
| 원문으로 되돌리기 | 새 편집으로 처리하여 버전 +1. 과거 버전/시각을 다시 쓰지 않음 |
| 내부 content_change_xid | 한 트랜잭션 내 증가를 합치는 DB 내부 xid8 토큰. API/캐시 키/외부 버전으로 사용하지 않음 |

V18 trigger가 변경을 감지한다. 활동 이름·소속 단계·소개/상세·시간·비용·난이도·조건·주의·공개 상태·활동 이미지가 대상이다. 실행 단계와 카탈로그 준비물의 insert/update/delete도 부모를 갱신한다. 자식 관계 이동은 이전/새 부모 모두 갱신한다.

취미 실내외/지원 여부 변경은 하위 활동 전체, 취미 이미지 변경은 활동 자체 이미지가 없는 fallback 활동만 갱신한다. 단계 번호/소속 취미 변경도 하위 활동에 전파된다. V32 `display_order`와 reviewed_at 등 감사 필드만의 변경은 실행 버전을 증가시키지 않는다. 카탈로그의 목록 순서 변화와 실행 내용 변화는 구분한다.

## 2. 현재 writer와 공개 조건

현재 일반 활동 공개/편집 API는 없다. 승인된 정비 도구는 [#126 runbook](activity-content-repair-runbook.md)이며 title/is_required 두 열만 복구할 수 있다. 이 규약을 임의 필드의 운영 편집 도구가 구현됐다는 의미로 사용하지 않는다.

새 공개 writer의 구현 기준은 다음과 같다.

1. 변경 계획에 실제 대상 ID·원문·기존 버전·변경값·영향 받는 부모·정책 근거와 SHA를 고정한다. 다른 결과를 같은 승인으로 확대 적용하지 않는다.
2. PUBLISHED로 전환할 최종 활동은 실행 단계 1개 이상, 비어 있지 않은 제목·본문, 모든 실행 단계 isRequired=true를 충족해야 한다. DRAFT의 미완성 값은 허용하며 NULL을 false로 간주하지 않는다. 준비물의 필수 여부는 변경하지 않는다.
3. 신규 시작은 #326의 API-26에서 동일 조건을 방어한다. API-25 조회 성공은 시작 가능을 보장하지 않는다. 기존 PUBLISHED 값의 일괄 수정/자동 비공개 처리는 하지 않는다.
4. 공개 상태와 자식 전체 조건을 같은 잠금·트랜잭션 안에서 최종 검증한다. 다른 행을 참조하는 조건을 단순 CHECK로 대체하지 않는다. 일반 writer API/새 DB 제약은 별도 구현 범위다.

## 3. 잠금·경쟁·재시도

현재 시작은 회원 → 소유 나무 → 기존 진행 확인 후, 취미 → 단계 → 활동에 FOR SHARE를 획득하고 경로를 재확인한다. 내용과 버전은 그 잠금 아래 같은 트랜잭션에서 스냅샷으로 저장한다. 부모 관계가 바뀌면 재확인 결과에 따라 중단하며 옛 버전과 새 내용을 섞지 않는다.

운영 배치 편집의 기본안은 단일 writer와 유지보수 시간대다. 독립 writer들이 같은 규약을 사용하는 것을 전제로 다음 순서를 따른다.

1. hobbies → hobby_stages → activities → activity_materials → activity_steps 순서로 SHARE ROW EXCLUSIVE 테이블 잠금을 획득한다. 미사용 테이블은 생략할 수 있지만 공통 순서를 뒤집지 않는다. #126의 네 테이블 순서는 이 순서와 일치한다.
2. 영향 받는 activities를 ID 오름차순 FOR UPDATE로 선점한다. 관계 이동은 옛/새 부모 모두 포함한다. 자식 변경 전에 부모를 잠가 trigger의 자식→부모 경합을 피한다. 테이블 잠금은 신규 자식/부모 삽입으로 인한 대상 확대도 차단한다.
3. 잠금 후 계획의 원문·전체 범위·버전을 다시 비교하고 drift가 있으면 전체 rollback한다. 사용자 기록 테이블은 콘텐츠 writer의 변경 대상이 아니다.
4. 기존 정비 도구 기준 lock_timeout=3초, statement_timeout=60초, idle_in_transaction_session_timeout=120초다. 이는 전체 작업 시간 상한이 아니다. 운영 중단 허용 시간과 감시자는 적용 승인에서 따로 정한다.
5. 55P03(잠금 timeout), 40P01(교착), 40001(직렬화 실패)는 트랜잭션 전체 rollback 후 중단한다. 자동 무한 재시도·부분 성공·단계 건너뛰기는 하지 않는다. 재시도는 실패 기록을 보존하고 새 읽기 결과·계획으로 검토한다.

시작이 먼저 SHARE를 잡으면 편집이 기다린다. 편집이 먼저 활동 UPDATE 잠금을 잡으면 시작이 기다렸다 commit된 새 버전·내용을 읽는다. 기존 진행의 이어하기는 원본 재캡처 없이 시작 스냅샷을 사용한다. 일반 조회는 MVCC로 이전 commit 내용을 볼 수 있으며, 전체 REST 응답의 일관성은 기존 repeatable-read 조회 계약을 따른다.

## 4. JPA·불변 기록

DB-generated contentVersion/contentUpdatedAt을 애플리케이션이 계산하거나 직접 설정하지 않는다. 자식의 JDBC/native DML이 부모 trigger를 실행해도 이미 영속성 컨텍스트에 올라온 부모 객체는 자동 갱신되지 않는다. 같은 트랜잭션에서 `flush()` 후 부모 `refresh()`로 값을 가져온다. 동일 영속성 컨텍스트의 find 재호출만으로 최신 값이 보장되지 않으며, flush 전 clear로 미저장 변경을 버리지 않는다.

기존 activity_records, activity_record_contents, activity_record_steps, 성장 기여 원장, 완료·삭제 receipt는 콘텐츠 편집·복원의 UPDATE/DELETE 대상이 아니다. 새 정책은 새 시작에 적용한다. 기존 선택 단계 스냅샷과 최초 완료/삭제 재응답은 저장된 사실을 유지한다. 이미지 URL 복사만으로 실제 이미지 파일 보존을 보장할 수 없으며 파일 수명은 #242에서 정한다.

동시 실제 사용자 활동이 있으면 전체 테이블의 전후 hash가 달라질 수 있다. 편집 트랜잭션의 일관된 MVCC 기준으로 비대상 테이블 보존을 검증하거나, 합의된 쓰기 중단 상태에서 비교한다. 다른 사용자의 정상 활동을 콘텐츠 rollback 대상으로 취급하지 않는다.

## 5. 권한·직접 SQL 경계

편집 담당자는 계획·원문을 검수하고, 실행 담당자는 승인된 도구·SHA를 고정한다. 최종 운영 승인은 사용자 김우빈이 별도 적용 요청으로 수행한다. 실제 콘텐츠 검수자·실행자·시간·대상 DB·정지 창은 각 적용 기록에 기입하며 이 문서가 임의로 팀원 승인을 대행하지 않는다.

일반 writer는 필요한 카탈로그 SELECT와 허용 열의 쓰기만 가진다. 자식 trigger가 사용하는 부모 activities.content_updated_at 갱신 권한도 필요하다. **현재 운영 역할이 이 최소 권한으로 설정됐다고 주장하지 않는다.** 실제 역할·정책 변경은 별도 승인 대상이다. 열 권한만으로 모든 단계 필수 정책이나 편집 도구 사용을 강제할 수 없으므로 요청 검증과 계획 검토를 함께 적용한다.

기록/원장/receipt 쓰기, 테이블 소유권·DDL·TRUNCATE·session_replication_role 변경은 일반 콘텐츠 writer에게 주지 않는다. 임의 SQL, trigger 비활성화, 카운터/시각 reset으로 검증을 우회하지 않는다. 운영 SQL/설치기를 이번 PR에서 제공하거나 실행하지 않는다. 아래 논리 복원의 내부 토큰 정리는 별도 승인된 비공개 복원 대상의 소유자 유지보수 경로에만 허용하는 예외다.

## 6. 실패 후 콘텐츠 복구와 전체 DB 복원 구분

**편집 rollback/내용 복구:** commit 전 오류는 전부 rollback한다. commit 불명확 시 receipt를 보존하고 별도 read-only 조회로 before/after와 비교한다. after와 일치할 때만 조건부 복구를 검토한다. 이후 다른 편집이 있으면 덮어쓰지 않는다. 내용을 이전 값으로 돌려도 현재 버전은 증가하며, 그 사이 시작한 기록의 스냅샷을 고치거나 지우지 않는다. 두 열 정비의 실제 도구·증거 규약은 #126을 재사용한다.

**전체 DB 논리 복원/다른 클러스터 이전:** 다음은 준비·검증 절차이며 운영 실행 승인이 아니다.

1. 소스의 쓰기 중단/일관된 백업 시점을 합의한다. pg_dump는 DB 단위의 일관된 dump를 만들지만 역할 등 클러스터 전역 객체는 별도로 관리한다. dump SHA·PG major·migration 파일 SHA/성공 이력·권한 계획을 기록한다.
2. 공개 경로·앱 writer·스케줄러가 연결되지 않은 새 대상에 복원한다. 원본 클러스터를 덮어쓰지 않는다. 복원 경고/실패를 무시하지 않는다. 신뢰한 백업만 사용하며 필요한 역할·소유자 매핑은 별도 검토한다.
3. 복원된 카탈로그/기록/스냅샷/성장/receipt·identity sequence·제약·trigger 상태를 백업과 비교한다. 기록별 참조와 실제 수량을 검증하고 준비되지 않은 대상은 공개하지 않는다.
4. `content_change_xid`는 소스 클러스터의 내부 토큰이므로 대상 트랜잭션과 우연히 같을 수 있다. 그대로 쓰면 첫 편집에서 버전 증가가 합쳐지는 문제가 생길 수 있다. **같은 DB의 내용 복구와 달리**, 논리 복원 대상에서는 앱 재개 전에 이 열만 NULL로 정리한다. 버전·contentUpdatedAt·내용·사용자 기록은 유지한다.
5. 현재 trigger는 내부 열만 갱신하면 원래 값을 돌려놓으므로 단순 UPDATE로 정리했다고 판단하면 안 된다. 승인된 소유자 유지보수 트랜잭션과 배타 잠금 아래 activities_content_revision 한 개만 잠시 중지하고 내부 열만 정리한 뒤 같은 트랜잭션에서 원복·검증한다. ALL trigger/RI 제약을 일괄 끄거나 원본 운영 클러스터에 적용하지 않는다. 실패 시 트랜잭션을 rollback하고 대상은 비공개로 유지한다.
6. 내부 토큰을 제외한 전체 데이터가 동일하고 토큰은 NULL, trigger가 정상 활성임을 확인한다. 실제 변경을 commit하기 전 별도 복제/격리 자료로 첫 편집 +1, 여러 자식 편집 +1, no-op 불변·시작 스냅샷·기존 완료/삭제 재요청을 검증한다. 과거 버전을 1로 초기화하거나 전역 transaction ID를 조작하지 않는다.
7. 새 대상에서 사용자 쓰기를 받기 전까지는 원본 유지가 복구 경로다. 쓰기 시작 후에는 새 기록·대화 등 추가 변경의 보존/역이전 계획 없이 원본으로 되돌리지 않는다. 물리 RDS snapshot/PITR 복원은 논리 복원과 다른 별도 리허설이며 이번 검증으로 완료했다고 하지 않는다.

## 7. 격리 검증과 완료 범위

`scripts/tests/test_activity_content_contract.py`는 localhost의 전용 DB 두 개와 일치하는 port mapping·전용 label을 가진 별도 PostgreSQL17 컨테이너만 허용한다. 빈 DB에서 V1~V33을 적용하고 합성 자료만 사용한다. 운영 터널/실제 자격증명을 사용하지 않는다. 로컬 및 CI에서 필요한 테스트 설정은 `content-contract-validation.yml`에 있다.

- 신규 baseline, 다중 부모/자식 편집 1회 증가, no-op/rollback, 순서·감사 필드 비대상.
- 자식 관계 이동의 양쪽 부모, 상속 이미지/실내외/지원 여부·단계 관계 전파.
- 독립 connection의 시작 SHARE/편집 UPDATE 경합, 잠금 timeout 전체 취소, 신규 삽입 차단.
- 제한 역할의 trigger 부모 갱신 및 기록 쓰기·버전 직접 변경·TRUNCATE·trigger 해제 거절.
- 별도 PostgreSQL 클러스터 사이 실제 pg_dump/pg_restore, 대상 테이블 전체 행·identity counter 대조, 합성 xid 충돌 재현 후 rollback, 내부 토큰 정리·데이터 보존·첫 편집 +1. 정리 실패 시 trigger 상태와 데이터도 rollback.
- 기존 ActivityDetailIntegrationTests: JPA refresh·repeatable-read·상속 메타데이터.
- 기존 ActivityRecordStartIntegrationTests: 편집/시작 순서 경쟁, 기존 스냅샷 이어하기·완료/삭제 재요청.
- 기존 #126 테스트: 전체 규모 조건부 적용·내용 복구·후속 drift 거절·receipt 실패·기록 보존.

개발 규약·격리 검증·CI·리뷰 완료와 실제 팀 운영자 지정·접속 권한·운영 복원 승인·실제 앱 E2E를 구분한다. 운영 적용은 모두 미실행이다. Redis/인증은 기존 Java 통합 테스트의 격리 fixture를 사용하며 두 클러스터 DB 규약 시험은 인증/Redis를 호출하지 않는다.

## 근거

- [PostgreSQL 17 transaction ID 함수](https://www.postgresql.org/docs/17/functions-info.html#FUNCTIONS-PG-SNAPSHOT): pg_current_xact_id와 xid8의 의미. 복사 토큰 충돌 위험은 이 동작과 저장소 V18 trigger를 대조한 판단이며 격리 시험으로 재현한다.
- [pg_dump](https://www.postgresql.org/docs/17/app-pgdump.html), [pg_restore](https://www.postgresql.org/docs/17/app-pgrestore.html): 일관된 DB dump·역할 분리·복원 오류 처리.
- [ALTER TABLE trigger 제어](https://www.postgresql.org/docs/17/sql-altertable.html): 소유자/trigger 제어 권한과 복원 대상 유지보수 절차.
- V18__add_activity_content_metadata.sql, V28의 불변 스냅샷 trigger, V32 display_order, ActivityRecordSnapshotRepository.lockCatalog, ActivityRecordStartService.
