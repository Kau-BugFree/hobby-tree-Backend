# 명시적 collection 구성과 단일 운영 Compose

Issue #339. 구현/staging 전용이다. 이 문서의 명령은 설치·기동·설정 반영·C 활성화·공급자 호출을 수행하지 않는다.
실제 운영 적용은 검토·격리 테스트·CI·사용자 승인 후 별도다.

## 관측과 정책의 구분

기본 `compose.items.yml`은 API/worker/sync의 두 승인 플래그를 모두 false로 유지한다.
`compose.items.collection.yml`은 서버에서 관측한 아래 구성을 명시적으로 선택한다.

| 역할 | STORAGE | FILTERING | 상태 저장 | restart |
|---|---|---|---|---|
| item-api | true | false | catalog DB 사용 | unless-stopped |
| item-worker | true | true | 별도 provider-state RW bind | unless-stopped |
| item-sync | false | false | export RO bind | no |

worker는 collection profile이고 sync는 sync profile이다. API와 worker의 플래그를 같은 값으로 일괄 변경하지 않는다.
true는 공급자 저장/재사용/보관 기간의 허용 증빙이 아니다. 현재 구현 기본 보관 86400초도 허가를 입증하지 않는다.
원본 AI revision 9906ade의 worker는 Asia/Seoul 03:00 이상~05:00 미만을 요청 전에 확인한다.
이 PR은 그 코드·시간대·상품 수집 정책·기존 운영 worker를 변경하지 않는다.

## worker 전용 egress와 속도 제한

Issue #343. B0에서 확인된 실제 배치를 명시적 collection 계약으로 관리한다.
API는 `catalog + ingress`, worker만 `catalog + provider-egress`, sync/DB는 `catalog`만 사용한다.
catalog의 internal=true와 worker의 공개 포트 없음은 유지한다. 기본 false 파일에는 이 egress와
속도 제한을 추가하지 않는다.
세 네트워크 모두 같은 project의 고유 기본 이름을 유지하고 external/다른 driver를 허용하지 않는다.
catalog/ingress의 물리 이름을 egress 이름으로 바꿔 격리를 우회하는 구성도 차단한다.

provider-egress는 같은 Compose project의 기본 bridge이며 internal/external=false(생략 포함)다.
Compose가 추가하는 빈 ipam 필드는 허용하고, 임의 IPAM·외부 네트워크·driver/driver_opts 변경·
이름 alias·endpoint 옵션·다른 역할의 연결은 거절한다.
이 Docker network는 worker outbound 연결을 위한 것으로 공급자 도메인만 허용하는 방화벽이 아니다.
Secret 역할·구매 URL host 검증·03~05시 창 등 기존 AI 검증을 대체하지 않는다.

worker 환경변수 `ADPICK_RATE_LIMIT_PER_MINUTE`는 문자열 `10`으로 고정한다. 누락·다른 값과
API/sync/DB에 이 변수를 넣는 구성은 거절한다. API 이미지 교체 계약에도 worker 네트워크·rate 값이
포함되어 변경을 drift로 검출한다. 이번 변경은 새 worker 이미지와 limiter의 분당 10회 계약을 준비한다. 실제 적용은 별도 배포에서 검증한다.

기존 B0 source/원본 사본/실패 기록은 보존한다. 이번 코드 병합만으로 패키지를 재전송하거나
설치·서비스 재시작·B0/B/C 시험·상품/유료 호출을 하지 않는다. 병합 후 새 source로 패키지를 다시 고정하고
실제 구성과 렌더링을 재대조한 뒤 별도 운영 승인으로 재개한다.

## 기존 provider-state 경로의 영구 설정

로컬 검토용 env에는 기존 6개 항목과 아래 항목을 명시한다. 비밀정보는 env에 넣지 않고 기존 file Secret을 사용한다.

```dotenv
ITEM_PROVIDER_STATE_DIR=/approved/existing/provider-state
```

