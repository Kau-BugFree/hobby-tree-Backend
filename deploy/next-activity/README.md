# 다음 활동 추천기 최초 설치

GPU 호스트의 CPU에서 별도 Compose 프로젝트로 실행한다. 서비스는 상태를 보관하지 않는다. 읽기 전용 컨테이너와 전용 Bearer 토큰 파일만 필요하다.

## 현재 후보 검증

AI 원본 `279ea74`는 단계 1~6, 운영 백엔드는 0~5를 사용한다. 현재 후보의 내부 시험은 AI의 1~6을 사용한다. 아래 기본 시험은 AI에 0~5를 직접 보내는 진단이며 현재 0에서 HTTP 422가 발생한다. 두 체계가 같은 여섯 단계를 뜻하는지는 AI팀 확인 대기 중이다.

단계가 일대일로 대응한다고 확정하면 현재 이미지를 유지할 수 있다. 그 경우 백엔드 담당자는 내부 요청의 현재 단계와 후보 단계를 +1, 응답의 추천 단계를 -1로 변환하고 `stageId`는 보존하는 계약을 백엔드 경로에서 검증한다. AI 쪽 계약 자체가 변경되면 새 SHA를 build.sh와 CI checkout에 반영하고 해당 계약으로 검증한다. 앱 연결 전에는 어떤 방식을 선택해도 백엔드에서 0·5 양 끝과 허용 범위 밖을 확인한다.

```sh
bash deploy/next-activity/build.sh /path/to/hobby-tree-AI hobbytree/next-activity:candidate
bash deploy/next-activity/test.sh hobbytree/next-activity:candidate --upstream-one-based
# 0~5를 AI에 직접 전달하는 진단
bash deploy/next-activity/test.sh hobbytree/next-activity:candidate
```

설치 리허설은 로컬 Docker에서 `python3 deploy/next-activity/rehearse.py hobbytree/next-activity:candidate`로 실행한다. 전용 임시 프로젝트·합성 토큰·임의 루프백 포트로 실제 Compose를 사용한다. 잘못된 토큰 파일로 기동 실패와 프로젝트 정리를 확인한 뒤 정상 파일로 재설치해 health, 인증 거절과 분석·집계·추천을 확인한다.

## 설치 및 복구

기존 코치·추천·준비물 서비스가 실행 중인 상태에서 `free -m`의 available과 `docker stats --no-stream`을 확인한다. 기존 혼합 부하에서 관찰한 메모리 증가량을 감안해 새 서비스의 256 MiB 한도와 호스트 여유를 함께 확보할 수 있어야 한다. 부하 자료가 없거나 여유가 부족하면 기동을 보류하고 비공개 부하 시험에서 다시 측정한다.

1. 합의된 내부 계약을 통과한 동일 이미지를 전용 ECR에 게시한다. 보안 검사 결과를 검토하고 승인한 digest를 고정한다. 호스트 디스크가 pull·압축 해제 후에도 기존 배포기의 여유 공간 기준을 충족하는지 확인한다. 기존 서비스의 이미지·데이터를 정리할 필요가 있다면 별도 범위로 검토한다.
2. 전용 토큰을 준비한다. 컨테이너 UID 10001이 읽을 수 있게 호스트에서 파일의 소유권과 읽기 권한을 설정하고, 백엔드에 동일 값을 안전하게 전달한다. Compose에는 경로만 지정한다.
3. 호스트에서 `NEXT_ACTIVITY_IMAGE`를 승인된 `repository@sha256:...`로, `NEXT_ACTIVITY_TOKEN_FILE`을 절대 경로로 설정한다. 처음에는 기본 loopback 바인딩으로 검사한다. 백엔드 연결 시에는 백엔드 보안그룹만 TCP 8010 접근을 허용하고 `NEXT_ACTIVITY_BIND_IP`를 GPU 호스트의 사설 IPv4로 지정한다.
4. 이 디렉터리에서 `docker pull "$NEXT_ACTIVITY_IMAGE"` 후 `python3 check_install.py "$APPROVED_REPOSITORY" "$APPROVED_DIGEST"`를 실행한다. 두 인자는 검토한 게시 결과의 저장소 URI와 digest다. 검사가 통과하면 `docker compose -f compose.yml up -d --no-deps --wait --wait-timeout 60 next-activity`로 기동한다. 루프백 설치는 GPU 호스트에서 확인하고, 사설 바인딩 적용 후에는 백엔드에서도 `/healthz`·무인증 401·합성 입력을 검증한다. 모니터링 시 일기 원문이나 인증 헤더를 기록하지 않는다.
5. 최초 설치 실패 시 이 디렉터리에서 `docker compose -f compose.yml down`으로 새 프로젝트만 내리고 이 설치에서 추가한 네트워크 권한을 원복한다. 기존 서비스와 추후 백엔드 API 배포는 각각 독립적으로 유지한다.
