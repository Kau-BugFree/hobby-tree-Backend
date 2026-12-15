# 운영 백엔드 런타임 보안 검토 — 2026-12-13 / Issue #474

## 대상과 범위

운영 revision `76a36f37c569e7e37375d7b340e8a6c66aadac7f`, ECR 실행 digest
`sha256:cc6be44b5198b3568610bc403f038cf98afebd4902fb902405d631895162968e`의
2026-12-13 23:14:57 KST Basic 갱신 결과는 package findings 66건
(Critical 8 / High 28 / Medium 17 / Low 13), 서로 다른 CVE 22개다.
원문·이전 0건 검사·요청 응답·중단 기록은 로컬 증거 경로에 보존했다.

기존 #468·#472 수정은 유지한다. 이번에는 glibc/Expat 하한을 올리고 Python 3.10
실제 바이너리 네 개를 업데이트·검증 목록에 명시한다. Java·SQL·계정·네트워크·운영
설정과 보안 예외는 변경하지 않는다. 아래는 공급자 Jammy 수정 버전 기준이다.

## 22개 CVE와 수정 버전

| 계열 | 운영 설치 버전 → 필요한 최소 버전 | CVE와 공급자 근거 |
|---|---|---|
| glibc: libc6, libc-bin, locales | `2.35-0ubuntu3.18` → `2.35-0ubuntu3.19` | [CVE-2026-100290](https://ubuntu.com/security/CVE-2026-100290), [115819](https://ubuntu.com/security/CVE-2026-115819), [121758](https://ubuntu.com/security/CVE-2026-121758), [124024](https://ubuntu.com/security/CVE-2026-124024), [126765](https://ubuntu.com/security/CVE-2026-126765), [136270](https://ubuntu.com/security/CVE-2026-136270) |
| Expat: libexpat1 | `2.4.7-1ubuntu0.11` → `2.4.7-1ubuntu0.13` | [CVE-2026-139881](https://ubuntu.com/security/CVE-2026-139881), [141595](https://ubuntu.com/security/CVE-2026-141595), [141596](https://ubuntu.com/security/CVE-2026-141596); [41080](https://ubuntu.com/security/CVE-2026-41080) 단독 수정은 `.12`이나 나머지 때문에 `.13` 필요 |
| Python: python3.10, python3.10-minimal, libpython3.10-minimal, libpython3.10-stdlib | `3.10.12-1~22.04.18` → `3.10.12-1~22.04.19` | [USN-9531-1](https://ubuntu.com/security/notices/USN-9531-1): CVE-2026-115557, 11940, 11972, 19445, 19553, 7210, 82049 |
| GCC 12 runtime: gcc-12-base, libgcc-s1, libstdc++6 | `12.3.0-1ubuntu1~22.04.3` → `12.3.0-1ubuntu1~22.04.4` | [CVE-2026-102010](https://ubuntu.com/security/CVE-2026-102010); #472의 하한 유지 |
| shadow: login, passwd | `1:4.8.1-2ubuntu2.2` → `1:4.8.1-2ubuntu2.3` | [CVE-2023-29383](https://ubuntu.com/security/CVE-2023-29383); #468 하한 및 epoch 유지 |
| ncurses: libtinfo6, libncurses6, libncursesw6, ncurses-base, ncurses-bin | `6.3-2ubuntu0.3` → `6.3-2ubuntu0.4` | CVE-2023-50495 / [USN-9718-1](https://ubuntu.com/security/notices/USN-9718-1); #468 하한 유지 |
| tar | `1.34+dfsg-1ubuntu0.1.22.04.6` → `1.34+dfsg-1ubuntu0.1.22.04.7` | [CVE-2026-18477](https://ubuntu.com/security/CVE-2026-18477), [18508](https://ubuntu.com/security/CVE-2026-18508); #468 하한 유지 |

ECR의 glibc/expat/gcc-12/shadow/ncurses 이름은 소스 패키지일 수 있다. 실제 설치
바이너리를 검사하며 가상 소스 패키지를 설치하지 않는다. Python 개별 CVE 페이지
일부는 조회가 실패해, 일곱 항목과 Jammy 패키지 버전을 함께 명시한 공식 USN으로 확인했다.
ECR의 Critical/High와 Ubuntu 우선순위는 서로 다른 평가이므로 같다고 표기하지 않는다.

## 확인한 실행 경로와 판단 한계

- **Python TLS:** 실제 EC2 진입점은 Python 설정 검증 후 Java를 실행한다.
  `validate_ca`는 TLS client SSLContext로 로컬 CA 파일과 유효기간을 검사한다.
  SNI server callback·`wrap_bio`·원격 TLS 서버 경로는 확인되지 않았다.
  따라서 두 Critical을 이 앱의 원격 코드 실행으로 단정하지 않는다. 설치된 SSL
  구현은 패치하며, 클라이언트 인증서/hostname 결함도 검토 대상에서 제외하지 않는다.
- **Python tarfile/XML:** 설정 검증기의 tarfile 추출, pyexpat/ElementTree XML 파싱은
  확인되지 않았다. Java JAR 로딩은 Python tarfile 실행과 다르다. 잠재적인 관리·확장
  사용까지 불가능하다고 판정하지 않고 Python 런타임 네 바이너리를 함께 갱신한다.
- **glibc:** JVM과 운영 도구가 공유하는 기반 라이브러리다. OUTPUT_CHARSET를 다루는
  AT_SECURE 로컬 권한 상승 및 glob 오류 정리 등은 도달 조건이 다르다. 컨테이너가
  비루트라는 이유만으로 계열 전체를 예외 처리하지 않는다. libc/locales도 같은 하한을 쓴다.
- **Expat:** 악성 XML 속성/해시 처리에 따른 CPU 고갈 계열이다. 운영 Java 소스의 외부
  프로세스 실행이나 명시적 XML parser 호출은 발견되지 않았다. Java parser와 네이티브
  Expat의 동일성을 가정하지 않으며, 설치된 공유 라이브러리는 `.13` 이상으로 갱신한다.
- **GCC/shadow/ncurses/tar:** [12월 11일 검토](runtime-review-20261211.md)와
  [GCC 검토](runtime-review-20261212.md)의 하한과 실행 경로 검토를 재사용한다.
  Java PriorityQueue를 GCC 이진 힙 결함과 같다고 판단하지 않는다. tar·계정 도구·terminfo
  유틸리티의 관리 사용 가능성 때문에 미사용 추정을 보안 예외로 전환하지 않는다.

이는 확인한 코드 경로의 검토이며 전이 의존성 전체의 비도달성 증명은 아니다.
실제 설치 버전 확인과 새 정확한 시험 이미지 검사가 함께 필요하다.

## 운영 동작을 보존하는 시험 후보

최신 develop과 운영 revision의 Java 소스 11파일은 다르다. develop JAR로 교체하면
분석 주기와 알림 동작이 달라지므로 운영 성능으로 해석할 수 없다.
`scripts/security/prepare-operating-runtime.py`는 이미 로컬에 있는 두 이미지에서
보안 런타임과 정확한 운영 JAR·공개 진입점 파일만 조합한다. 다음을 강제한다.

1. 로컬 Docker 소켓, 운영 digest/revision, 패치 revision, JAR SHA256 일치.
2. 보안 guard의 네트워크 없는 실행, 비루트 amd64, 기존 증거 디렉터리 재사용 거부.
3. 운영 앱을 시작하지 않고 파일 추출, 새 trial 전용 로컬 태그로 network=none 빌드.
4. 새 이미지에서 파일을 다시 추출해 JAR·진입점 바이트를 재대조하고 두 출처를 기록.

확인한 운영 JAR SHA256은
`ad2cf604d75c06b2cf892c02bf690d9aa26b94cccf99e7394526faa1983ccf60`이며,
포함 SQL 36개는 운영 revision 원문과 일치했다. 시험 이미지는 배포 산출물이 아니다.
운영 Secret·계정 설정·환경 파일은 이미지 준비에 반입하지 않는다.

## 검증과 부하 재개 게이트

하한 바로 이전 버전·누락·미구성·부분 갱신을 실제 Debian 비교기로 거부하고 정확한
하한과 후속 버전을 허용한다. 기존 SQLite optional CLI 정책은 유지한다.
로컬 네트워크 없는 패키지 검증, 현재 DB로 갱신한 OS 취약점 검사, 운영 JAR 보존,
합성 PostgreSQL/Redis 기동·완료·성장 정합성, 적용 CI와 리뷰를 각각 기록한다.
로컬 OS 검사와 ECR Basic 결과는 별개다. 새 이미지 ECR 게시·검사는 고정된 산출물을
준비한 뒤 별도 범위를 확인하며, 아직 통과하지 않은 검사를 통과로 표기하지 않는다.

운영 기준 시험은 t3.small의 백엔드 1GiB/1.5 CPU와 Redis 384MiB/0.5 CPU,
db.t4g.micro PostgreSQL 17.11, g6f.large 및 관찰한 고정 AI digest를 기준으로 한다.
운영 분석 worker는 60초마다 최대 50건이므로 API 응답과 대기열을 분리 측정하고
완료 건수 상한을 둬 독립 60분 정지·복구 예산 안에서 관찰한다. 시작 전 연속 lifecycle
수집과 수집기 장애 시 중단을 검증해야 한다. 나머지 AI 이미지 다섯 개의 보안 검사도
중단 상태이므로 백엔드만 통과했다고 전체 운영 스택의 부하 게이트가 열리지는 않는다.
운영 서비스·DB·Secret·모델·색인·기존 사본·실패 기록 보존, 공개 운영 대상 과부하 금지,
신규 AWS 자원·유료 공급자 호출·운영 배포의 별도 승인 원칙을 유지한다.