실제 확인된 기존 경로를 사용하고 새 빈 디렉터리로 바꾸지 않는다. tool은 provider-state 디렉터리가 없거나
심볼릭 링크를 거치는 경우 거절하며 생성하지 않는다. DB·export·Secret과 상태 경로가 겹쳐도 차단한다.
worker의 `/var/lib/item-provider-state/provider-state.sqlite3`는 quota/lease 등 변동 상태이므로
immutable tree hash에 포함하지 않는다. catalog DB·코치 세션과 각각 일관된 백업/복원이 필요하다.

## 로컬 staging

인증 정보 없는 로컬 env를 준비한다. 허용 항목은 ITEM_API_IMAGE/ITEM_DB_IMAGE/AI_PRIVATE_IP/
ITEM_DB_DIR/ITEM_SECRET_DIR/ITEM_EXPORT_DIR/ITEM_PROVIDER_STATE_DIR이다. 중복·다른 항목은 거절한다.
이미지는 검증한 immutable digest를 사용한다. 아래 출력은 owner-only 로컬 파일이다.

```sh
docker compose --env-file /review/runtime.env --profile collection --profile sync \
  -f deploy/ai-integration/compose.items.yml \
  -f deploy/ai-integration/compose.items.collection.yml config --format json > /review/rendered.json
python3 deploy/ai-integration/prepare_collection.py \
  --compose /review/rendered.json --env-file /review/runtime.env \
  --provider-state-dir /approved/existing/provider-state \
  --target-dir /opt/hobbytree-items-reviewed --output /review/new-staged \
  --reviewed-collection-config
```

`--reviewed-collection-config`는 명시적 기술 구성 선택이며 공급자 허용 또는 운영 설치 승인이 아니다.
출력은 새 디렉터리에만 만들며 기존 파일/부분 실패를 덮거나 지우지 않는다.
실제 Secret 파일 내용을 읽거나 출력하지 않고 경로만 일치시킨다. 모든 file mount는 create_host_path=false다.

출력:
- `compose.json`: absolute 경로와 고정 이미지로 렌더링된 단일 서비스 구성
- `runtime.env`: 누락 provider-state 변수를 보완한 file-Secret 참조용 env
- `hobbytree-items.service`: 같은 compose.json/env/project를 사용하는 미설치 systemd 후보
- 기본/collection 원본 두 파일과 SHA-256
- `policy-inputs.json`: item-api 정책 입력 **참고 조각**, 전체 정책이나 승인 manifest가 아님
- receipt: staging만 수행했고 기동/호출하지 않았다는 기록

systemd 후보는 DB/API/worker만 명시적으로 기동하고 sync는 자동 실행하지 않는다. 이미지는 build/pull하지 않는다.
systemd와 기존 runner는 모두 `target-dir/compose.json`을 사용한다. 서비스 시작 때 원본 YAML/env로
다시 렌더링하지 않는다. 자동배포 후 env의 초기 ITEM_API_IMAGE 값으로 이미지가 되돌아가는 일을 피한다.
원본 YAML 두 개는 생성 근거와 보호 대상이며, 재렌더링은 새 검토/변경 절차로만 진행한다.

## 계약 및 보호 기준

기존 `verify_compose.verify(config)`의 false 기본 검증은 유지한다. 명시적 collection 검증에서만
역할별 true/false, profile/restart, provider-state 경로·마운트·Secret 역할·자원/네트워크를 확인한다.
generated Compose의 image-only 계약은 기존 `compose_contract`를 재사용한다. API 이미지 변경은
허용 가능한 계약 형태이고, worker/DB 이미지·상태 경로·role 설정 변화는 계약 차이로 검출한다.

managed compose.json은 runner가 원자적으로 갱신하므로 그 **원문 해시를 protectedFiles에 넣지 않는다**.
넣으면 정상 이미지 교체도 ASSET_OR_CONFIG_DRIFT로 복구된다. 구성 계약으로 검증한다.
env·원본 YAML·systemd 후보는 원문 hash로 보호한다. systemd의 보호 경로는 실제 설치 위치인
`/etc/systemd/system/hobbytree-items.service`다. source 파일은 target-dir에 설치할 후보이며 아직 설치하지 않는다.

