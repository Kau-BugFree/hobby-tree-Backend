# 로컬 격리 부하 시험

Issue #464. 최신 checkout으로 만든 백엔드 JAR, 전용 PostgreSQL 17, Redis,
모의 AI와 Python 표준 라이브러리 부하 도구를 사용한다. 회원 20명, 나무 20개,
활동 12개와 필수 단계 36개가 합성 데이터다. `ddl-auto=validate`를 유지하며
저장소의 기존 마이그레이션을 버전순으로 빈 시험 DB에 적용한다.

## 준비와 짧은 검증

JDK 21, Python 3.12 이상, 로컬 Docker Compose가 필요하다. 저장소 루트에서 실행한다.
Windows는 `./gradlew` 대신 `./gradlew.bat`, `python3` 대신 설치된 Python을 사용한다.

```sh
bash ./gradlew bootJar spotlessCheck
python3 -m unittest discover -s scripts/load -p 'test_*.py' -v
python3 scripts/load/manage.py up
python3 scripts/load/manage.py smoke
```

`smoke`는 JWT와 Redis 세션을 가진 합성 회원으로 활동 목록·상세, 시작,
모든 단계 완료, 자연어 소감 저장, 동일 완료 재요청과 다음 추천을 실행한다.
최초 완료 결과와 재요청 결과가 같아야 하며, 분석 스케줄러가 실행된 뒤
분석 대기열이 비어야 통과한다. 최대 130초를 관찰한다. 소감·상품·추천은
`TEST ONLY` 합성 예시다. JWT 서명 키와 내부 토큰도 이 환경의 공개 fixture 값이다.

`manage.py`는 현재 Docker endpoint가 로컬 소켓인지 확인하고 Compose의 내부
네트워크·서비스 목록·외부 인증정보와 공개 포트 사용을 검사한다. 컨테이너의
포트는 호스트에 공개하지 않는다. 모든 시험 요청은 Compose 내부에서 실행된다.
이미지 다운로드와 로컬 빌드를 위해 최초 준비 단계에는 인터넷 연결이 필요하다.
컨테이너 실행 네트워크는 `internal: true`다. 서비스 주소 변경 옵션은 제공하지 않는다.

## 단계별 실행

각 단계의 응답 시간과 오류를 검토한 후 다음 명령을 실행한다.

```sh
# 한 명 기준 측정
python3 scripts/load/manage.py run --users 1 --seconds 300 --pause 3
# 사용자 수를 단계적으로 증가
python3 scripts/load/manage.py run --users 1 5 10 20 --seconds 300 --pause 3
# 준비물 상품 추천 경로. 사용자당 분당 20건 이내로 실행
python3 scripts/load/manage.py run --scenario items --users 1 5 10 20 --seconds 60 --pause 3.1
# 다음 활동 추천 경로
python3 scripts/load/manage.py run --scenario next --users 1 5 10 20 --seconds 60 --pause 3
# 혼합 활동 흐름을 20분 유지
python3 scripts/load/manage.py run --users 10 --seconds 1200 --pause 3
# 짧은 순간 부하 이후 회복
python3 scripts/load/manage.py run --users 20 --seconds 30 --pause 0
python3 scripts/load/manage.py run --users 1 --seconds 60 --pause 3
# AI 오류 중에도 완료·성장 보존 및 추천 폴백
python3 scripts/load/manage.py run --scenario failure --fault unavailable --users 2 --seconds 10
python3 scripts/load/manage.py run --scenario failure --fault timeout --users 2 --seconds 10
python3 scripts/load/manage.py verify
# 관찰 시간을 직접 지정할 때
python3 scripts/load/manage.py verify --wait-seconds 600
# 모의 STT 응답으로 실제 백엔드의 분당 10건 제한 확인
python3 scripts/load/manage.py speech
```

사용자별 나무를 분리하고 같은 사용자의 동시 작업은 하나로 제한한다.
완료한 활동을 다시 실행하면 새 활동 기록은 생기고 동일 활동의 성장 기여는
기존 정책에 따라 한 번만 인정된다. 모든 단계는 기존 정책대로 필수다.
시험은 요청 간 대기시간을 둔 closed-loop 방식이다. 결과의 실제 RPS도 함께 본다.
동시 사용자를 고정 RPS와 같은 수치로 해석하지 않는다.

예상 밖 HTTP 상태·잘못된 응답·완료 정합성 실패가 발생하면 해당 요청 흐름을
중단하고 새로운 요청을 끊는다. 이미 실행 중인 요청은 제한 시간 안에 마무리한다.
오류 이후 다음 사용자 단계로 진행하지 않는다. `failure`는 AI 오류를 주입하고
다음 추천의 `AI_UNAVAILABLE`와 완료 성공을 기대하며 종료 시 모의 AI를 정상화한다.
실행 강제 종료로 fault가 남았다면 `up`보다 `down` 후 `up`으로 재구성한다.

## 결과와 정리

`scripts/load/results/`에 실행별 JSON이 쌓인다. 경로별 p50·p95·p99·최댓값,
HTTP 상태 건수, 요청 수·RPS와 실패한 활동 흐름 수를 확인한다. HTTP 요청은
JSON 응답을 끝까지 읽는 시간을 포함한다. JWT와 소감 원문은 결과에 저장하지 않는다.

```sh
python3 scripts/load/manage.py stats
python3 scripts/load/manage.py verify
python3 scripts/load/manage.py down
```

`stats`는 이 Compose에 속한 컨테이너만 조회하고 CPU·메모리 스냅샷을 JSONL로
저장한다. 장시간 시험 중에는 별도 터미널에서 반복 실행해 수집한다.
`verify`는 완료 receipt·분석 예약·성장 mirror와 원장을 검사하고, 완료한
나무/활동 조합마다 성장 기여가 정확히 한 건 있는지도 확인한다. 기본 관찰 시간은
대기 건수, 실행당 50건/60초 간격과 다음 재시도 시각에서 계산한다. 관찰 시간이
끝나도 대기 중이면 `observation=PENDING`을 기록하고 종료 코드 2를 반환한다.
이는 관찰 미완료 상태다. 저장된 대기열·재시도 시각을 확인하고 `--wait-seconds`로
관찰 시간을 늘릴 수 있다. 정합성 오류는 종료 코드 1로 실패한다.
결과를 저장한 뒤 `down`하면 이 프로젝트의 시험 DB 볼륨을 정리한다.
호스트의 결과 JSON은 남는다. 시험 중 Docker 로그도 별도 파일로 보관할 수 있다.

이 구성의 측정 범위는 백엔드와 로컬 DB·Redis·모의 AI 연동이다. 운영 사양의
수용 인원, 실제 GPU 모델·색인 메모리, 실제 Haiku·Google STT 응답 시간은 후속 시험에서
측정한다. `speech`는 합성 무음 WAV를 생성해 순차 10건 성공과 11번째 429를 확인한다.
합성 회원 20번을 사용하며, 재실행 시 기존 1분 제한 창 만료를 기다려야 한다.
코치의 로컬 검색·Agent 동시 처리와 실제 음성 인식 품질은 후속 GPU 시험 범위다.
과부하 시험의 초기 성능 목표는 활동 API p95 2초, 추천 p95 5초, 예상 밖 오류 1% 미만이다.
로컬 기본 설정은 DB 512MiB·Redis 128MiB·백엔드 1GiB·JVM heap 512MiB·연결 풀 8개다.
운영과의 사양 차이를 측정 결과에 함께 기록한다.
