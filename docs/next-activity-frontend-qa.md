# 다음 활동 추천: 프론트·QA 연동 계약

2026-12-04, develop `5299ab11`의 다음 활동 추천 구현과 #425의 서비스 ACTIVE 검사 보완 기준이다. 코드·격리 검증 계약이며, 이 문서 추가로 운영 적용이나 실제 앱 E2E가 완료되는 것은 아니다. 온보딩 취미 추천(:8000), 준비물 상품 추천(:8001), 코치(:8003)와 구분한다.

## 앱 호출 순서

1. 진행 저장 응답의 최신 version과 완료 조건을 확인한다. 모든 필수 실행 단계를 달성해야 COMPLETED로 완료할 수 있다.
2. `PATCH /api/v1/activity-records/{recordId}/complete`에 expectedVersion·status·feedback/notDoneReason을 보낸다. [기존 완료 계약](activity-record-completion.md)을 유지한다. `feedback.memo`가 자연어 활동 소감이다.
3. 완료 성공 후 `GET /api/v1/user-hobbies/{userHobbyId}/next-activities`로 다음 후보를 조회한다. recordId·hobbyId 대신 **본인의 나무 userHobbyId**를 사용한다.
4. 코치의 “완료했어” 응답만으로 활동 완료·성장 성공을 표시하지 않는다. 완료·성장의 기준은 API-29의 성공 응답이다.

프론트는 기존 백엔드 API Base URL과 `Authorization: Bearer <사용자 JWT>`를 사용한다. AI 사설 주소나 AI service-token을 프론트에 넣지 않는다. `/internal/v2/next-activities/rank`는 BE→AI 내부 호출이며 앱 endpoint가 아니다.

## 조회 응답

HTTP 200, `code=NEXTACTIVITY200_1`, `Cache-Control: no-store`. 기존 ApiResponse의 result에 다음 필드가 들어간다.

| 필드 | 형식·의미 |
| --- | --- |
| treeStatus | 나무 상태 ACTIVE / PAUSED / ENDED |
| status | 아래 5가지 분기 중 하나 |
| recommended | 추천 후보 배열, 최대 2개 |
| resume | 이어할 활동 객체 또는 null |
| selfGuided | 직접 선택 가능한 후보 배열 |

후보 객체는 `activityId`, `stageId`, `stageNumber`, `title`, `durationMinutes`다. stageNumber는 앱 기준 **0~5**, durationMinutes는 null 가능이다. 이 객체에는 recordId가 없다. 이어하기는 기존 활동 시작·이어하기 API 계약을 사용한다. AI 내부 단계 변환을 프론트에서 다시 +1/-1 하지 않는다.

| status | 표시·동작 |
| --- | --- |
| RECOMMENDED | recommended를 추천 카드로, selfGuided를 직접 선택 목록으로 표시 |
| RESUME | resume를 이어하기로 표시. 신규 추천/AI 호출보다 진행 중 활동을 우선 |
| NO_CANDIDATES | 추천 없음 표시. selfGuided가 남아 있으면 직접 선택 제공; 반드시 빈 배열이라고 가정하지 않음 |
| AI_UNAVAILABLE | 완료 성공은 유지하고 selfGuided로 직접 선택 제공. 200이어도 AI 추천 성공으로 표시하지 않음 |
| INACTIVE | PAUSED/ENDED 나무에는 추천·이어하기 목록을 표시하지 않음 |

정상 AI 응답의 후보 ID는 BE가 보낸 후보 집합에 있어야 한다. 중복은 제거 후 최대 2개로 제한한다. null 목록·null ID·후보 밖 ID는 AI_UNAVAILABLE로 전환한다. 추천 카드는 AI가 임의 생성한 ID 대신 실제 앱 활동 ID를 사용한다.

## 인증·오류 경계

ACTIVE 회원과 본인 나무만 조회한다. #425는 공통 JWT 필터 외에 서비스 진입 시에도 다음 검사를 적용한다. HTTP 인증 필터가 먼저 거절하면 필터의 기존 검증 순서가 우선한다.

| 서비스 진입 시 회원 상태 | 오류 |
| --- | --- |
| 온보딩 미완료 | 403 AUTH403_2 |
| 정지 | 403 AUTH403_1 |
| 탈퇴 | 403 AUTH403_3 |
| 익명화·알 수 없는 상태·없는 회원·principal 없음 | 401 AUTH401_2 |
| ACTIVE이나 본인 나무가 없음 | 404 TREE404_1 |

