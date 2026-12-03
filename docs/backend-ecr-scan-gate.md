# 백엔드 ECR 검사 후 배포 규약 (#403)

## 실행 순서

Main Release의 기존 출처·이미지·보호 환경 검증을 유지한다.

1. 사용자의 GitHub `hobbytree-main-production` 환경 승인.
2. 봉인된 동일 linux/amd64 이미지를 게시하고 ECR manifest digest를 검증.
3. `backend-ecr-scan.py`로 **같은 digest**의 Basic scan 확인. 최신 완료 결과는 재사용하며, 결과가 없거나 오래된 경우에만 한 번 검사를 요청하고 최대 10분 대기.
4. 전체 결과의 모든 심각도에 대해 검토 여부 확인. 통과한 증거 보존.
5. `main-release.py deploy`가 초기 통과 기록과 게시 영수증을 대조하고, **SSM 호출 직전에 실제 ECR 결과를 다시 조회**. 이때 결과가 미완료·만료·변경되어 차단 조건에 해당하면 배포하지 않음. 재검사 요청이나 재대기는 하지 않음.
6. 통과한 동일 digest만 기존 SSM 배포 경로에 전달.

검사 실패 시 새 이미지는 ECR에 남을 수 있지만 운영 서버로 배포 명령이 전달되지 않는다. 기존 앱·DB·보호 설정을 변경하지 않는다. 검사 자체가 이미지를 게시하거나 서버를 기동하지 않는다.

## 차단 조건

- `COMPLETE` 외 상태(FAILED, ACTIVE/Enhanced, UNSUPPORTED_IMAGE, LIMIT_EXCEEDED 등), API/권한/통신 오류, 제한 시간 초과.
- 레지스트리·저장소·digest 불일치, 게시 영수증의 SHA/run/attempt/artifact/이미지 불일치.
- 검사 완료 시각 또는 취약점 DB 갱신 시각이 24시간 초과이거나 미래·누락·시간대 없음. 소수 초를 유지한다.
- 모든 심각도(CRITICAL/HIGH/MEDIUM/LOW/INFORMATIONAL/UNDEFINED)의 미검토 항목.
- 잘못된/누락된 결과·집계, 중복 항목, 패키지 식별 누락, 페이지 순환·20페이지 초과, 페이지 사이 검사 메타데이터 변경.
- 검토 예외가 만료·미래이거나 항목 전체 fingerprint가 달라짐. 패키지 버전·심각도·fix metadata·CVSS·설명 등이 달라져도 재검토 필요.
- 배포 직전 초기 통과 증거 없음 또는 정책 변경, 최신 검사 결과가 차단 조건에 해당함.

이미지별 Basic scan은 24시간에 한 번 제한되므로 최신 결과를 먼저 조회한다. 자동 검사와 수동 요청이 경합해 `LimitExceededException`이 발생해도 성공으로 취급하지 않는다. 원인을 확인하고 유효한 실제 결과가 생긴 뒤 새 실행에서 재검증한다. Basic scan은 OS 패키지 검사이며 애플리케이션 의존성 SCA 전체를 대신하지 않는다.

## 검토 예외

`deploy/main-release/ecr-security-review.json`은 **빈 예외 목록**으로 시작한다. 기존 AI 이미지 예외·과거 수동 판단을 자동 복사하지 않는다. 따라서 현재 백엔드 이미지에 취약점이 한 건이라도 있으면 별도 검토 전에는 차단된다.

추가 시 각각 다음 필드를 작성하고 일반 PR/리뷰로 검토한다:

| 필드 | 내용 |
|---|---|
| name, package, version, severity | ECR 항목의 정확한 식별값 |
| finding_sha256 | `finding_key()`가 전체 항목에서 계산한 SHA-256. attributes 순서만 정규화 |
| reviewed_at, expires_at | 시간대가 있는 시각, 유효기간 최대 7일 |
| reason | 수정 버전 및 실제 호출 경로·완화 근거, 잔여 위험 수용 이유 |
| evidence_url | 수정 버전·영향 분석을 검토할 수 있는 HTTPS 근거 |

검사 결과에 fix 정보가 없다고 '수정 없음'으로 판단하지 않는다. 공급자 권고와 실제 런타임 경로를 별도로 조사한다. wildcard·자동 승인·검사 결과를 자동으로 예외에 편입하는 경로는 없다.

## 증거와 재시도

`$RUNNER_TEMP/backend-ecr-scan/after-publish` 및 `before-deploy`에 호출별 stdout/stderr, 전체 scan.json, result.json을 기록한다. 폴더는 배타 생성하므로 기존 증거를 덮어쓰지 않는다. result.json은 실패 시에도 passed=false이며 안전한 오류 분류만 기록한다. 콘솔에 토큰이나 외부 응답 원문을 출력하지 않는다.

워크플로는 실패해도 게시 영수증과 검사 증거를 artifact로 보존한다. 검사 증거 보관은 14일이며, GitHub 업로드 자체 실패·job 강제 종료 시 업로드가 보장되지는 않는다. 검사 결과가 없을 때는 배포 성공으로 처리하지 않는다. 이미지 태그는 불변이므로 게시 후 실패한 작업을 무작정 재실행하지 말고 기존 게시 상태부터 확인한다.

## 필요한 운영 승인과 기존 실행

- 운영 publication 역할에 `ecr:StartImageScan`, `ecr:DescribeImageScanFindings`가 필요하다. 제안 정책은 `hobbytree/backend` ARN만 허용한다.
- 이번 변경은 **정책 제안 파일만 수정**한다. 운영 IAM 적용·ECR 게시·실제 검사·서버 변경은 별도 승인 범위다. 권한이 아직 없으면 안전하게 차단된다.
- 새 코드를 develop 병합 후 main으로 승격하고, 새 SHA에서 CI·이미지를 다시 검증해야 운영 실행에 적용된다.
- 이전 main `9de2255`의 승인 대기 실행 `47025416522`에는 이 코드가 소급 적용되지 않는다. 이 실행을 승인해 새 검사 조건을 우회하지 않는다.
- GitHub 승인·SSM 권한·기존 DB 전환/복구 규칙을 완화하지 않는다. 이번에는 Flyway·앱·AI 설정·GPU를 변경하지 않는다.

## 검증

`python3 -m unittest discover -s scripts/tests -p test_backend_ecr_scan.py -v`

합성 ECR 응답과 모의 AWS CLI/SSM만 사용한다. 실제 publisher가 생성한 영수증 형식과 검사 소비자 계약을 대조하고, 검사 차단 시 실제 `deploy()` 함수가 SSM 호출에 도달하지 않는지 확인한다. 이 테스트는 기존 Docker Validation/Main Release의 전체 Python 테스트에 자동 포함된다.

AWS 근거: [DescribeImageScanFindings](https://docs.aws.amazon.com/AmazonECR/latest/APIReference/API_DescribeImageScanFindings.html), [StartImageScan](https://docs.aws.amazon.com/AmazonECR/latest/APIReference/API_StartImageScan.html), [Basic scanning](https://docs.aws.amazon.com/AmazonECR/latest/userguide/image-scanning-basic.html).
