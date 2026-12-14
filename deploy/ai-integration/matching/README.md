# 백엔드 전용 준비물 매칭 보정 (#478)

AI 저장소는 수정하지 않는다. 이 디렉터리는 AI main
`7efac750b65c91d00dc51f044cff048afa5529c8`의 정확한 모듈을 검증하고,
이미지 빌드 입력에만 `matching_fix.py`와 합성 회귀 테스트를 적용한다.
기존 `item.Dockerfile`, source-lock, 승인 기록, Compose 및 자동 배포 경로는 유지한다.
이 후보는 명시적인 `item-matching.Dockerfile` 빌드에서만 사용한다.

## 수정 내용

- 비교 시 `+`, 괄호, 콜론의 문맥을 보존한다. 저장 query_key는 변경하지 않는다.
- `도마 사은품 증정`, `사은품: 도마`, `(도마) 증정`은 제외한다.
  `도마 + 사은품 증정`, `도마 (사은품 증정)`은 주상품 도마와 별도 혜택으로 허용한다.
  구분 기호가 있어도 `도마 + 증정`처럼 해당 상품의 증정을 명시하면 제외한다.
- 상품명 반복은 판매로 인정되는 출현이 하나 이상 있으면 허용한다.
- `피크`는 독립 토큰 또는 `기타피크` 합성어와 명시적 수량·세트 접미사로 판정한다.
  `기타피크10개`, `기타피크세트`는 기타 추천에서 제외하지만 피크 요청에서는 허용한다.
  `방수 피크닉 매트`는 매트 추천에 허용한다.
- 기존 스냅샷을 읽는 API와 새 스냅샷을 저장하는 worker가 같은 함수를 사용한다.
  필터 후 가격·totalCandidates·offset을 계산하며 후보가 없으면 기존 guide fallback을 따른다.

제목만으로 상품 의도를 완벽히 판정할 수는 없다. 위 규칙은 보수적인 문자열 정책이며
모든 유사 단어·부속품 분류를 재설계하지 않는다. `case`, `cover` 등의 기존 규칙은 유지한다.

## 검증과 빌드 (게시·배포 없음)

Linux 저장소 루트에서 실행한다. `AI_SOURCE`는 위 SHA로 고정한 읽기 전용 체크아웃이다.
`PREPARED_ITEMS`는 아직 존재하지 않는 출력 경로여야 한다.

```bash
PYTHONPATH=deploy/ai-integration python3 -m unittest discover -s deploy/ai-integration -p test_matching_source.py -v
python3 deploy/ai-integration/matching/prepare_matching_source.py "$AI_SOURCE/src/item-recommender" "$PREPARED_ITEMS"
docker build --build-context items="$PREPARED_ITEMS" -f deploy/ai-integration/item-matching.Dockerfile --target tests -t hobbytree/item-matching:tests .
docker build --build-context items="$PREPARED_ITEMS" -f deploy/ai-integration/item-matching.Dockerfile --target production -t hobbytree/item-matching:production .
docker build -f deploy/ai-integration/matching/postgres-test.Dockerfile -t hobbytree/item-matching:pg .
python3 deploy/ai-integration/matching/check_postgres.py --tests-image hobbytree/item-matching:tests --db-image hobbytree/item-matching:pg --source "$PREPARED_ITEMS"
```

내보내기 전 상류 56개 파일을 모두 SHA256으로 검증하며 원본을 변경하지 않는다.
새 출력에는 매칭 보정·회귀 테스트·`backend-matching.json` 출처 기록을 추가한다.
Docker 빌드가 보정 후 모든 파일의 해시와 목록을 다시 검증하고 미검토 파일을 거부한다.
테스트 실행으로 캐시가 생긴 디렉터리를 빌드 입력으로 재사용하지 말고 새 경로로 내보낸다.
upstream-lock은 원본 해시이며 기존 승인 source-lock과 별개다.

OCI revision은 상류 AI SHA, `io.hobbytree.matching-fix=backend-478-v1`은 보정 식별자다.
정확한 보정·회귀 파일 해시는 `/app/backend-matching.json`에 들어 있다.
배포 후보 식별에는 AI SHA 하나만 쓰지 말고 백엔드 커밋, 보정 해시와 이미지 digest를 함께 기록한다.

## 검증 범위와 남은 조건

회귀에는 순수 매칭, 모의 공급자 worker 저장, 기존 API 스냅샷의 가격·페이징·fallback,
PostgreSQL 동기화·경쟁 요청이 포함된다. 전용 internal 네트워크, 호스트 포트 없는 tmpfs DB와
합성 인증 설정만 사용하며 실제 상품 검색·운영 DB·Secret을 사용하지 않는다.
시험 자원은 고유 이름으로 만들고 그 실행에서 만든 DB·네트워크만 정리한다.
pg_cron 확장·스케줄 활성화를 검사하지만 장시간 운영 스케줄 관측을 대체하지 않는다.

DB SQL·상품/이미지 payload·토큰 주입·worker 한도/상태 디렉터리·수집 플래그는 변경하지 않는다.
기존 DB/state 경로를 유지하고 기존 상품을 다시 수집할 필요 없이 API가 읽을 때도 보정한다.
새 이미지의 보안 검사·데이터 계약 승인과 운영 전환은 별도 절차다.
이 PR에는 ECR 게시·운영 배포·자동 수집 활성화가 없다. Draft 해제와 Merge Commit은 사용자 담당이다.
