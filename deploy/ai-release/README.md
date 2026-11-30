# AI API 이미지 승인형 배포 v1

Issue #329. **구현/격리 검증용이며 운영 설치·활성화는 별도 승인 대상**이다.
팀원이 기동한 GPU를 시작/정지하지 않는다. 이번 PR은 AWS 호출을 실행하지 않는다.

## 범위와 사용 순서

1. AI 소스와 BE 패치의 고정 SHA로 기존 `ai-gpu-small`, `ai-integration`, 추천 이미지 빌드 절차를 사용한다.
   격리 기능 테스트와 이미지 보안 검토를 마친 **기존 ECR 이미지 digest**를 입력으로 사용한다.
   v1은 이미지 빌드·게시 자동화를 새로 만들지 않는다. 모델/색인 교체·스키마 변경도 별도 작업이다.
2. `releases/<id>.json` 후보를 PR로 검토하고 develop → main으로 승격한다.
   sourceSha는 이미지의 `org.opencontainers.image.revision`과 동일한 **AI 소스 SHA**이다.
   BE 패치/빌드 증거는 후보 PR에 함께 링크한다. 이미지의 내용/출처는 리뷰로 검증해야 하며 라벨만으로 신뢰하지 않는다.
3. main의 **AI approved image release**를 수동 실행한다. `release_id`만 입력한다.
   자동 PR/Push 배포는 없다. 설정 플래그·main 제한·운영 Environment 승인을 모두 통과해야 한다.
4. 최신 24시간 이내 ECR BASIC 결과를 모든 심각도에 대해 대조한다. 신규 취약점/수정 버전 정보/만료 리뷰는 보류한다.
   host도 같은 검사와 현재 이미지·구성·마운트·자산 검사를 반복한다. GPU가 꺼져 있으면 중단한다.
5. 이전/신규 digest pull → 디스크 확인 → 해당 포트 신규 연결 차단 → 180초 대기 → 서비스 하나 교체 →
   health 및 구성·자산 검증 → 차단 해제. 다른 서비스와 DB는 `--no-deps`로 유지한다.
6. 실패하면 동일 원본 Compose와 이전 digest로 복구·검증 후 차단을 해제한다.
   실패한 호출은 GitHub에서도 실패로 표시한다. 복구 성공을 배포 성공으로 표시하지 않는다.

추천 `recommender`(:8000), 코치 `coach`(:8003, STT 포함), 준비물 `item-api`(:8001) 중 **한 서비스씩**이다.
전용 PostgreSQL, 수집 worker/sync, 모델·색인, SQLite 대화, Secret, provider 활성화/모델 변경은 제외한다.
API health만 호출하며 STT/Haiku/상품 API 유료 검증은 하지 않는다. 새 이미지의 시작 코드나 health가 외부 호출·자동
마이그레이션을 하지 않는지도 후보 리뷰·격리 테스트에서 반드시 확인한다.

## 후보 계약

```json
{
  "version": 1,
  "id": "coach-YYYYMMDD-01",
  "service": "coach",
  "image": "494915081306.dkr.ecr.ap-northeast-2.amazonaws.com/hobbytree/ai-coach@sha256:<64 hex>",
  "previousImage": "494915081306.dkr.ecr.ap-northeast-2.amazonaws.com/hobbytree/ai-coach@sha256:<64 hex>",
  "sourceSha": "<40 hex AI source commit>",
  "dataContract": "<64 hex approved compatibility contract>",
  "reviewedFindings": [],
  "reviewExpiresAt": "<UTC ISO timestamp, within seven days>"
}
```

`dataContract`는 호환성 문서의 SHA-256이다. 같은 DB/SQLite 스키마·색인 형식·임베딩 모델/차원·토크나이저·
코치 상태 포맷과 API 요청/응답 계약을 전후 이미지에서 검증하고 기록한다. 시작 시 schema/data 자동 변경을 금지한다.
호스트 승인 값과 다르면 중단하며, 새로운 데이터 규약을 승인 없이 자동 채택하지 않는다.
`reviewedFindings`는 `[CVE, package, version, severity]` 배열이며 정확한 image digest에 대한 공급자 영향 검토가 필요하다.
빈 배열은 잔존 취약점이 없을 때만 사용한다. 검사 결과를 그대로 allowlist로 변환하면 안 된다.

## 운영 설치 계획 — 이번에는 실행하지 않음

1. 변경 창에 대상 GPU·현재 컨테이너·프로젝트·systemd 시작 경로와 기존 자동 복구/시험 타이머를 조회한다.
   운영자/다른 도구가 동시에 compose/systemd를 바꾸지 않는 유지보수 창을 확보한다.
