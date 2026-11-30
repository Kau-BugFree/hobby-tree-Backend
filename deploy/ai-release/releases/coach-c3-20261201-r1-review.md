# 코치 C3 manifest 검토 기록

Issue #362. **후보 준비이며 실제 C3 운영 배포는 아직 실행하지 않았다.**
`coach-c3-20261201-r1.json`은 main 승격·사용 종료 확인·별도 운영 승인 뒤에만 사용할 수 있다.
develop 병합이나 PR 생성은 AI 배포를 실행하지 않는다. C2 플래그는 이미 활성화돼 있으므로
main의 AI workflow 수동 실행과 `hobbytree-ai-production` 승인은 실제 운영 변경이다.

## 이미지 출처와 호환성

- 검토 head: `538b338b5dec38230f628e0cc32c986b177b5d17` (#361).
- develop Merge Commit: `e26daa7382a02c412b63742dea5831b012234d19`. 두 tree가 동일하다.
- 게시한 동일 후보: `coach-c3-538b338b5dec`.
- 실제 ECR amd64 manifest: `sha256:db467d830849fcc590e6b00406b48dc8535d65e32cb057342c79847599724e73`.
- 실제 config: `sha256:dfa1182cdbd0e7bccbe3d6eacd06e9957283a2b97a7fb465f2ef40412efd92c3`.
- 이전 운영 amd64: `sha256:3637f822bd66a694aff85ffb3bc66bea18442639586c1a54b6a619c906da0972`.

로컬 ID를 원격 digest로 추정하지 않고 실제 ECR manifest 본문 SHA-256과 config를 대조했다.
원본·신규 manifest의 모든 layer digest/size가 동일하다. 파일시스템과 LABEL 외 모든 image
Config, 실제 Docker runtime_contract도 동일하다. BE revision·원본 image·시험 목적 LABEL
3개만 추가했으며 기능/보안 패치로 표시하지 않는다. `sourceSha`는 기존 AI 소스를 유지한다.
C1의 dataContract·RO 모델/색인·RW 대화 DB 스키마와 경로·5GiB 설정·provider 설정은 유지한다.

## 독립 Basic scan과 제한된 finding 검토

ECR의 scanOnPush가 false이므로 새 digest에 `StartImageScan`을 1회 명시적으로 실행했다.
원본 검사로 대체하지 않았다. 2026-12-01 00:53 KST 결과는 **High/Critical 0, Medium 1**이다.

| 항목 | 검토 결과 |
| --- | --- |
| CVE | CVE-2026-91094 |
| 패키지/버전 | dpkg 1.22.22 |
| 심각도 | MEDIUM |
| 알려진 경로 | 악성 quilt 소스 패키지의 symlink와 실패한 patch 복원 처리 |
| 실제 후보 조건 | dpkg-source 실행 파일·Dpkg/Source 모듈·dpkg-dev가 없으며 UID 10001, capability 없음, no-new-privileges 적용 |
| 원본 검토와 비교 | 전체 finding 설명·URI·attributes 동일, fix metadata 없음 |

실제 후보를 통신 없는 컨테이너로 조사해 위 조건을 재확인했다. 이번 coach 검색/대화 실행은
Debian 소스 패키지를 압축 해제·빌드하는 경로가 아니며 읽기 전용 rootfs를 사용한다.
이 판단은 위 이미지와 기동 제약에만 적용한다. 패키지 수정 또는 취약점 0건을 주장하지 않는다.
ECR가 제공한 식별자: [CVE-2026-91094](https://nvd.nist.gov/vuln/detail/CVE-2026-91094).

검사 신선도 한계는 **2026-12-02 00:53:46 KST**, manifest의 검토 만료는
2026-12-02 00:53:50.893311 KST다. 따라서 실제 현재 사용 한계는 더 이른 검사 시각이다.
실행 직전에 exact digest·24시간 신선도·전체 finding 및 fix metadata를 다시 검증한다.
만료 시 검사/검토를 갱신하고 필요하면 별도 PR로 manifest를 갱신한다. 시각만 연장하거나
검토하지 않은 finding을 자동 추가하지 않는다. 새 finding·수정 정보·metadata 변경은 중단 사유다.

## 운영 실행 전 확인과 복구

1. 이번 AI-only 승격에는 BE #352/#356을 섞지 않는다. 고정 후보의 develop 출처를 확인한
   별도 main 승격을 준비한다. Backend Main Release 승인은 누르지 않는다.
2. 기존 GPU가 실행 중인지, 코치의 실제 이전 digest와 policy/runtime/Compose/dataContract,
   기존 journal·세션·모델·색인 보존 상태, 보안 검사 유효기간을 재확인한다. 임의 repin은 금지한다.
3. 팀원 사용 종료와 실제 운영 승인 후 main의 `AI approved image release`를
   `release_id=coach-c3-20261201-r1`로 실행하고 사용자가 AI Environment를 승인한다.
4. 코치 한 서비스만 교체한다. 예상 코치/STT 중단 4~15분, 실패 복구 추가 약 11분이다.
   추천·준비물 API/DB/worker는 재시작하지 않는다. GPU 기동·정지·추가 재부팅도 제외한다.
5. 실패하면 이전 Compose/이미지로 복구하되 기존·새 대화를 같은 RW DB에서 보존한다.
   과거 백업을 덮어쓰지 않는다. 복구 실패는 공개 차단과 기록을 유지하고 운영자에게 알린다.
   SSM 취소/시간 초과는 command ID와 private journal을 확인하며 맹목 재시도하지 않는다.

직접 STT·Haiku·상품 검증 호출과 provider/키/모델 변경은 승인 범위가 아니다. 이 manifest는
처음 실제 GitHub 경로를 증명하는 별도 운영 실행 전까지 배포 성공 증거로 사용할 수 없다.
