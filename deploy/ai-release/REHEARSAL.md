# B 합성 이미지 교체·복구 시험

Issue #333. 구현·로컬 검증 전용이며 **ECR 게시, 설치, 서버 실행을 승인하지 않는다**.
이 도구는 자동배포 활성화 도구가 아니다. 실행 runner는 아래 고정 버전과 일치해야 한다.

## collection 병합 후 runner 설치 순서

Issue #341. #340 병합 3904ee48b7cc0d244e080500d13f8b3b6e714354의 runner를 고정한다.
runner.py SHA-256은 `afe91bb9f0e287713af0764ed6485d2f6673423c5a79904443db4144318ebde3`다.
contracts/drain 고정값은 유지한다. 기존 236da114 runner나 다른 파일은 `INSTALLED_RUNNER_DRIFT`로
거절한다. 해시 비교를 생략하거나 실제 설치본으로 고정값을 자동 갱신하지 않는다.

별도 운영 승인 후 기존 설치 파일·정책·journal·기동 구성을 보존하고 새 runner를 **비활성 상태로**
설치해야 이 버전의 B 도구를 실행할 수 있다. 이전 B 패키지와 새 runner를 섞어 쓰지 않는다.
collection 설치 후보의 env·단일 Compose·systemd 및 실제 runtime/data 계약 검증은
[COLLECTION.md](../ai-integration/COLLECTION.md)를 따른다. 후보의 null 계약을 임의 값으로 채우지 않는다.
준비물 API/worker를 재생성하려면 해당 중단도 별도 승인 범위에 포함한다. 이번 문서는 설치를 실행하지 않는다.

비활성 설치 후 현재 서비스별 계약을 새로 조회·검증하고 fresh scan이 전체 시험 창을 덮을 때만
B로 넘어간다. 준비물 API/worker/DB·provider-state를 B 합성 시험 대상으로 바꾸지 않는다.
설치 실패 시 원래 파일로 되돌리되 실패 기록과 새 provider/catalog/세션 데이터는 보존한다.
구형 runner로 복원했다면 새 B 도구를 실행하지 않는다. C 플래그는 호스트·GitHub 모두 false 유지한다.

## 로컬 준비

깨끗한 커밋에서 다음을 실행한다. 이미지에 실제 소스 SHA를 넣고 old/new/bad 세 이미지를
빌드한다. 원본 Python 이미지는 사전에 로컬에 있어야 한다. 빌드 시에는 Debian HTTPS 저장소에서
고정된 libzstd 수정 패키지를 받는다. 실행·통합 시험은 계속 network none이며 AWS·provider 호출은 없다.

```sh
python3 deploy/ai-release/rehearsal_images.py --output /absolute/new-output-directory
python3 deploy/ai-release/rehearsal_integration.py --images /absolute/new-output-directory/images.json
```

`images.json`에는 로컬 image ID와 Docker save 아카이브 SHA-256을 기록한다. **이 값은 ECR
manifest digest가 아니다.** 게시 후 정확한 manifest digest·24시간 이내 ECR 검사·CVE 검토를
별도로 고정해야 한다. 기존 ECR 검사 게이트를 생략하거나 빈 검토 목록으로 대체하지 않는다.
세 이미지의 런타임 기본값은 같고 파일 `/variant`만 달라 bad 이미지가 health 503을 반환한다.
실제 키·모델·세션은 포함하지 않는다. 이미지를 재빌드하면 다시 검사·승인해야 한다.

패키지·18건의 호출 경로 검토는 [REHEARSAL-SECURITY.md](REHEARSAL-SECURITY.md)를 따른다.
`ecr_scan_read.py --manifest <검토 manifest> --profile <조회 profile> --output <새 증거 폴더>`는
기존 Basic scan만 읽는다. 자식 AWS CLI의 UTF-8 인코딩을 고정하며 원본 stdout/stderr bytes와
전체 JSON을 보존한다. 기존 폴더를 재사용하지 않으며 미검토 취약점·다음 페이지·미완료·오래된
검사는 기존 scan_gate에서 실패한다. scan 시작, 게시, 검토 목록 자동 생성은 하지 않는다.
새 이미지가 생성되므로 이전 8ed09f9 이미지의 승인·검사 결과를 재사용하지 않는다.