2. `/opt/hobbytree-ai-release/{runner,contracts,drain}.py`를 검증한 커밋으로 설치한다(root:root, 디렉터리0755/파일0644).
   `/var/lib/hobbytree-ai-release`는 root:root 0700으로 만든다. 심볼릭 링크나 다른 사용자 쓰기 권한을 허용하지 않는다.
3. `/etc/hobbytree/ai-release.json`을 root:root 0600, 처음 `enabled:false`로 준비한다. 아래 항목은 실제 조회로 고정한다.
   - `privateIp`, `minimumFreeBytes`(최소 2GiB; 이미지 pull에 필요한 추가 여유는 사전 계산)
   - `protectedFiles`: 모델·색인 원본 파일, 설정/Secret, systemd 파일 등의 절대 경로→SHA-256.
     **변경할 Compose 파일과 SQLite/PG의 가변 상태 파일은 제외**. 현재 자산 목록 전체를 포함한다.
     모델/색인 전용 디렉터리에 새 파일이 생기는 경우도 아래 `protectedTrees`로 검출한다.
   - `protectedTrees`: 모델·색인 전용 디렉터리의 전체 상대 파일명/내용 hash fingerprint.
   - `services`: 허용할 서비스 각각의 `compose`, `envFile`, `project`, `port`, `dataContract`,
     `initialImage`(최초 승인한 digest), `composeContract`(관리 대상 API 이미지만 제외한 resolved Compose),
     `runtimeContract`(실제 container inspect). DB·기타 서비스 이미지는 Compose 해시에 포함한다.
     이후 API 이미지는 성공 journal의 manifest와 previousImage 체인으로 추적하며, 임의 변경은 허용하지 않는다.
     같은 프로젝트의 코치→추천 순차 배포도 정책 파일을 매번 수정하지 않고 검증할 수 있다.
   - 운영 기록상 코치/추천은 `production-b2-263`, 준비물은 `items-deploy-20261127T110459Z`에 있다.
     **이 경로는 설치 전에 재확인**한다. env/Secret 값을 GitHub·콘솔 로그에 출력하지 않는다.
4. 코치 모델/색인 bind를 실제로 읽기 전용으로 보호하는지 확인한다. `/state` 내부 색인이 쓰기 가능하다면,
   별도 승인으로 readonly nested bind를 먼저 준비하고 GPU 검증 후 그 구성을 baseline으로 고정한다.
   모델/색인이 바뀌는 이미지, 동일 SQLite 포맷으로 되돌릴 수 없는 이미지는 v1 대상이 아니다.
5. SSM `HobbyTree-AIImageRelease`를 `ssm-document.json`으로 설치하고 **문서 숫자 버전**을 고정한다.
   SSM Agent >=3.3.2746.0의 ENV_VAR 지원 필요. 미지원 에이전트에서는 fail-closed하며 텍스트 치환으로 우회하지 않는다.
6. 별도 OIDC 역할은 이 저장소의 `environment:hobbytree-ai-production` subject와 `sts.amazonaws.com` audience만 신뢰한다.
   최소 권한: 고정 SSM document와 **GPU 1대**에 `ssm:SendCommand`, 명령 상태 조회, EC2 상태 조회,
   세 API ECR 저장소 검사 결과 조회. GPU 역할에는 세 저장소 다운로드/검사 조회 및 ECR 인증만 필요하다.
   이미지 Push, EC2 시작/정지, IAM/SG 변경, Secret 값 조회, S3/DB 쓰기 권한을 추가하지 않는다.
7. GitHub Environment `hobbytree-ai-production`을 **지정 운영자 필수 승인 + main만 배포**로 만든다.
   `HOBBYTREE_AI_RELEASE_ENABLED`는 **Repository variable**로 설정한다(최초 false).
   Environment 승인 이전 validate job에서도 읽어야 하므로 Environment variable로 두거나 동명 변수로 덮어쓰면 안 된다.
   Environment variables에는 `HOBBYTREE_AI_RELEASE_ROLE_ARN`, `HOBBYTREE_AI_RELEASE_INSTANCE_ID`,
   `HOBBYTREE_AI_RELEASE_DOCUMENT_VERSION`만 설정한다.
   역할 세션 최대시간 2시간 필요. Environment를 사전 생성하지 않으면 승인 없이 진행될 수 있으므로 실행기도 규칙 존재를 확인한다.
8. 비공개 GPU 실제 이미지 교체/실패 복구 시험은 별도 승인 후 진행한다. 통과한 뒤에만 host와 GitHub 플래그를 활성화한다.

## 실패·중단 복구

