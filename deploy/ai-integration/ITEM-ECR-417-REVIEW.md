# 준비물 ECR 추가 6건 검토 — Issue #417

2026-12-03 KST. #416 병합본 `0d5e7cd`의 동일 이미지 게시 후 Basic scan은 완료됐지만
exact ECR 검토 목록에 없던 6건에서 정상 중단했다. 원본 검사·중단 기록은 보존한다.
이 문서는 [활성 worker 검토](WORKER-SECURITY-REVIEW.md)의 후속이며, 패치 완료·운영 설치 승인이 아니다.

## 이미지와 검사 범위

- AI revision: `cb21fa89d8d325cfb5176a8e142fda5d6b34eb87`.
- OCI index: `sha256:2fd37f8ff7914c0ae81b0bf594673b637020c8a91365dde977ebe0ddf5376cf4`.
- linux/amd64 실행 manifest: `sha256:4547e2106173aa7f8db2798358df517e58fefb78a450eefc9a6b3df63e1e23cb`.
- config: `sha256:ec8c4ddf9432c541528de61c059d004cede437cb11fc2ff3d6637d911ab8f4d2`.
- Docker image ID는 이 환경에서 **OCI index**다. config digest로 취급하지 않는다.
  원래 빌드 로그와 로컬 archive의 index·manifest·config·10개 layer hash를 대조했고,
  ECR index·실행 manifest·config/layer 목록도 같은 것으로 확인했다.
- 실행 manifest Basic scan: 12/3 23:45:17 KST, High5 / Medium2 / UNDEFINED1.
  8건 중 기존 ECR 검토 2건(SASL·dpkg), 추가 6건이다. Trivy API High53과 집계 방식이 다르다.
  4건은 기존 Trivy 검토 대상이므로 모두 새로 발견된 취약점이라고 표현하지 않는다.

## 수정 버전 및 실제 호출 경로

| CVE | ECR | 수정 버전 / 설치 후보 | 실제 경로와 판단 |
|---|---|---|---|
| CVE-2026-3184 | Medium | upstream 2.42-rc1, Debian sid 2.42-1. trixie util-linux 2.41.5-0+deb13u1 미수정 | `login -h`가 PAM_RHOST의 원래 FQDN을 바꾸는 문제. 앱 JWT/서비스 토큰 인증은 OS PAM login을 호출하지 않는다. entrypoint는 고정 Python api/worker/sync만 실행하고 SSH·telnet·rlogin daemon이 없다. login 바이너리 자체가 제거됐다고 주장하지 않는다. |
| CVE-2026-76642 | High | sid 2.42.3-1. trixie 후보 동일·미수정 | mount helper 실패 후 권한 있는 post-mount hook 실행. worker에는 mount 작업이 없으며 UID/EUID10001, 전체 capability set=0, SUID/SGID 제거·no-new-privileges 유지. |
| CVE-2026-78408 | High | upstream 2.42.4, sid 2.42.4-1. trixie 미수정 | root가 nsenter --join-cgroup 실행 후 열린 FD를 넘기는 조건. entrypoint와 worker에 nsenter 호출이 없고 host namespace 공유를 거절한다. |
| CVE-2026-78409 | High | sid 2.42.3-1. trixie는 tracker상 vulnerable | X-mount.subdir·fstab 허용 mount의 중간 symlink 조건. tracker의 버전 주석만으로 설치본을 안전하다고 재분류하지 않는다. 위 권한·namespace 경계에 한정하여 검토한다. |
| CVE-2026-78410 | High | sid 2.42.3-1. trixie 미수정 | fstab bind source 교체와 SUID mount의 소유권/모드 hook 조건. privileged mount·host mount 공유가 없고 권한 상승 조건을 제한한다. |
| CVE-2026-120666 | UNDEFINED | OpenSSL 3.5.10; sid 3.6.5-2. trixie 3.5.9-1~deb13u1 미수정 | default provider AES-SIV에 plaintext 뒤 AAD를 주는 직접 EVP 호출 순서 문제. 고정 소스에 AES-SIV/직접 EVP 암호 호출이 없다. OpenSSL 공식 공지상 일반 TLS/QUIC/CMS는 이 순서로 AES-SIV를 사용하지 않는다. HTTPX TLS와 libpq의 OpenSSL 사용을 없다고 취급하지 않는다. ECR 심각도는 그대로 유지한다. |

