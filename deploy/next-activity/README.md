# 다음 활동 추천기 최초 설치

GPU 호스트의 CPU에서 별도 Compose 프로젝트로 실행한다. 서비스는 상태를 보관하지 않는다. 읽기 전용 컨테이너와 전용 Bearer 토큰 파일만 필요하다.

## 현재 후보 검증

AI 원본 `279ea74`는 단계 1~6, 운영 백엔드는 0~5를 사용한다. 이 후보의 CI 성공은 원본 기능 검증을 뜻한다. 실제 설치는 AI팀이 경계를 맞춘 소스 SHA로 빌드하고 아래 기본 시험이 통과한 뒤 진행한다. 새 SHA는 build.sh 및 CI checkout에 함께 반영하고 CI의 1-based 옵션을 제거한다.

```sh
bash deploy/next-activity/build.sh /path/to/hobby-tree-AI hobbytree/next-activity:candidate
bash deploy/next-activity/test.sh hobbytree/next-activity:candidate --upstream-one-based
# 운영 백엔드 호환 시험. 현재 후보는 첫 단계에서 HTTP 422로 실패한다.
bash deploy/next-activity/test.sh hobbytree/next-activity:candidate
```

## 설치 및 복구

기존 코치·추천·준비물 서비스가 실행 중인 상태에서 `free -m`의 available과 `docker stats --no-stream`을 확인한다. 기존 혼합 부하에서 관찰한 메모리 증가량을 감안해 새 서비스의 256 MiB 한도와 호스트 여유를 함께 확보할 수 있어야 한다. 부하 자료가 없거나 여유가 부족하면 기동을 보류하고 비공개 부하 시험에서 다시 측정한다.

1. 호환 시험을 통과한 동일 이미지를 전용 ECR에 게시한다. 보안 검사 결과를 검토하고 승인한 digest를 고정한다. 호스트 디스크가 pull·압축 해제 후에도 기존 배포기의 여유 공간 기준을 충족하는지 확인한다. 기존 서비스의 이미지·데이터를 정리할 필요가 있다면 별도 범위로 검토한다.
2. 전용 토큰을 준비한다. 컨테이너 UID 10001이 읽을 수 있게 호스트에서 파일의 소유권과 읽기 권한을 설정하고, 백엔드에 동일 값을 안전하게 전달한다. Compose에는 경로만 지정한다.
3. 호스트에서 `NEXT_ACTIVITY_IMAGE`를 승인된 `repository@sha256:...`로, `NEXT_ACTIVITY_TOKEN_FILE`을 절대 경로로 설정한다. 처음에는 기본 loopback 바인딩으로 검사한다. 백엔드 연결 시에는 백엔드 보안그룹만 TCP 8010 접근을 허용하고 `NEXT_ACTIVITY_BIND_IP`를 GPU 호스트의 사설 IPv4로 지정한다.
4. `docker pull "$NEXT_ACTIVITY_IMAGE"` 후 `docker compose -f compose.yml up -d --no-deps next-activity`를 실행한다. GPU 호스트와 백엔드에서 `/healthz`를 확인하고, 무인증 401과 합성 메모의 분석·집계·추천을 점검한다. 모니터링 시 일기 원문이나 인증 헤더를 기록하지 않는다.
5. 최초 설치 실패 시 이 디렉터리에서 `docker compose -f compose.yml down`으로 새 프로젝트만 내리고 이 설치에서 추가한 네트워크 권한을 원복한다. 기존 서비스와 추후 백엔드 API 배포는 각각 독립적으로 유지한다.