## 기록 분리와 중단 복구

### 캡처된 사전점검의 로컬 대조

`rehearsal_readiness.py`는 AWS/Docker 명령을 호출하지 않는다. 설치·환경 변경·운영 승인 없이
아래 입력 파일만 읽어 설정 차이와 유지보수 창 안의 scan 만료를 확인한다.

```sh
python3 deploy/ai-release/rehearsal_readiness.py \
  --host-report /evidence/host-observation.json \
  --review-root /evidence/reviews --scan-root /evidence/scans \
  --output /evidence/new-readiness --window-minutes 90
```

호스트 입력은 `{"observedAt":"<SSM ExecutionEndDateTime>","observation":<읽기 전용 점검 JSON>}`이다.
관측은 10분 이내여야 한다. containers에는 coach/recommender/item-api/catalog-db 네 개와
running/health/sameAsBaseline이 필요하고, API 세 개는 runtimeContractMatches/composeContractMatches도
필요하다. 준비물 설정이 바뀌었으면 자동으로 새 기준을 받아들이지 않고 BLOCKED다.
기존 호스트 보고에 계약 비교가 없다면 누락된 입력으로 차단하며 true를 추정해서 채우지 않는다.

review-root에는 `{old,new,bad}-scan-review.json`, scan-root에는 각
`{old,new,bad}-scan-readonly/scan.json`이 있어야 한다. #336의 검증된 세 digest/source와
검토 목록만 허용하고 기존 scan_gate를 다시 실행한다. scan/취약점 데이터 갱신/검토 만료의
최솟값이 전체 유지보수 창보다 뒤여야 한다. 만료를 넘기는 시각 비교를 피하려고 창을 줄이지 않는다.

새 출력 폴더에 입력 SHA-256·BLOCKED 사유·준비가 필요한 파일만 기록한다. 기존 결과는
덮어쓰지 않고 원문 환경변수/키/예외 메시지는 출력하지 않는다. 잠금/시험 디렉터리 누락은
향후 승인된 설치의 준비 항목이며 도구가 생성하지 않는다.
종료 0/CAPTURED_INPUTS_VALID도 실행 승인/실시간 상태/실제 세션·모델·색인 검증을 뜻하지 않는다.
hostExecutionApproved 및 productionActivationApproved는 항상 false이며 상태 차단은 종료 2다.
입력 형식 오류는 INVALID_INPUT 결과를 남기고 비정상 종료한다.
호스트 상태·잠금/타이머 충돌·추가 디스크/메모리 필요량은 실행 직전 다시 확인해야 한다.

기존 계획의 정책/journal 이동 방식 대신 **private Linux mount namespace**를 사용한다.
호스트 `/etc/hobbytree/ai-release.json`은 disabled 그대로, 운영 journal도 원래 위치 그대로 둔다.
시험 자식 프로세스에서만 trial policy(읽기 전용)와 trial journal을 고정 경로에 bind mount한다.
namespace 종료 시 부모 경로는 자동으로 원래 모습이며 원본 복사·덮어쓰기·삭제가 없다.
trial journal은 `/var/lib/hobbytree-ai-rehearsal/<id>/journal`에 계속 남아 재진입 복구에 사용한다.

운영 `release.lock`을 실제로 잡고 namespace와 runner 자식에게 FD를 전달한다. 감독 프로세스만
종료돼도 살아 있는 자식의 잠금은 유지된다. 승인된 설치 단계에서 빈 release.lock이 없으면
미리 생성해야 한다. 도구는 이를 자동 생성하지 않고 누락 시 중단한다.
flock을 따르지 않는 수동 Compose/systemd 조작까지 잠그지는 못하므로 담당자 유지보수 합의는 필요하다.