거절된 회원은 나무·활동 기록·분석 결과 조회 및 AI 호출에 진입하지 않는다. 서비스 진입 후 계정 상태 변경까지 잠그거나 진행 중 외부 요청을 취소하는 기능은 아니다. 이 보완에 스키마·토큰·AI 설정 변경은 없다.

## 자연어 피드백과 추천 반영 시점

- 최초 COMPLETED/PARTIAL/NOT_DONE 종료 시 분석을 예약한다. 완료·성장·완료 응답 저장과 같은 트랜잭션이며, 같은 완료 응답 재요청은 분석을 중복 예약하지 않는다.
- 별도 스케줄러가 fixedDelay 60초로 분석 대상을 처리한다. 처리 시간·재시도 때문에 “완료 후 60초 안에 반드시 반영”을 보장하지 않는다.
- 다음 추천 프로필은 종료된 미삭제 기록 중 ANALYZED 결과만 사용한다. 방금 쓴 소감이 아직 반영되지 않아도 완료 실패가 아니다.
- 분석 선점·재시도·삭제 결과 폐기는 [삭제 계약](next-activity-feedback-deletion.md)을 따른다. 기존 기록·스냅샷·성장 이력은 보존한다.
- 다음 추천 GET도 내부 AI 요청을 수행할 수 있다. 자동 polling으로 분석 완료를 추정하거나, 운영 GET을 “외부 호출 없는 읽기 전용 검증”으로 취급하지 않는다.

## 격리 QA 체크리스트

모의 AI·합성 데이터·격리 PostgreSQL/Redis에서 실행한다. 운영 계정/원문/서비스 토큰은 사용하지 않는다. 실제 앱 검증과 유료 호출이 필요한 시험은 별도로 범위를 확정한다.

| 사례 | 기대 결과 | 기존/추가 자동 검증 |
| --- | --- | --- |
| 비활성 회원이 서비스를 직접 호출 | 상태별 인증 오류, 나무·기록·AI 호출 0 | NextActivityAccessTests |
| ACTIVE·다른 사람 나무 | TREE404_1, 소유권 범위 유지 | NextActivityAccessTests / NextActivityControllerIntegrationTests |
| 진행 중 활동 존재 | RESUME, AI 미호출 | NextActivityControllerIntegrationTests |
| PAUSED 또는 후보 없음 | INACTIVE 또는 NO_CANDIDATES, AI 미호출 | NextActivityControllerIntegrationTests |
| AI 연결 실패·null 후보 목록 | AI_UNAVAILABLE와 selfGuided, 완료 내역 유지 | NextActivityControllerIntegrationTests |
| 후보 밖 ID | AI_UNAVAILABLE와 selfGuided | 서비스 코드 검증, 이 사례의 개별 자동 테스트는 미확인 |
| 정상 순위·중복 ID | 추천 최대 2개·중복 제거, 나머지 직접 선택 | NextActivityControllerIntegrationTests |
| 분석 중 기록 삭제·동시 실행 | 결과·재시도 폐기, 유효 선점 하나만 실행 | NextActivityFeedbackAnalysisServiceIntegrationTests |

자동 검증을 프론트 실제 수신·화면 검증 완료로 표시하지 않는다. 팀원은 요청 시각(KST), 앱 빌드, 경로, HTTP 상태·code·result.status와 요청 ID(있는 경우)를 공유한다. JWT·서비스 토큰·사용자 자연어 원문은 단톡방 오류 자료에 포함하지 않는다.

## 코드 근거

- `src/main/java/com/hobbytree/hobbytree/domain/nextactivity/controller/NextActivityController.java`
- `src/main/java/com/hobbytree/hobbytree/domain/nextactivity/service/NextActivityRecommendationService.java`
- `src/main/java/com/hobbytree/hobbytree/domain/nextactivity/dto/NextActivitiesResponse.java`
- `src/main/java/com/hobbytree/hobbytree/domain/nextactivity/service/NextActivityFeedbackAnalysisScheduler.java`
- `src/main/java/com/hobbytree/hobbytree/domain/activity/service/ActivityRecordCompletionService.java`
