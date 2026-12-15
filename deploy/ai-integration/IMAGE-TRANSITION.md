# 준비물 API·워커 이미지 전환 계획 (#485)

이미 분당 10회인 수집 구성의 **검토용** 전환안과 복구안을 만든다.
기존 6→10 설치 패키지와 별개이며 이 도구는 파일만 읽고 새 계획 파일 하나만 쓴다.
컨테이너 실행, 이미지 게시, 정책·승인 원장 갱신, DB 변경은 수행하지 않는다.

## 실행

LF로 체크아웃한 백엔드 루트에서 Python 3.11 이상으로 실행한다.

```sh
python3 deploy/ai-integration/item_image_transition.py input.json plan.json --review-sha256 "$REVIEW_SHA256"
```

입력은 아래 필드를 담은 JSON 객체다. 독립적으로 검토한 review의
`contracts.fingerprint(review)` 값을 별도로 전달한다. SHA-256은 내용 일치만 검증한다.
검사 대상 파일에서 핀을 자동 생성해 승인으로 취급하지 않는다. 신뢰된 경로로 전달받은
증거만 사용하며 원본 환경변수, 자격 증명, Docker inspect 전문은 넣지 않는다.
필수 자료가 없거나 오래됐으면 계획 생성을 중단한다. 기존 출력 파일을 덮어쓰지 않는다.

| 필드 | 내용 |
|---|---|
| policy, records | 승인 정책과 createdNs·id가 포함된 릴리스 원장 목록. 완료 이력을 순서대로 검증한다. |
| compose, renderedCandidate | 현재 및 두 이미지 변경 후 별도 렌더링한 Compose JSON. collection과 sync 프로필을 모두 포함한다. |
| observedRuntime, stagedRuntime | 현재와 격리 시험에서 각각 contracts.runtime_contract로 산출한 item-api, item-worker별 해시. 동일 런타임 조건이어야 한다. |
| bundle | 후보 candidate.json. localObservations, providerStateRoundtrip, OCI 인덱스→linux/amd64 manifest 및 레이어 검증 기록을 포함한다. |
| trivy, metadata, ecr | 후보 인덱스의 Trivy 보고서와 DB metadata.json, 동일 amd64 manifest의 전체 ECR Basic 결과. |
| review | 아래 검토 객체. 테스트용 구성 예시는 test_item_image_transition.py의 sample 참고. |

review에는 다음 필드가 필요하다.

- manifest는 ai-release/contracts.py의 validate_manifest 형식이다. previousImage는 현재 승인된 API 실행 manifest, image는 새 ECR 실행 manifest다. sourceSha는 AI 잠금 파일의 revision, dataContract는 검토한 bundle에 대한 compatibility(bundle) 결과다.
- stateDir은 현재 provider-state 절대 경로다. runtime은 두 서비스의 검토된 런타임 해시 객체다.
- composeBefore와 composeAfter는 각 렌더의 compose_contract(config, 'item-api')다. 워커 이미지는 이 해시에 포함되므로 두 값이 달라야 한다.
- renderedBefore, policyHash, recordsHash, bundleHash, trivyHash, metadataHash는 각각 compose, policy, records, bundle, trivy, metadata에 contracts.fingerprint를 적용한 값이다.

## 검증 경계

기존 승인 기록의 digest는 출발점 확인에만 쓴다. 새 검토 만료일과 ECR 검사 결과는
별도로 검증한다. API·워커의 image 두 필드만 바꾼 결과가 별도 렌더와 일치해야 한다.
DB, item-sync, 볼륨, 서비스 토큰 참조, 네트워크, 10회 제한과 필터는 유지한다.
성공 결과는 REVIEW_ONLY이며 deploymentApproved는 항상 false다.
candidateOverlay와 rollbackOverlay를 각각 원래 Compose와 함께 격리 환경에서 다시 렌더링해 검토한다.
복구는 직전 두 이미지로 되돌리는 범위다. DB나 상태 파일을 백업으로 덮어쓰지 않는다.

이 도구는 실제 호스트 관측, OCI 원본 검증, 백업·복구 확인, 보안 및 운영 승인을 대체하지 않는다.
실제 전환 시점에 정책·원장·런타임 변경 여부와 독립 백업 상태, 수집 시간대와 활성 작업을 다시 확인한다.
