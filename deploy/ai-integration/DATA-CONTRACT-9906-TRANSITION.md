# 준비물 9906ade 데이터 계약 이전 준비 — Issue #446

## 고정된 이전 상태와 후보

- 2026-12-05 01:58 KST GPU 정책 읽기 전용 조회에서 item-api의 현재
  `dataContract=dfcf8da6cddf6cb6b38df5a9c2531a56ee403677dd52d5ed7d23305418f57ffd`,
  `enabled=true`를 확인했다. 조회 SSM 명령 ID는
  `2e5d6c25-2793-40b7-b6e5-2458f3e1fe67`이다. Secret 값은 조회하지 않았다.
- 이 이전 계약은 `cb21fa89` 이미지로 완료된 합성 데이터 호환성 검증의
  `compatibility-v3.json`과 같다. 현재 API·worker의 운영 이미지와 source lock은
  별도 실시간 사전점검에서 다시 확인해야 한다.
- 새 `data-contract-review.json`은 이전 `cb21fa89` → 후보 `9906ade`의 정확한
  파일 변경 5개와 API·worker 공통 이미지 `sha256:3701c88f01ef6613587c31a8206bf711f620a8ad746f472fe34270e965713ec3`를
  검토한다. 합성 `previous → candidate → previous` provider-state 왕복은
  외부 호출 0회로 통과했다. 후보 계약은
  `88b08b6733768e48fabcc5843c44eea95d8a56ae5fcaa18e30bb2a89a8a31bb9`다.
  ECR 인덱스 이미지 ID와 보안 검사한 linux/amd64 자식 이미지 ID
  `sha256:e3a30b936a2da950e2bc2b364f4c0f41aaccabf174bd04ba6413ab98602c4f3b`를
  모두 정확히 고정한다. 허용되지 않은 다른 이미지 ID는 거부한다.

## 이전 경계

`candidate_policy_transition`은 현재 정책의 이전 계약과 후보 artifact, 출처·이미지·DB
고정값이 모두 일치할 때 `item-api.dataContract` 한 필드만 바꾼 제안을 메모리에서
반환한다. 파일을 쓰거나 서비스를 교체하지 않는다. 기존 `candidate_policy`는 다른
계약의 임의 덮어쓰기를 계속 거부한다.

Issue #446의 별도 `cutover/` 도구가 현재 Compose/runtime/보안 검사 대조,
catalog/provider-state 백업, worker 중지·교체·복구와 데이터 보존 검증을 준비한다.
운영 전환은 이 문서나 PR 병합만으로 실행되지 않는다. 실제 호스트 사전점검에서
해시·서비스 상태·검사 유효기간을 재확인해야 한다. 이전 자료를 새 DB에 자동
복원하지 않는다. 02:00~05:00 KST 보호 시간에는 worker를 교체하지 않는다.
Agent와 유료 호출은 이 계약 범위가 아니다.
