# 준비물 설치 실패 경계

이 문서는 승인된 설치 패키지가 재사용하는 `install_safety.py`의 계약이다. 모듈 자체에는 운영 실행 진입점이 없다. 기존 이미지·데이터 계약과 배포 승인 절차를 바꾸지 않는다.

- ECR 응답의 검사·취약점 피드 시각만 timezone 포함 ISO 또는 유한 Unix epoch 초를 허용한다. 숫자 문자열·bool·비유한 수·범위 초과는 거부한다. 검토 승인 시각은 기존 ISO 계약을 유지하며, 검사/피드 24시간 제한도 동일하다.
- 각 시도는 배포 잠금 아래 새 디렉터리를 독점 생성한다. 생성에 성공한 실행만 최초 실패 기록을 쓸 수 있다. 같은 경로 재실행은 부모의 별도 `rejected-attempt-*.json`에 기록한다. 기존 실패 파일을 덮어쓰거나 지우지 않는다.
- `transact` 사용자는 데이터 불일치에 `PreservationError`를 던져야 한다. 이미지·설정을 복구해도 데이터 불일치는 `recovery_required`로 남는다. 자동으로 과거 DB를 덮어쓰지 않는다. 이후 시도는 운영자의 증거 확인·복구 확인 전까지 차단한다.
- SQLite 상태는 `sqlite_state_summary`로 조회·백업한다. integrity_check 반환값뿐 아니라 조회/backup의 SQLite 예외도 보존 미확인으로 분류하고 연결을 닫는다. 손상 파일을 수정하거나 기존 백업을 덮어쓰지 않는다. 단일 읽기 트랜잭션에서 타입별 원본 값, 숨은 rowid, 스키마 및 user_version 등의 메타데이터를 해시한다. SQL iterdump의 NUL 문자 절단을 사용하지 않는다. SQLite 3.37 이상의 table_list 메타데이터가 없거나 접근 불가능한 rowid/가상 테이블은 추정하지 않고 중단한다.
- 호출자는 `verify_preservation(required=...)`를 제공한다. 이미지 복구뿐 아니라 worker 재개 후에도 모든 baseline 존재와 값의 일치를 필수로 확인한다. baseline은 백업 파일 작성 전에 별도로 확보한다. 일반 startup/probe 오류여도 복구 후 대조가 실패하면 `recovery_required`로 남는다. 실패 직전 새 데이터는 보존한다.
- `before_switch`는 설정/API 변경 복구를 활성화하기 전에 수행한다. 동시 설정 변경은 `ConfigurationDriftError`로 남기며 저장된 이전 설정을 덮어쓰거나 worker를 재개하지 않는다. 호출자의 복구·worker 재개도 현재 파일이 원본 또는 이 시도의 후보인지 확인하고 다른 변경이 있으면 중단해야 한다. 운영 변경 도구는 같은 배포 잠금을 사용해야 한다.
- 백업은 운영 DB 안의 `docker exec pg_dump` 대신 별도 임시 클라이언트 컨테이너에서 실행한다. 이미지는 로컬에서 ID로 고정하며 pull하지 않는다. 현재 DB 네트워크 네임스페이스와 읽기 전용 비밀 파일만 사용한다. 명령 인자는 검토된 운영 패키지에서 제공하며 사용자 요청을 전달하지 않는다.
- DB 소유자만 읽을 수 있는 비밀 파일을 읽기 위해 root와 `DAC_READ_SEARCH`만 허용한다. 다른 capability는 제거하고 rootfs/secret mount는 읽기 전용으로 둔다. 이미지의 PostgreSQL UID와 호스트 파일 소유자 일치를 임의로 가정하지 않는다.
- 성공·실패·TimeoutError·KeyboardInterrupt 모두 임시 컨테이너의 소유 라벨을 확인해 제거하고 로컬 Docker 프로세스를 terminate/kill/wait한다. 컨테이너 생성 또는 제거 결과가 불명확하면 `BackupCleanupError`로 남기고 writer 재시작·이미지 복구를 자동 진행하지 않는다. Docker 조회 실패를 컨테이너 부재로 간주하지 않는다.
- 부분 백업은 진단용으로 보존한다. 정상 종료와 `pg_restore --list`, 데이터 보존 검증을 통과하기 전에는 복구용 백업으로 인정하지 않는다.
- 호출자는 SIGTERM/SIGALRM을 예외로 전달하고 충분한 외부 종료 유예 시간을 확보해야 한다. SIGKILL·호스트 장애는 finally 실행을 보장할 수 없으므로 남은 컨테이너·journal을 먼저 확인하고 임의 재시도를 금지한다.

## 검증

`test_install_safety.py`는 상태 전이·기록 불변성·클라이언트 회수·원격 제거 불확실성을 검사한다. `check_containers.py`는 격리 PostgreSQL에서 실제 백업/TOC 검증, 타임아웃, Linux SIGALRM 중단, 임시 컨테이너 제거와 DB 컨테이너 보존을 검증한다. 기존 CI가 이 검사를 실행한다. 운영 설치 패키지를 만들 때 동일 모듈을 포함하고 패키지 해시와 호출부의 `PreservationError` 분류를 별도로 확인한다.
