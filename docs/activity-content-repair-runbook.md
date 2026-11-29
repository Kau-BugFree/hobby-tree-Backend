# 전체 활동 콘텐츠 정비·복구 (Issue #126)

일반 편집·버전·잠금·논리 복원 기준은 [#130 규약](activity-content-edit-restore-contract.md)을 참고한다. 아래 도구는 두 열 정비·내용 복구에 한정되며 전체 DB 복원 도구가 아니다.

2026-11-28 사용자 확정: 모든 활동의 실행 단계는 필수이다. 제목은 instruction 원문을 그대로 사용한다. 준비물의 필수 여부는 별개이며 변경하지 않는다.

이 도구는 기존 카탈로그 정비용이다. 미래 콘텐츠 입력에 정책을 강제하는 스키마/API 변경이나 기존 사용자 기록의 소급 수정은 포함하지 않는다. 전체 단계 체크 후에도 API-29 완료 요청이 필요하다.

## 범위와 보존

`scripts/activity_content_repair.py`는 공개·비공개, 지원·미지원 취미를 포함한 **현재 전체 activities/activity_steps**를 계획에 담는다. 알려진 386활동·1,313단계는 과거 조회 수치이므로 실행 직전 개수·원문을 재검토한다. 수량이 달라졌다고 자동으로 확대 승인하지 않는다.

변경 열은 `activity_steps.title=instruction`, `is_required=true` 두 개뿐이다. 기존 V18 trigger가 변경된 부모의 contentVersion을 트랜잭션당 1 증가시키고 시각을 기록한다. no-op은 버전·시각이 그대로다. 적용된 Flyway SQL·trigger·ddl-auto는 변경하지 않는다.

활동/step ID·순서·instruction·준비물·이미지·공개 여부를 보존한다. 사용자 기록·스냅샷·성장 원장·완료/삭제 재요청 응답에는 UPDATE/DELETE하지 않는다. 기존 기록은 이전 스냅샷 정책을 유지하고 새 시작만 정비된 콘텐츠를 캡처한다.

## 사전 준비 (서버 변경 없음)

1. 검증된 도구 커밋과 대상 DB/스키마를 확인한다. DB 연결은 승인된 libpq `PGSERVICE`/`PGPASSFILE` 등으로 공급한다. 비밀번호를 명령행·문서·GitHub에 적지 않는다.
2. `scripts/item-export-requirements.txt`의 고정 psycopg를 사용한다. evidence 폴더는 운영자 전용으로 보호하고 새 파일명만 사용한다. 계획·receipt에 사용자 데이터는 없지만 내부 콘텐츠와 ID가 있으므로 공개 게시하지 않는다.
3. 읽기 전용 조회 계정으로 `python scripts/activity_content_repair.py plan --output plan.json`을 실행한다. 기존 파일은 덮어쓰지 않는다. 30초 제한·repeatable-read/read-only 트랜잭션이며 DB 쓰기 없음.
4. 출력된 문서 SHA-256과 계획 안의 전체 활동·단계·원문·기존 title/is_required·부모 버전을 검토한다. 빈 단계, 누락 순서, 빈/160자 초과 instruction은 계획 생성부터 실패한다. 원문을 자르거나 단계를 합치지 않는다.
5. 승인 범위는 이 **구체적 계획의 SHA·개수·대상 DB**로 고정한다. 사용자에게 검증 결과, 잠금 영향, 복구 조건을 보고한 뒤 실제 적용을 승인받는다.

## 적용 (별도 운영 승인 필요)

```text
python scripts/activity_content_repair.py apply --input plan.json --output apply-receipt.json --confirm-sha256 <검토한-plan-문서-SHA>
```

필요 권한: 네 카탈로그 테이블 SELECT 및 잠금 권한, activity_steps 두 열 UPDATE, 기존 trigger의 부모 activities 갱신 권한. 권한 부여 자체는 이 도구가 수행하지 않으며 실제 역할 최소 권한은 적용 전 별도 확인한다. 기록/성장 테이블 쓰기 권한은 불필요하다.

하나의 트랜잭션으로 전체를 적용한다. hobbies → hobby_stages → activities → activity_steps 순서의 SHARE ROW EXCLUSIVE 테이블 잠금으로 동시 콘텐츠 쓰기·신규 삽입을 차단하고, activities를 ID순 FOR UPDATE하여 활동 시작의 FOR SHARE와 직렬화한다. 다른 콘텐츠 편집은 중지된 시간대가 적합하다. 활성 시작 트랜잭션 때문에 3초 내 잠금을 얻지 못하면 자동 취소한다. 각 SQL 60초, idle transaction 120초 제한이다. 전체 작업 시간 상한은 아니며 운영자가 별도로 감시한다.

잠금 후 전체 원본이 계획과 하나라도 다르면 중단한다. 오류 발생 시 전체 rollback한다. 부분 적용 후 다음 활동으로 넘어가지 않는다. 활동 시작 요청은 잠금 기간 대기하거나 timeout될 수 있다. 앱 서버 재배포·재부팅은 필요하지 않으나 무중단을 보장하지 않는다. 로컬 시험 시간을 운영 소요 시간으로 간주하지 않는다.

DB commit 전 변경 전후 카탈로그·SHA·변경 행수·요청 SHA가 담긴 receipt를 독점 생성하고 fsync한다. 기록 저장 실패도 rollback한다. 성공 출력 `committed` 후 새 readonly plan으로 실제 상태를 확인한다. 같은 입력·receipt로 재실행하면 현재 상태가 receipt.after와 정확히 같을 때만 `already_applied`로 종료한다.

## 실패·연결 단절·복구

- commit 여부가 불분명하면 receipt를 삭제하지 않는다. receipt의 상태 문구는 의도적으로 PREPARED이며 단독 성공 증거가 아니다. 별도 readonly plan의 before를 receipt.after와 비교한다. 같으면 commit된 상태, receipt.before와 같으면 미반영 상태다. 어느 쪽도 아니면 후속 변경/불완전 증거이므로 자동 복구 금지.
- 미반영 상태이면 원본 실패 receipt를 보존하고, 새 계획·새 receipt 파일명으로 다시 검토한다. 같은 파일을 덮어쓰거나 hash 확인을 생략하지 않는다.
- commit된 변경을 복구할 때는 원래 apply receipt 문서 SHA를 검토해 다음을 실행한다.

```text
python scripts/activity_content_repair.py restore --input apply-receipt.json --output restore-receipt.json --confirm-sha256 <apply-receipt-문서-SHA>
```

복구는 현재 전체 카탈로그가 적용 직후와 정확히 같을 때만 허용한다. 후속 콘텐츠 수정이 하나라도 있으면 중단한다. 두 열만 원래 값(null/false 포함)으로 돌리며 부모 버전은 다시 증가한다. 버전·시각을 과거로 되돌리지 않는다. 복구도 독립 receipt, 원자적 transaction, 중복 재요청 검사를 사용한다. 적용 후 새로 시작한 사용자 기록도 삭제·역수정하지 않는다.

## 격리 검증

`CONTENT_REPAIR_TEST_DSN`은 `postgresql://127.0.0.1:<port>/hobbytree_content_ci`만 허용한다. 테스트 전용 PGUSER/PGPASSWORD를 사용한다. 빈 disposable PostgreSQL17에 저장소 전체 마이그레이션을 순서대로 적용한다. 테스트가 해당 DB만 초기화하므로 운영 터널이나 실제 DB를 이 이름/주소로 연결해서는 안 된다.

```text
python -m unittest discover -s scripts/tests -p test_activity_content_repair.py -v
```

검사: 전체 규모 386/1,313 적용·복구, 변경 전후 기록·스냅샷·완료/삭제 receipt·성장 원장 동일, 버전 1회 증가, no-op, 중복 요청, 원문 drift, 복구 전 후속 편집 차단, receipt 쓰기 실패, commit 전 중단 증거 보존, 160자/단계 누락 거절, 활동 시작 SHARE lock 경합. 실제 계정 앱 E2E나 운영 DB 적용 결과를 뜻하지 않는다.

운영 후 확인: 전체 title=instruction 및 is_required=true, 예상 행수/버전, 기존 기록 보존, 제보 활동 상세·시작·진행·완료/삭제 재요청을 합의된 검증 계정으로 확인한다. 실제 계정 쓰기 검증은 별도 범위다. Issue #126은 운영 정비가 끝나기 전 자동 종료하지 않는다.