호스트 실행 CLI는 명시적 `--approved-host-trial`을 요구하며 고정된 설치 runner만 호출한다.
--manifest 파일은 trial 디렉터리 아래에 있어야 한다. --recover는 같은 manifest와 기존 trial
journal을 재사용하며, 원래 실패 기록을 지우지 않는다. 이 플래그는 사용자의 운영 승인 자체를 대체하지 않는다.

검증 도구는 coach 하나, `ht-ai-rehearsal-<id>` 프로젝트, 128MiB, network none, rootfs readonly,
cap_drop ALL, no-new-privileges, trial 하위 bind 세 개만 허용한다. 실제 모델 경로·키/env·소켓·포트
공개·host network·추가 서비스는 거절한다. `/models`, `/state/index`는 readonly이고 `/state`는 writable이다.
시험 컨테이너에 들어갈 데이터는 모두 합성 데이터다. 실제 색인 RO 호환성은 별도 B1 시험이다.

## GPU B 시험 승인 시 남은 절차

1. 게시 승인: 세 이미지 아카이브 해시를 확인하고 기존 코치 ECR 저장소의 전용 시험 태그로만 게시한다.
   정확한 이미지 digest와 독립 보안 검사를 고정한다. 운영 태그 변경은 금지한다.
2. B 승인: trial 패키지 설치·별도 상태/계약 생성·필요 시 빈 release.lock 준비, 코치 유지보수 창,
   색인 RO 호환성 확인 및 동일 이미지 재생성, 합성 시험용 정책 생성, 명시적 실패·복구 실행.
3. 기존 고정 SSM 문서는 runner 직접 실행용이다. namespace 도구를 호출하는 이번 B는 승인된
   관리 SSM 경로가 필요하며, 기존 문서/OIDC/워크플로를 시험 목적으로 임의 수정하지 않는다.
4. network none으로 합성 HTTP 응답의 외부 노출은 차단된다. 그러나 runner의 drain은 **호스트
   네트워크의 8003 차단 규칙**을 조작한다. mount namespace가 네트워크까지 격리하지 않는다.
   따라서 팀원 사용 중 실행하지 않으며 운영 코치에 대한 별도 유지보수 차단은 계속 필요하다.
5. rootfs·모델·색인 readonly, 합성 대화 보존, 성공/rolled_back journal, 실제 운영 자료 불변을 확인한다.
   시험 후 원래 코치를 복원하고 임시 차단은 검증 후 제거한다. GPU 자체는 켜진 상태를 유지한다.
6. 자동 rollback 실패 시 journal은 마지막 기록 상태로 남는다. open 이후 차단 재설정까지 실패하면
   실행기의 차단이 없을 수 있으므로 운영자는 실제 차단 상태를 확인하고, 없으면 별도 유지보수 차단을
   설정한다. 살아 있는 worker가 잠금을 해제했는지 확인한 뒤 namespace 재진입 --recover를 실행하고
   원래 코치 정상성까지 확인한다. 단순 namespace 종료가 Docker·방화벽까지 자동 복구한다는 뜻은 아니다.

정상 단일 교체는 약 4~15분 예상. 실제 색인 RO 시험+교체+고의 실패+운영 복원에는 코치·STT
60~90분 유지보수 창을 확보한다(미실측). 추천·준비물·DB의 교체, GPU 재부팅/정지,
운영 자동배포 플래그 활성화, 유료 호출은 제외한다.

## 검증의 한계

- unit tests: 입력 경계·상태 머신 검증. /tmp fixture의 소유권 검사는 mock이며 아래 probe가 보완한다.
- namespace probe: 새 로컬 컨테이너 안의 가짜 운영 파일에 실제 mount/SIGKILL/잠금 검증.
  실제 호스트 `/etc`, `/var`를 컨테이너에 마운트하지 않는다.
- Compose integration: 실제 Docker 이미지 교체·unhealthy 복구·readonly·새 합성 대화 보존.
  ECR와 방화벽은 대체하고 health 대기만 8초로 단축한다. GPU 시험은 기존 600초 대기를 유지한다.
- 실제 AWS IAM/SSM/ECR/OIDC, GPU 자원, 운영 이미지의 RO 호환성은 로컬 결과로 통과 판정하지 않는다.
