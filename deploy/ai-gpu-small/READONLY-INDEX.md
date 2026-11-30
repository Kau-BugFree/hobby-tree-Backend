# GPU 이미지의 읽기 전용 색인 계약

Issue #347. B1에서 고정 AI의 retrieval.py connect가 `PRAGMA journal_mode=WAL`을 실행하며
읽기 전용 마운트에서 기동 실패했다. 이 보완은 GPU 이미지의 고정 export 사본만 변경한다.
AI 원본 저장소·CPU용 builder·기존 모델/색인 파일·세션 DB 스키마·Haiku/STT 설정은 변경하지 않는다.

- 기존 `retrieval.sqlite`를 URI `mode=ro&immutable=1`과 query_only로 연다. 새 DB·디렉터리를 만들지 않는다.
- immutable은 동시 변경이 없는 배포 자산 전용이다. 실행 전 모델/색인 manifest·hash를 검증하고
  모델과 색인을 각각 readonly bind로 연결해야 한다. 실행 중 색인 변경·재생성은 허용하지 않는다.
- immutable이 WAL에만 남은 최신 행을 무시하지 않도록 `-wal`·`-shm`·`-journal`이 하나라도 있으면
  빈 파일·symlink도 거절한다. 자동 checkpoint·삭제·journal_mode 변경을 하지 않는다.
  필요한 경우 별도 오프라인 발행 절차로 일관된 색인을 준비하고 버전·hash를 재검토해야 한다.
- 기존 tables·FTS5·columns·indexes만 검증한다. CREATE/repair는 수행하지 않는다.
- GPU 이미지의 lexical/dense/recipe 공개 builder는 명시적으로 거절한다. 자료·manifest가 누락되거나
  오래되면 원본을 재생성하지 않는다. GPU factory의 기존 모델·범위·fingerprint 검증도 유지한다.
- recipes corpus/ID는 기존 rowid 직접 순서와 NOT INDEXED를 유지한다. 모델 지문 계산과 knowledge
  CRLF 보정도 유지한다. build 시 원본 source manifest/hash와 adapter 입력을 검증하고 before/after
  digest를 `/service/gpu-index-adaptation.json`에 기록한다.
- 세션은 기존 app.store의 별도 쓰기 가능한 `/state/coach.sqlite`를 사용한다. 색인 reader를 세션에
  재사용하지 않으며 source bytes도 변경하지 않는다.

검증은 체크포인트된 WAL-mode DB의 readonly bind 기동·세 범위 검색·도구 UDF·합성 2턴 세션
재열기·원본 hash/sidecar 불변, 잘못된 schema/경로·미반영 WAL 거절, 기존 544,888행 회귀를 포함한다.
검색 모델은 probe에서 결정적 대체물을 사용하므로 실제 GPU 검색·성능·운영 전환 검증을 대신하지 않는다.
ECR 게시·GPU B 재시험·운영 적용·유료 호출은 별도 승인 대상이다.

SQLite 근거: [URI immutable 계약](https://www.sqlite.org/uri.html),
[읽기 전용 WAL DB 조건](https://www.sqlite.org/wal.html#read_only_databases).
