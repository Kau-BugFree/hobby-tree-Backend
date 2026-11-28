# API-26 활동 시작·이어하기

> 2026-11-19 통합 계약: [활동 APIv2](api-v2-activities.md) · [코드·명세 대조/후속](activity-contract-status.md). 구현·병합과 운영 반영 상태는 구분한다.

Issue #128. 선행 원장 PR #136 / Issue #227은 develop b20952e에 병합됐으며 V27 뒤에 V28을 추가한다.
이 문서는 develop에 병합된 계약이며 운영 공개·migration 적용 완료를 뜻하지 않는다.
develop 대상 PR에는 선행 원장 변경을 중복 포함하지 않는다.

## 계약

`POST /api/v1/user-hobbies/{userHobbyId}/activity-records`, JWT, `{ "activityId": 양의 ID }`.

activityId는 양의 JSON 정수만 받는다. 소수·문자열·객체·배열·Long 범위 밖 숫자는 COMMON400_1로 거절하며,
소수를 잘라 다른 활동을 시작하거나 숫자 문자열을 묵시 변환하지 않는다.

- 신규: HTTP201 / RECORD201_1, 기존과 동일한 ApiResponse 형식.
- 동일 활동 진행 중: HTTP200 / RECORD200_1. 같은 recordId·startedAt·콘텐츠 버전·기록 버전·현재 체크를 반환한다.
- 다른 활동 진행 중: HTTP409 / RECORD409_1.
- 본인 나무404, 비ACTIVE 나무 TREE409_4, 취미 불일치 RECORD400_1, 단계 잠금 ACTIVITY403_1을 사용한다.
- 미등록·비공개·미지원·실행 단계 미등록·제목/필수 여부 미정비·하나라도 isRequired=false인 실행 단계는 ACTIVITY404_1로 시작을 차단한다.
- 진행 중인 본인 스냅샷은 live 카탈로그가 수정·숨김된 뒤에도 재사용한다. 회원/나무 ACTIVE 검사는 계속 수행한다.

