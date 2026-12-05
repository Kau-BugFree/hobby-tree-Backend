# 코치 보안 패치 이미지 배포 후보

Issue #461. 이 문서는 이미지 게시·검사 증거와 운영 후보의 조건을 기록한다. GPU 교체 또는 Agent 활성화가 완료됐다는 뜻은 아니다.

## 고정 소스·이미지

- BE develop #459 Merge Commit `3ad786e87b5d1ea62cf0e52050a13f26ef3a402c`; main #460 Merge Commit `c598a79414c3b54b1db9c71c093cd6fdb6f35aaf`. 변경 4파일 바이트 일치.
- AI 원본 `279ea74ed9d54cd5d6f2548b9779b628dbc43350`의 49파일 export와 STT `e81cfbf88a49e93aa8f702a9e8bf871f01edb6a9`의 2파일 export 해시 검증 통과. 모델·색인·대화 형식 및 시작 코드 변경 없음.
- linux/amd64 단일 OCI manifest `sha256:f3a87a945a90489909a9fc153388623404b8e892ad87e34613092885ef52c5bb`, config `sha256:4bea2fe1e53ac1c46d55272900799906e45141998e2c52b1870bbf2b325d4374`, 기존 ECR 저장소의 불변 태그 `coach-main-c598a79-20261205-r2`. ECR digest는 로컬 OCI manifest digest와 일치한다.
- 이전 운영/실패 복구 이미지 `sha256:14a83d0e27d444467a4dd7c4fda5c5d5e0f967993c56beb64303e7b71ac6d785`를 보존한다. 데이터 계약 `5ca3ac54d5a17ba1bed134fe58814dfe28812f4215c5c3a9823d6f3d4abee167`은 이전 release와 동일하다.

## 격리 검증·보안 검사

- #459 Linux AI GPU 이미지 빌드·원본 회귀·CUDA 부재 거부·OS 보안 검사, Docker/Flyway/Spotless CI 통과. #460 Docker/Flyway/Spotless와 Codex 통과. #460 CodeRabbit은 시간당 한도로 skip, 동일 4파일의 #459 검토는 지적 0건.
- 로컬 단일 amd64 이미지의 `check_no_gpu.py`와 `check_image_security.py`를 네트워크 차단·읽기 전용·capability 0·no-new-privileges 조건으로 실행해 통과했다. AI source SHA와 실제 Debian OpenSSL `3.5.10-1~deb13u1`, shadow `passwd=1:4.17.4-2+deb13u1`을 확인했다. 실제 GPU·유료 provider 응답 시험은 하지 않았다.
- 2026-12-05 16:28:03 KST에 **정확한 digest**의 ECR Basic scan COMPLETE. Critical 0, High 4, Medium 2. OpenSSL·shadow 신규 발견은 0건이다. 다음 6건은 `deploy/ai-gpu-small/SECURITY_REVIEW.md`와 기존 `coach-main-279ea74-20261201-r1-review.md`의 실행 조건에 한정해 검토했다.

| CVE | 설치 패키지 | 심각도 | 운영 코치 실행 경로 |
| --- | --- | --- | --- |
| CVE-2026-3184 | util-linux `2.41.5-0+deb13u1` | Medium | `login -h`와 PAM 원격 호스트 정책이 필요하다. 코치 컨테이너는 로그인 서비스를 제공하지 않는다. |
| CVE-2026-76642 | util-linux `2.41.5-0+deb13u1` | High | mount helper 실패 후 특권 post-hook 경로. 코치 요청은 mount를 실행하지 않고 setuid/setgid·capability를 제거한다. |
| CVE-2026-78408 | util-linux `2.41.5-0+deb13u1` | High | root의 `nsenter --join-cgroup` 경로. 코치는 UID10001·capability 0이며 host namespace와 Docker socket을 공유하지 않는다. |
| CVE-2026-78409 | util-linux `2.41.5-0+deb13u1` | High | fstab `X-mount.subdir`와 경로 변경 조건. 코치에는 fstab/mount 호출 경로가 없다. |
| CVE-2026-78410 | util-linux `2.41.5-0+deb13u1` | High | 특권 restricted bind mount 경로. 코치에는 mount 호출 경로가 없다. |
| CVE-2026-91094 | dpkg `1.22.22` | Medium | 악성 소스 패키지의 `dpkg-source`/quilt 경로. 운영 요청은 소스 패키지를 처리하지 않으며 `dpkg-dev`는 설치하지 않는다. |

Debian trixie는 util-linux 5건의 수정판을 아직 제공하지 않는다. 위 판정은 취약점 수정이나 호스트·향후 기능 전체의 면제가 아니다. OS 패키지, 특권 CLI 경로, Compose 격리 또는 입력 계약이 바뀌면 재평가한다.

## 운영 전환 경계

- 검사 완료와 취약점 DB 갱신 시각은 둘 다 2026-12-05 16:28:03 KST다. **2026-12-06 16:28:03 KST 전**에 exact digest의 Basic scan을 다시 읽어야 한다. `reviewExpiresAt`은 2026-12-11 16:28:03 KST이며, 24시간 scan 제한이 더 빠르다.
- 먼저 이미지 전용 release로 코치 한 서비스만 교체한다. 기존 대화 SQLite·모델·색인과 다른 서비스·DB는 유지한다. 실패 시 이전 digest와 원본 Compose로 복구하고 journal을 보존한다. 코치·STT 중단 예상 4~15분, 복구 시 추가 약 11분이다.
- 이미지 교체·health·대화 보존 및 운영 정책 정합성 검증을 통과한 뒤에만 새 digest에 고정한 Agent 전환 도구를 설치·실행한다. Agent는 `claude-haiku-5-5`를 사용하며 질문당 추가 판단 호출 가능성이 있다. 이 절차에서 실제 STT/Haiku 유료 요청은 하지 않는다.
- GPU는 새벽 수집 전까지 정지 상태를 유지한다. 실제 GitHub 운영 승인·GPU 기동/교체는 별도 실행 단계다.
