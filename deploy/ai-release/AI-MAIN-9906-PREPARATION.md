# AI main 9906ade 준비물·Agent 배포 준비 (2026-12-04)

## 고정된 출처와 현재 운영

- AI `main`은 `9906ade78c5740f658d2333ef3d773c3d6d2675c`이다. PR #40의 준비물 상품 검색 분당 10회 코드가 포함된다. 이후 `develop`에만 있는 PR #39의 변경은 취미 추천기 테스트 JSON 인코딩 2파일이며 이 이미지 범위에 넣지 않는다.
- 운영 준비물 API·worker는 AI `cb21fa89` 이미지 `sha256:4547e2106173aa7f8db2798358df517e58fefb78a450eefc9a6b3df63e1e23cb`를 공유한다. worker의 실제 `ADPICK_RATE_LIMIT_PER_MINUTE`는 `6`이다. API는 storage=true/filtering=false, worker는 storage=true/filtering=true다.
- 코치는 이미지 `sha256:14a83d0e27d444467a4dd7c4fda5c5d5e0f967993c56beb64303e7b71ac6d785`로 healthy이며 Agent 설정이 없어서 비활성이다. LLM은 기존 `claude-haiku-5-5`, 메모리 한도는 5GiB다.

## 이 변경의 계약

- `source-lock.json`은 AI `main`의 Git blob 56개만 허용한다. Windows checkout의 CRLF 변환 바이트가 아닌 Git 원본 바이트를 해시로 사용한다.
- 새 준비물 API·worker 공통 이미지의 소스 revision을 `9906ade`로 고정하고, collection overlay의 worker 제한을 문자열 `10`으로 바꾼다. API·sync·DB에 같은 변수를 넣지 않는다. 03:00~05:00 수집 창, 공급자 연결, 저장 경로, 기존 토큰, 데이터와 DB 이미지는 그대로 둔다.
- 새 소스만으로 운영 이미지를 교체하지 않는다. 동일 이미지 빌드·합성 시험·ECR Basic scan 완료, 현재 소견과 검토 기준의 버전 일치, 미검토 취약점 0을 통과해야 한다. 새 이미지가 없으면 게시 단계부터 별도 승인 범위로 처리한다.
- 운영 설치 전 원래 Compose·policy·API/worker 이미지 digest와 catalog DB·provider-state를 백업한다. 새 API 200, 미인증 401, worker 제한 10과 정상 실행, peer 컨테이너 보존을 검증한다. 실패하면 원래 이미지·Compose·policy를 복원하되 새 catalog/provider 상태를 오래된 백업으로 덮어쓰지 않는다.

## Agent는 같은 유지보수 창의 별도 단계

- 기존 코치 이미지를 유지하고 `compose.agent.yml` 후보의 `COACH_AGENT_ENABLED=true`, 판단 30초, 전체 턴 60초만 활성화한다. 배포기는 기본적으로 이미지 교체만 허용하므로 보호된 Compose·policy를 단순 수정하지 않는다.
- 활성화 전 운영 Compose·policy 해시, 5GiB 한도, 모델·색인 읽기 전용 마운트, 대화 SQLite 상태, STT와 Haiku 모델을 고정한다. 새 설정과 기존 설정으로 되돌리는 도구를 격리 시험한 뒤 사용 중이 아닌 유지보수 창에서 실행한다.
- `agent_config.py`는 기존 resolved Compose와 이미지·모델 ID를 입력받아 세 환경변수만 다른 후보를 메모리에서 만들고, 원본과 후보의 완전 일치 관계를 검사한다. 파일 쓰기나 서비스 재시작 기능은 없다. 운영 적용 전 실제 Compose·policy의 보호 해시 갱신과 실패 복구 실행 경로를 별도로 검증한다.
- 실패 시 Agent를 끈 기존 코치 설정으로 돌아가며 최신 대화 상태는 유지한다. Agent는 질문마다 판단용 Haiku 호출을 추가할 수 있다. 실제 유료 검증·팀원 사용 비용 범위가 확인되기 전에는 유료 요청을 보내지 않는다.

## 검증 기록

- AI PR #40 테스트 2개 성공. 로컬 Linux 네트워크 차단 격리: collection 계약 19개, 배포 패키지 17개 통과.
- AI 원본 56개 Git blob 해시와 `prepare_source.py` export 일치. 운영 조회와 소스 다운로드에서 서비스 재시작·공급자·유료 호출 없음.
- 현재 단계는 코드 준비다. 새 이미지 게시, 운영 교체, Agent 활성화는 실행하지 않았다.