응답: recordId, userHobbyId, activityId, status, contentVersion, completedStepIds,
progressPercent, version, startedAt, reused. 초기 version=1, required 진행률0이며 타이머나 모의 데이터는 없다.
2026-11-28 확정 정책(#129): 신규 시작은 모든 실행 단계의 isRequired=true를 요구한다. 모두 체크해야 100%이며 API-29로 명시적으로 완료한다.
정책 이전 스냅샷에 저장된 선택 단계만 기존대로 완료 목록에는 포함하고 필수 진행률 분자/분모에서는 제외한다.
기존 기록·스냅샷·성장·완료/삭제 응답은 소급 수정하지 않는다. 준비물의 필수 여부는 별도이며 변경하지 않는다.
활동 재시작은 새 기록이며 시작 자체는 성장 원장을 추가하거나 나무 단계를 변경하지 않는다.

## 사용자 확정 명세 보완 — 2026-11-18

시작 스냅샷이 없는 과거 진행 기록은 HTTP409 **RECORD409_5**로 시작·이어하기를 차단한다.
ID·step_progress·attempt_count·과거 시각을 보존하며 현재 콘텐츠로 과거 스냅샷을 만들지 않는다.
contentVersion/진행률/시작 시각을 추정하거나 본인 기록을404로 숨기지 않는다.
실제 정비·별도 종료는 승인된 데이터/정책 작업이며 이 API가 자동 수행하지 않는다.

## 트랜잭션·스냅샷

user 쓰기 잠금 → 소유 tree 쓰기 잠금 → 진행 record 쓰기 잠금 순서를 기존 API-19/21과 맞춘다.
신규 시작에서는 hobby → stage → activity 공유 잠금을 확보하고 소속을 재검증한 뒤 새 SELECT로 내용을 읽는다.
활동/취미/준비물/주의사항은 API-25 매핑을 사용하며 개인 isSaved와 live 실행 단계 배열을 JSON에 중복 저장하지 않는다.
실행 단계의 ID·순서·제목·설명·필수 여부·이미지를 별도 불변 행으로 복사한다. live step FK는 만들지 않는다.

자식 편집의 V18 parent-touch가 activity 공유 잠금과 경쟁하므로, 이전 버전+이전 내용 또는
편집 commit 뒤 새 버전+새 내용을 캡처한다. 여러 사용자는 카탈로그 공유 잠금을 같이 가질 수 있다.
관계가 잠금 대기 중 이동하면 시작 불가로 중단하며 다른 부모의 데이터를 섞지 않는다.
snapshot 저장·검증과 record 생성은 같은 transaction이고 commit 성공 뒤에만201을 반환한다.

## V28 후보와 보존

- 기존 기록은 format1로 남기고 record_version/elapsed_seconds를 null로 둔다. 기존 값은 갱신하지 않는다.
- 새 자체 기록 format2는 실제 startedAt, version1, elapsedSeconds0으로 생성한다.
- 기존 record pair UNIQUE 대신 나무당 IN_PROGRESS1개와 기여 flag origin pair1개를 보장한다.
- 이미 다중 IN_PROGRESS가 있으면 DDL 전에23514로 중단한다. 자동 삭제/종료/legacy 예외 index는 없다.
- 콘텐츠와 단계 membership·메타데이터는 DB trigger로 불변이며 단계 is_completed만 변경할 수 있다.
- format2의 snapshot 및 필수 단계 존재는 commit 시 지연 constraint trigger로 검사한다.
- 나무/회원 purge의 기존 record cascade는 유지한다. 원본 실행 단계 삭제는 snapshot에 전파되지 않는다.
- **활동 자체의 hard delete는 기존 record/원장 FK로 계속 차단한다.** 활동 물리 삭제 이후 조회까지 지원한다고 주장하지 않는다.
  물리 삭제·카탈로그 참조 분리는 API-27/콘텐츠 운영 후속 검토 사항이다.

## 기존 체험 인정과 반복 기록

pair당 record1개를 가정하던 API-39 조회를 원장 origin과 최신 기록 조회로 분리한다.
이미 기여한 활동의 새 자체 진행은 원장을 다시 만들지 않고 그대로 유지한다.
새 format2 자체 진행 중 체험 기여가 발생하면 별도 체험 완료 기록에 기여하고 자체 snapshot/진행을 덮어쓰지 않는다.
기존 format1에 대한 참여 인정 동작과 외부 제공자 검증 미연동503은 유지한다.

## 검증·공개 경계

fixture는 TEST ONLY이며 실제 취미 콘텐츠로 반입하지 않는다.
HTTP 권한·요청 오류·상태/단계/취미·미정비 거절·이어하기·반복 수행·동시 시작·rollback,
불변 snapshot·원본 단계 변경/삭제·독립 connection의 편집/시작 잠금 경쟁을 검증한다.
실제 V27→V28 무손실 이행과 다중 진행 중단·전체 DDL rollback, 현재 체험·나무 조회도 확인한다.
새 통합 테스트 컨텍스트가 누적되면 유휴 Hikari 연결이 테스트 DB 상한에 도달하므로,
AUTH_INTEGRATION_TEST 실행에만 캐시 최대6개를 적용한다. 각 풀의 동시 처리 용량·DB 상한·운영 설정은 변경하지 않는다.
[Spring 공식 캐시 설정](https://docs.spring.io/spring-framework/reference/testing/testcontext-framework/ctx-management/caching.html)에 따른
JVM 속성으로 오래된 컨텍스트와 연결을 닫으며 테스트나 assertion을 제거하지 않는다.
API-20의 기존 다중 IN_PROGRESS fixture는 새 제약과 맞는 단일 진행+종료 기록 사례로 전환하며,
과거 다중 진행 자체는 migration 거절 사례에서 별도로 검증한다.

API-26 도입 당시에는 시작만 다뤘으며 현재는 API-27~30·50이 #233/#235/#237/#239/#241로 구현·병합됐다.
별도 진행 취소 endpoint 대신 API-29 종료를 사용하되 스냅샷 없는 과거 진행은409_5로 별도 정비가 필요하다.
로컬 수명주기 검증과 실제 계정/앱 E2E·운영 공개는 구분한다.
API-26 PR #231 검증 당시 develop ace2ac1을 통합하고 APIv2의 API-26 계약과 대조했다.
열린 PR 확인 결과 V28 번호와 활동 시작 Controller/Service/Entity/Repository의 충돌은 없다.
과거 V18 설치 준비 PR #138은 build.gradle·FlywayMigrationTests.java가 겹치므로 재개 시 별도 통합 검토가 필요하다.
API-26 도입 PR은 관련17파일만 포함하고 workflow·운영 도구를 변경하지 않았다. 이는 당시 변경 범위 기록이다.
AWS·운영 설정·배포·실제 DB 읽기/쓰기·유료 모델 호출은 이번 로컬 개발에 포함하지 않는다.