- 기록: `/var/lib/hobbytree-ai-release/<id>/`에 원본/후보 Compose(민감할 수 있으므로 root 전용), scan, journal 보존.
  GitHub artifact에는 **command ID와 release ID만** 보관한다.
- 실행기 flock + GitHub concurrency로 중복 실행을 차단한다. 같은 id 재사용은 금지한다.
- 검증 실패 시 이전 이미지만 복구한다. 기존·새 대화, 완료 기록, 상품 DB를 덮어쓰거나 볼륨 삭제/prune하지 않는다.
- 복구 실패는 `recovery_required`로 남기고 해당 포트 차단을 유지한다. 다른 서비스를 stop/down하지 않는다.
- SSM/GitHub 시간 초과·취소는 원격 성공/실패를 단정하지 않는다. command ID와 호스트 journal을 먼저 조회한다.
  SIGTERM은 복구를 시도하지만 SIGKILL/호스트 전원 단절은 자동 복구를 보장하지 않는다. **이 경우 추가 배포는 차단**된다.
  재부팅 시 iptables가 소실될 수 있으므로 운영자의 공개 차단 확인이 먼저 필요하다.
- 별도 복구 승인 후 동일 manifest를 `SSM_Manifest` 환경변수로 전달하여 설치된 `runner.py --recover`를 실행한다.
  원본 journal은 보존하고 새로운 recovery receipt를 남긴다. 성공할 때만 차단 해제한다. generic SSM shell 권한을 CI 역할에 주지 않는다.
  이미 복구된 요청이나 더 나중의 배포가 있는 요청은 재실행하지 못한다. 변경 전 중단은 현재 이전 이미지를 검증하기만 하며,
  변경 후 중단은 원본 Compose의 저장된 SHA-256을 먼저 확인한 뒤에만 차단/복구한다.
- 화이트리스트 외 설정 변경·데이터 손상 발견은 자동 해소하지 않는다. 서버를 임의 정지하거나 자산을 덮어쓰지 않는다.

## 검증 및 시간

ECR의 검사 완료 시각·취약점 데이터 갱신 시각은 timezone 포함 ISO 문자열과 AWS CLI wire 형식의
유한한 Unix epoch 초 숫자를 지원한다. bool·NaN·범위 초과·timezone 없는 문자열·미래·24시간 초과는
거절하며, 입력 원문은 변환 없이 보존한다. 만료는 두 검사 시각의 24시간 한계와 검토 만료 중 최솟값이다.
검토 manifest의 `reviewExpiresAt`과 호스트의 `observedAt`은 기존 ISO 문자열 계약을 유지한다.
계약 코드 변경은 운영 설치를 대신하지 않으며, 새 패키지 hash를 고정해 별도 설치 절차를 거쳐야 한다.

합성 시험의 메모리 제한은 정확히 128MiB다. 입력 `128m`, 정수 `134217728`, Compose가 저장한
바이트 문자열 `"134217728"`만 허용한다. 첫 교체 후의 렌더링 결과로 다음 교체와 명시적 복구를
재검증하며, 다른 제한 값·실수·bool을 변환해 허용하지 않는다.

`python3 -m unittest discover -s deploy/ai-release -p 'test_*.py' -v`는 무통신 실패 주입 시험이다.
실행기는 Amazon Linux 2023의 Python 3.9 표준 라이브러리만 사용하며 CI도 3.9로 검증한다.
`integration.py`는 **로컬 Docker 전용** 가짜 API와 신규 전용 볼륨을 사용해 실제 재생성/실패 복구/대화 보존을 확인한다.
`netns_probe.py`는 새로 분리한 로컬 네트워크 namespace에서만 실제 iptables 차단·해제를 확인한다.
방화벽 조회 오류/lock 실패를 규칙 부재로 간주하지 않으며, 규칙 제거 후 재조회가 성공해야 공개 재개를 인정한다.
호스트 GPU, 실모델·실색인/Secret, 유료 provider, 운영 DB는 접근하지 않는다.

설치 후 서비스 중단 예상은 **약 4~15분**(180초 drain + 콜드 스타트 최대600초, 실패 복구 추가 최대 약11분).
실제 GPU warmup/디스크에 따른 측정 전 추정이다. 실패 복구에는 재차 drain하는 3분이 추가될 수 있다.
이미지 다운로드/검사는 기존 서비스를 유지한 상태에서 진행한다.
리뷰/병합과 GPU 설치 승인 대기는 이 시간에 포함하지 않는다.

공식 근거: [SSM ENV_VAR](https://docs.aws.amazon.com/systems-manager/latest/userguide/documents-syntax-data-elements-parameters.html),
[GitHub 운영 승인](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/review-deployments).