runtimeContract/dataContract는 null로 남는다. 실제 재생성 후 적합한 런타임과 데이터 호환성을 검증한 뒤
승인된 설치 절차에서만 확정해야 한다. 임의 hash로 채워 활성화하지 않는다. enabled=false 유지.
이 도구는 기존 코치·추천 정책을 합치거나 덮어쓰지 않는다. host policy 병합과 관련 hash 갱신도 운영 변경 범위다.

준비물 코드 교체 전에는 [데이터 호환성 계약](DATA-CONTRACT.md)의 고정 이미지 대조·합성 상태 왕복을
수행하고, `data_contract.verify_policy`로 null/미확정 계약을 **이미지 pull·백업·서비스 중지 전에**
차단한다. `candidate_policy`는 호환성 검증을 통과한 값의 메모리 내 제안만 생성하며 운영 정책을 쓰지 않는다.

collection 정책 후보는 `configProfiles:["*"]`로 모든 service 정의를 렌더링하도록 명시한다.
새 runner의 `render_config()`는 이 opt-in이 있는 item-api 정책에서만 전체 profile로 config를 읽고
교체 override를 렌더링한다. 기본/기존 정책은 기존 profile 선택을 유지한다. stop/up은 여전히 명시된
API 하나만 대상으로 하며 worker/sync를 자동 기동하지 않는다. 전체 정의가 snapshot/candidate에
보존되므로 API 교체 뒤 sync/worker 정의가 사라지지 않는다.
운영 설치에는 이 버전의 runner 업데이트와 정책 입력 검증도 필요하다. 기존 B 합성 시험의
고정 구형 runner를 자동 덮어쓰지 않는다. 이 PR을 병합하는 것만으로 GPU runner는 바뀌지 않는다.

## 적용·복구 준비

1. 실제 수집 유지/보관 범위와 provider 허용 미확인 상태를 사용자에게 보고하고 변경 범위를 확정한다.
2. 원본 Compose/env/unit/policy/journal·기존 이미지·catalog/provider-state DB의 일관된 백업을 보존한다.
3. staging 결과·Secret 경로·state 권한·단일 기동 경로·false/collection 검증 및 현재/복구 digest를 대조한다.
4. 별도 운영 승인 후 파일 설치·서비스 기동 경로 전환·필요한 API/worker 재생성·계약 병합을 진행한다.
   코치/모델/색인/세션은 변경 대상이 아니다.
5. 실패하면 원래 unit/Compose/env/이미지로 해당 서비스만 복구한다. 새 provider/catalog 데이터를
   과거 DB 사본으로 자동 덮어쓰지 않는다. 실패 기록을 보존하고 추가 변경을 멈춘다.

현재 자동배포는 item-api만 관리한다. API 코드 이미지를 교체해도 worker는 기존 이미지로 남는다.
API/worker 간 schema/동작 호환성이나 worker 코드 변경이 있으면 별도 worker 배포·복구 검증이 필요하다.
이 PR은 worker를 image-only runner의 관리 서비스에 자동 추가하지 않는다.

## 검증

Linux unittest: 플래그 기본 차단, 경로/Secret/privilege drift, provider-state 생성/침범 차단,
기존 파일 보존, 정책/unit 동일 경로, API/worker 이미지 계약 차이를 검사한다.
`collection_staging_probe.py`는 실제 Compose 파서로 기본 false 구성·변수 누락 실패·collection 렌더링·
단일 파일 재렌더링을 검사한다. 합성 state가 보존되며 컨테이너/worker/provider를 시작하지 않는다.
AI 기존 provider-mocked 회귀와 API/임시 PostgreSQL 통합 검증은 CI에서 계속 실행한다.
