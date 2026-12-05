# 코치 Agent 가역 활성화

Issue #455·#461. 보안 패치 코치 이미지 `coach-main-279ea74-20261205-r2`를 이미지 전용 배포기로 먼저 설치한 뒤 Agent 설정 세 값만 바꾼다. 기존 이미지 전용 `runner.py`에 설정 변경을 주입하지 않는다. `agent_activation.py`는 별도 운영 전환 도구이며, 현재 이미지·Compose·policy·실행 컨테이너·Haiku health·5GiB·읽기 전용 모델/색인을 모두 확인한 후 실행한다.

## 사전 조건

- 최신 `main`의 이 도구와 `agent_config.py`, `contracts.py`, `runner.py`, `drain.py`를 검증된 동일 패키지로 GPU에 설치한다. 임의로 다른 버전의 모듈을 섞지 않는다.
- GPU의 `/etc/hobbytree/ai-release.json`은 기존 이미지 배포기가 사용하던 승인 policy다. `/var/lib/hobbytree-ai-release`는 root 전용이며 현재 진행 중인 배포가 없어야 한다.
- 실행 이미지는 이 도구에 고정된 digest `sha256:f3a87a9…c5bb`다. 이전 이미지 `sha256:14a83d0e…6d785`에선 실행하지 않는다. 다른 이미지이면 새 검토 없이 실행하지 않는다.
- 팀원 사용이 끝난 유지보수 시간에만 수행한다. 코치·STT는 약 4~15분 중단될 수 있다. 데이터 수집 worker, 추천기, Backend를 재시작하지 않는다.
- Agent가 켜진 뒤 질문마다 판단용 Haiku 호출이 추가될 수 있다. 이 도구는 `/health`만 검사하며 STT·Haiku·공급자 유료 요청은 만들지 않는다.

## 실행·복구

운영자 SSM Run Command에서 검증된 파일 경로를 지정해 root로 실행한다. 동일 ID 재사용은 차단한다.

```sh
python3 /opt/hobbytree-ai-release/agent_activation.py --id agent-20261205-01
```

도구는 코치 기존 Compose·policy를 `/var/lib/hobbytree-agent-activation/<id>/`에 root 전용으로 저장하고, 코치 신규 연결을 차단해 기존 요청 종료를 기다린다. 코치만 재생성한 후 3개 Agent 환경값, 해시가 고정된 새 Compose/runtime 계약, 기존 이미지·자산·peer 컨테이너와 health를 확인한다. 성공하면 차단을 해제한다.

이미지 전용 배포기와 같은 lock을 사용한다. 전환 중에는 기존 `/var/lib/hobbytree-ai-release/<id>/journal.json`에 미완료 표시를 두어 이미지 배포를 차단한다. 성공·복구 완료 후에는 그 디렉터리에 해소 표시를 남긴다. Agent 도구도 기존 이미지 배포 journal의 미해결 항목을 검사한다. 코치와 추천기가 Compose 파일을 공유하면 두 서비스의 Compose 계약을 함께 갱신하고, 추천기 실행 계약·이미지는 유지한다.

실패 시 원본 Compose·policy와 Agent 비활성 코치를 복원한다. 대화 SQLite·상품 DB·provider-state를 과거 백업으로 덮어쓰지 않는다. `recovery_required` 또는 중단 기록은 기존 journal을 보존하고 아래 별도 복구 명령으로 처리한다. 검증이 끝나기 전에는 ingress 차단을 임의로 지우지 않는다.
복구 도중 한쪽 journal의 해소 표시만 저장됐다면 같은 복구 명령을 다시 실행해 실제 코치 상태를 확인한 뒤 나머지 표시를 완료한다.
성공 기록만 남고 이미지 배포 배리어 해소가 완료되지 않았다면 복구 명령은 원본 설정과 코치로 되돌린다. 이 경우 Agent 활성화는 새 ID로 다시 시도한다.

```sh
python3 /opt/hobbytree-ai-release/agent_activation.py --id agent-20261205-01 --recover
```

이 도구는 기존 `ai-release.json`의 코치 `runtimeContract`와, 공유 Compose를 쓰는 코치·추천기의 `composeContract`를 함께 갱신한다. 나머지 정책과 이미지 승인 이력은 유지하여 이후 이미지 전용 배포기의 기준이 새 실제 runtime과 맞도록 한다. 실행 증거는 비공개 journal과 SSM command ID로 확인한다. 활성화 후 실제 앱 응답과 과금은 별도 운영 검증 범위다.
