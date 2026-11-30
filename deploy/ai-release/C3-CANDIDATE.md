# C3용 호환 메타데이터 이미지 준비

Issue #360. C2가 활성화돼도 실제 GitHub→SSM→컨테이너 교체 증명은 별도다.
이 후보는 **기능/보안 패치가 아니다**. 현재 운영 코치의 파일시스템과 실행 설정을 유지하고
검토된 BE revision·원본 이미지·시험 목적 LABEL 3개만 추가해 실제 다른 이미지로 교체한다.
`IMAGE_UNCHANGED` 가드를 완화하지 않으며 합성/무변경 실행을 운영 배포 성공으로 표시하지 않는다.

## 고정 입력과 로컬 검증

원본 index는 `a1cd69e97e701ab33da1053783f1863c66256906fce221babcfbfe546a5541cc`,
운영 amd64 manifest는 `3637f822bd66a694aff85ffb3bc66bea18442639586c1a54b6a619c906da0972`,
config는 `c109aa353515259a1e8be4f2688a57da5bde3628b16bed37287adb13728b3a22`다.
containerd의 로컬 ID가 index일 수 있으므로 ECR amd64 digest로 추정하지 않는다.
AI revision은 `9364bface2638fb62c54edef6782ea58d5d73df9`를 유지한다.

깨끗하고 커밋된 저장소에서, 이미 고정 원본을 가진 로컬 Docker로 실행한다.

```sh
python3 deploy/ai-release/c3_metadata.py --output /absolute/path/outside-repo/new-c3-candidate
```

외부 통신 없는 Docker build에 FROM·LABEL만 사용한다. 새 디렉터리·전용 태그를 쓰고
원본 이미지·기존 기록을 덮어쓰지 않는다. 빌드 전후 기반 이미지의 동일성을 확인하며,
RootFS·플랫폼과 LABEL 외 **모든 Config**가 같아야 한다. 키·env·토큰·모델·색인·대화를
복사하거나 GPU에 접속하지 않는다. 이 검증은 실GPU 콜드 스타트를 대신하지 않는다.

출력 `candidate.json`은 **배포 manifest가 아니다**. 게시 전에는 `ecrDigest:null`,
`readyForDeployment:false`이고 실행할 수 있는 `image`·검사 승인·유효기간을 만들지 않는다.

## 후속 승인과 manifest

1. 별도 승인 후 이 **동일 로컬 이미지**를 기존 코치 저장소의 새 불변 태그로 게시한다.
   ECR index/amd64/config와 labels·RootFS를 재대조하고 해당 amd64의 독립 Basic scan을 받는다.
   현재 원본의 검사를 새 후보 검사로 재사용하지 않는다. 미검토 취약점/수정 정보는 중단 사유다.
2. 새 ECR digest·24시간 이내 검사·검토 finding/만료를 고정한
   `releases/<id>.json`을 별도 PR로 develop→main 승격한다.
   `previousImage`는 당시 실제 운영 digest, `sourceSha`는 AI 소스, `dataContract`는 C1에서
   고정한 `5ca3ac54d5a17ba1bed134fe58814dfe28812f4215c5c3a9823d6f3d4abee167`이어야 한다.
3. 팀원 사용 종료와 별도 운영 승인을 확인한 뒤 `AI approved image release`를 main에서 수동 실행한다.
   사용자가 `hobbytree-ai-production`을 승인한다. Backend Main Release 승인은 별개이며 누르지 않는다.
4. 코치 한 서비스만 교체하고 현재·새 대화, RO 모델/색인, 추천·준비물·DB·worker를 보존한다.
   실패하면 현재 원본 Compose/이미지로 복구하고 새 대화를 과거 백업으로 덮어쓰지 않는다.
   SSM 중단/취소는 journal과 command ID로 확인하며 맹목 재시도하지 않는다.

예상 중단은 기존 runner 계약상 4~15분, 복구 추가 약 11분이다. 실제 측정값은 실행 후 기록한다.
직접 STT·Haiku·상품 호출은 제외한다. 운영 재개 뒤 팀원 요청은 기존 provider 설정에 따른다.
모델/색인/DB 스키마·Secret·provider/모델 변경이나 나머지 API 자동 채택도 이번 범위에서 제외한다.