임시 로컬 컨테이너에서 서명 검증을 유지한 APT 갱신 후 조회했다. util-linux와 login,
OpenSSL/libssl의 설치 버전과 trixie 후보가 같다. 배포판 혼합이나 미공개 수정 버전으로 재빌드하지 않는다.
이번에는 이미지·AI 소스·의존성·DB·실행 설정을 바꾸지 않고 검증 도구와 조건부 검토만 보완한다.
새 패치 후보가 나오면 이 판단을 재사용하지 않는다.

## 보완한 검증

- 실제 production 이미지의 worker probe에서 UID와 EUID10001, CapInh/Prm/Eff/Bnd/Amb 모두 0,
  no-new-privileges를 확인한다. SSH·telnet·rlogin daemon을 PATH와 고정 표준 설치 경로
  (`/usr/{sbin,bin,local/sbin,local/bin,libexec}`, `/sbin`, `/bin`)에서 확인하면 중단한다.
  임의 위치·이름으로 설치한 프로그램을 전수 탐지하는 검사는 아니며, 고정 이미지·패키지·
  entrypoint 검토와 함께 적용한다. daemon 추가 또는 실행 경로 변경은 재검토 대상이다.
- Compose에서 API·worker·sync·DB의 pid/ipc/userns/cgroup/uts override를 거절한다.
  원래 Compose는 바꾸지 않는다. 호스트 접근·공유 또는 실행 역할이 바뀌면 승인된 조건을 벗어난다.
- 기존 source-lock 전체 hash·TLS CA/호스트 검증·HTTP origin·응답 상한·분당 6회·SQLite 경계,
  SUID/SGID 제거·runtime 실제 시스템 라이브러리 검사도 유지한다.
- 합성 ECR fixture는 현재 8건의 정확한 튜플을 재현한다. 추가 6개 중 하나라도 검토에서 빠지면 실패하며,
  버전·심각도 변경·수정 정보·검토 만료·불완전 결과는 계속 중단한다.
- 기존 16개 ECR API 행을 지우거나 검출이 사라졌다고 패치 완료 처리하지 않는다.
  DB 검토·전체 보안 기한은 연장하지 않는다. 코드 검사/제한 조건 분석이며 exploit 재현은 아니다.

## 설치 전 조건

사용자 병합 후 동일 이미지·검사 결과를 재검증한다. 이미 게시된 이미지를 재게시할 필요는 없다.
ECR scan/feed는 24시간 이내, API 검토는 **12/5 00:00 KST 전**이어야 한다.
새 결과에 미검토 항목이 나오면 다시 중단한다. 운영에서는 실제 Compose·권한·이미지·상태 mount를
대조하고 DB/provider-state·기존 이미지·실패 기록을 보존한 후 API/worker만 교체한다.
현재 코치 자동배포의 worker 보존 계약을 우회하지 않고 별도 변경 계약을 준비한다.
새 데이터가 생겼다면 오래된 백업으로 자동 덮어쓰지 않는다. 코치·STT·다음 활동 추천기는 교체하지 않는다.

## 공식 근거

- [util-linux 3184 및 Debian 수정표](https://security-tracker.debian.org/tracker/CVE-2026-3184),
  [upstream 수정](https://github.com/util-linux/util-linux/commit/8b29aeb081e297e48c4c1ac53d88ae07e1331984)
- Debian [76642](https://security-tracker.debian.org/tracker/CVE-2026-76642),
  [78408](https://security-tracker.debian.org/tracker/CVE-2026-78408),
  [78409](https://security-tracker.debian.org/tracker/CVE-2026-78409),
  [78410](https://security-tracker.debian.org/tracker/CVE-2026-78410)
- [OpenSSL 12/1 공식 공지](https://openssl-library.org/news/secadv/20261201.txt),
  [Debian 120666 수정표](https://security-tracker.debian.org/tracker/CVE-2026-120666)
