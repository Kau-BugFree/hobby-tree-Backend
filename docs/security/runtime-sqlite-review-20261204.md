# SQLite 런타임 보안 검토 — Issue #433

## 차단된 이미지와 수정판

2026-12-04 main `0469040549d7dc0e3b13dd5787d2d3c14110f9bb`의
[실행 47321979467](https://github.com/Kau-BugFree/hobby-tree-Backend/actions/runs/47321979467)은
검증한 이미지 `sha256:b60ed8ad4626815c585551a4a0ffc1a9e91b5dca56011fc87b07204d003cb8ec`를
ECR에 게시한 뒤 `UNREVIEWED_FINDINGS`로 중단됐다. Basic scan은 COMPLETE였고,
HIGH 6 / MEDIUM 10, **8개 CVE × 2개 패키지 표기 = 16개 finding**이다.
배포 단계는 실행되지 않았으며 기존 509e474/V36 서버와 Redis 컨테이너는 유지됐다.
기존 scan.json, 게시 명세 및 실패 실행은 보존한다.

Ubuntu [USN-9511-1](https://ubuntu.com/security/notices/USN-9511-1)(2026-12-03)은
아래 8개 CVE 모두에 대해 Jammy의 `libsqlite3-0`와 `sqlite3` 수정판을
**`3.37.2-2ubuntu0.10`**으로 명시한다. 실패 ECR 탐지 버전은 둘 다
`3.37.2-2ubuntu0.8`이다. 상위 SQLite 버전 문자열만으로 Ubuntu 백포트를 판단하지 않는다.

| CVE | ECR 건수·등급 | 취약 기능 / 백엔드 경로 대조 |
|---|---|---|
| CVE-2026-119371 | 2 MEDIUM | CTE 깊이 제한. 백엔드는 PostgreSQL JDBC를 사용하며 SQLite SQL 실행 경로를 찾지 못함. |
| CVE-2026-119372 | 2 MEDIUM | FTS3/4 snippet. 백엔드에서 SQLite FTS 호출 없음. |
| CVE-2026-119373 | 2 HIGH | FTS5 prefix query. 백엔드에서 SQLite FTS 호출 없음. |
| CVE-2026-119375 | 2 MEDIUM | WAL 페이지 초기화. 백엔드에서 SQLite DB/WAL 파일 열기 경로 없음. |
| CVE-2026-119376 | 2 MEDIUM | 연쇄 COLLATE 깊이 제한. 백엔드에 SQLite SQL 입력 경로 없음. |
| CVE-2026-119378 | 2 MEDIUM | R-Tree shadow table. 백엔드에서 SQLite R-Tree 호출 없음. |
| CVE-2026-119379 | 2 HIGH | Session Extension changeset. 백엔드에 changeset 적용 경로 없음. |
| CVE-2026-119586 | 2 HIGH | CLI .recover 출력의 명령 주입. 런타임에 CLI가 없고 백엔드 .recover 호출도 없음. |

등급은 ECR 관측값이며 호출 경로 미발견이 전체 입력에 대한 악용 불가능성 증명은 아니다.
AI 코치나 준비물 worker의 SQLite 사용 여부는 이 백엔드 이미지 판단과 별개다.

## 실제 설치 및 호출 경로

- Dockerfile 최종 단계는 고정 Temurin JRE Jammy에 Python 설정 검증기와 curl을 설치한다.
- `docker-entrypoint.sh` → `validate-ec2-config.py --runtime` → `java -jar`가 앱 시작 경로다.
  검증기는 PostgreSQL TLS·파일 권한·설정 형식을 검사하고 sqlite3를 import하지 않는다.
- `src`, `build.gradle`, 런타임 entrypoint/검증기에서 SQLite JDBC·Python SQLite·CLI 실행을 찾지 못했다.
  Java DB는 PostgreSQL이며 healthcheck는 loopback HTTP curl이다.
- Python 표준 라이브러리의 `_sqlite3`는 libsqlite3-0을 사용할 수 있으므로, 직접 호출이
  검색되지 않아도 설치 라이브러리는 패치한다. 실제 최종 이미지에서 패키지 상태와 연결 라이브러리를 확인한다.
- 로컬 실제 빌드에서 libsqlite3-0의 `.8` → `.10` 갱신을 확인했다. **sqlite3 CLI는 미설치**라
  `--only-upgrade`가 건너뛴다. ECR의 sqlite3 표기는 CLI 바이너리 설치의 증거가 아니다.
  ECR Basic 결과만으로 소스/바이너리 매핑의 내부 탐지 방식을 단정하지 않는다.

## 보완 및 검증 계약

1. 두 패키지를 APT `--only-upgrade` 목록에 넣는다. CLI를 새로 설치하지 않는다.
2. libsqlite3-0은 설치 상태와 `.10` 이상 전체 버전이 필수다. CLI는 미설치만 허용하고,
   존재하면 동일 버전 기준을 강제한다. config-files·조회 오류·이전 리비전은 거부한다.
3. 기존 18개 최소 버전은 유지한다. CLI 모형이 존재하는 정확한 최소 버전·후속 버전 성공,
   `.8` 양쪽/단일 잔존·`.9`·라이브러리 누락·미설정 실패를 Linux dpkg로 회귀 검증한다.
4. 로컬 linux/amd64 빌드와 네트워크 없는 런타임 검사 후, 기존 Docker CI의 PostgreSQL TLS·JPA·
   인증·Redis 실패/복구·버전별 배포 검증을 통과해야 한다. 테스트에는 운영 Secret을 사용하지 않는다.
5. ECR 예외는 추가하지 않는다. 로컬·CI 성공은 ECR 재검사 통과와 다르다.
   최종 main 동일 artifact 게시 후 최신 Basic scan이 COMPLETE이고 미검토 finding 0일 때만 배포한다.

## 배포 범위

이 수정은 백엔드 OS 패키지·가드·회귀 테스트·문서만 변경한다. SQL, AI 소스,
GPU, Secret 준비 실행기와 운영 설정은 변경하지 않는다. 후속 main 승격·동일 이미지 ECR 게시·검사·
배포는 별도 승인 범위다. 기존 실패 기록을 삭제하거나 기존 이미지 태그를 덮어쓰지 않는다.

팀원 제보의 설정 전달 누락은 별도 배포 선행 조건이다. 이미지 교체만으로
`/etc/hobbytree/ai.properties`가 런타임 Secret에 재복사되는 것은 아니다.
승인된 유지보수에서 원본·런타임·컨테이너 전달 값을 비공개로 대조하고 필요한 Secret 준비와
컨테이너 재생성·실패 복구를 묶어야 한다. healthy 상태의 자동 복구를 강제로 실패시키는 방법은 쓰지 않는다.
