# 부하 시험 백엔드 이미지 보안 검토 — 2026-12-11 / Issue #468

## 대상과 결정

검증한 develop `178167728b1ea99bc1da5d34e8021da39030fd26`의 이미지
`hobbytree/backend:load-1781677`을 대상으로 한다. 게시한 amd64 manifest는
`sha256:45441d3ffb1a8b94a2804487fae24d17e2ff9b4f798e79e77939f0cec573d98b`이다.
Basic scan 완료 시각은 `2026-12-11T16:19:35+09:00`이다.
Medium 6건·Low 3건은 **패키지 finding 9건, 고유 CVE 4종**이다.
Docker 인증 저장 실패 및 결과 조회의 CP949 오류 기록과 원본 검사 결과는 별도로 보존한다.

고정 Temurin JRE/JDK digest와 Java 앱·마이그레이션을 유지하고 Jammy 보안 패키지만 갱신한다.
기존 선택적 APT 업데이트 목록에서 shadow·ncurses·tar가 빠져 있었으므로
실제 설치 바이너리 8개의 업데이트와 최소 버전 검증을 추가한다.
보안 예외 추가나 검사 우회는 하지 않는다. 새 이미지 ECR 검사 통과 여부는 게시 전 미확인이다.

## 설치 버전과 공급자 수정 버전

| CVE / ECR finding | 실제 설치 패키지 | 기존 버전 → 최소 수정 버전 | 공급자 근거 |
|---|---|---|---|
| CVE-2023-29383 / Low 3건 (`login`, `shadow`, `passwd`) | `login`, `passwd` | `1:4.8.1-2ubuntu2.2` → `1:4.8.1-2ubuntu2.3` | [USN-9684-1](https://ubuntu.com/security/notices/USN-9684-1), [CVE](https://ubuntu.com/security/CVE-2023-29383) |
| CVE-2023-50495 / Medium 4건 (`libtinfo6`, `libncursesw6`, `libncurses6`, `ncurses`) | 위 라이브러리 3개와 `ncurses-base`, `ncurses-bin` | `6.3-2ubuntu0.3` → `6.3-2ubuntu0.4` | [USN-9718-1](https://ubuntu.com/security/notices/USN-9718-1) |
| CVE-2026-18508 / Medium 1건 (`tar`) | `tar` | `1.34+dfsg-1ubuntu0.1.22.04.6` → `1.34+dfsg-1ubuntu0.1.22.04.7` | [USN-9755-1](https://ubuntu.com/security/notices/USN-9755-1), [CVE](https://ubuntu.com/security/CVE-2026-18508) |
| CVE-2026-18477 / Medium 1건 (`tar`) | `tar` | 위와 같음 | [USN-9755-1](https://ubuntu.com/security/notices/USN-9755-1), [CVE](https://ubuntu.com/security/CVE-2026-18477) |

ECR의 `shadow`와 `ncurses`는 소스 패키지 이름이며 별도의 설치 바이너리가 아니다.
`dpkg-query`의 source-package·binary-package·설치 버전으로 대응시켰다.
ECR shadow finding의 버전에는 epoch `1:`이 생략됐지만 실제 설치 버전에는 존재한다.
Debian 버전 비교에서는 epoch를 유지한다. ncurses CVE 페이지의 과거 검색 결과는 Jammy를
Vulnerable로 표시하지만 2026-12-07 USN은 `.4` 업데이트를 명시한다. 최신 USN과 실제
APT 후보를 기준으로 수정하고, 탐지기와 다를 경우 임의 허용하지 않는다.

## 실제 실행 경로 영향

로컬 기존 이미지를 `--network none --read-only --cap-drop ALL --security-opt no-new-privileges`로
실행해 패키지와 `ldd` 출력을 조사했다. UID/GID는 `10001:10001`이다.
진입점은 `python3 /app/validate-ec2-config.py --runtime` 이후 `java -jar /app/hobbytree.jar`이며
healthcheck는 loopback HTTP를 조회하는 `curl`이다.

- **shadow / chfn:** `/usr/bin/chfn`은 설치돼 있다. CVE는 로컬 사용자의 GECOS 필드 제어문자
  조작과 passwd 표시 오인을 다룬다. 앱 소스와 진입점·설정 검증기에서 chfn, passwd 편집,
  사용자 셸 실행 경로는 발견하지 못했다. Dockerfile의 계정 생성은 root 빌드 단계에서 고정
  인자로 실행하며 HTTP 입력을 사용하지 않는다. 설치된 관리 유틸리티는 업데이트한다.
- **ncurses / terminfo:** `/usr/bin/tic`과 터미널 라이브러리가 설치돼 있다. 결함은 비정상
  terminfo 확장 항목을 파싱하는 경로다. JVM launcher·libjvm·`/bin/sh`의 직접 동적 링크에서
  ncurses/tinfo는 나타나지 않았고, 앱의 ProcessBuilder/Runtime.exec/TERMINFO 경로도 발견하지
  못했다. 다만 이 조사만으로 전이·동적 로딩 전체의 불가능성을 증명하지는 않으며 계열 전체를 갱신한다.
- **tar / hardlink 및 증분 복원:** `/usr/bin/tar`는 설치돼 있으나 앱 소스·진입점·설정 검증기에서
  외부 tar 실행이나 사용자 아카이브 추출 경로는 발견하지 못했다. 두 CVE는 각각
  `--one-top-level` hardlink 대상 경계와 증분 dumpdir X rename/복원 경합에 관련된다.
  JVM JAR 로딩은 GNU tar 실행과 다르다. 관리자가 컨테이너 내부에서 tar를 실행할 가능성까지
  배제하지 않으므로 설치 유틸리티를 패치한다. 호스트 배포 도구나 Python tarfile은 별도 구현이며,
  이 컨테이너 패치가 호스트 취약점까지 해결한다는 의미는 아니다.

이는 확인된 경로에 대한 검토이며 취약점 도달 불가능 판정이나 예외 승인이 아니다.

## 검증과 다음 승인 범위

- 기존 20개 보안 floor를 유지하고 실제 설치 바이너리 8개를 추가한다. 버전 미달·누락·미구성은
  빌드 실패로 처리한다. 소스 이름의 가상 패키지를 설치하지 않는다.
- Linux 격리 테스트는 거절된 실제 버전·패키지 일부만 갱신된 상태·epoch 소실·직전 버전·누락을
  거절하고 정확한 수정 버전과 후속 보안 버전을 허용한다.
- 실제 amd64 이미지에서 guard·비루트 사용자·Java/Python/curl, 패키지 목록을 확인하고,
  Java 앱·기존 SQL 바이트 보존과 PostgreSQL/Redis 격리 CI를 확인한다.
- 수정 이미지와 기존 실패 이미지를 별도 태그·아카이브로 보존한다. 이전 실패 기록을 덮어쓰지 않는다.
- 로컬 테스트·CI·리뷰 통과 후에만 별도 승인으로 **고정한 새 이미지 1개**를 ECR에 게시하고
  Basic scan을 재실행한다. 미검토 항목 또는 검증 실패 시 중단하며 B0는 검사 통과 후 준비한다.
- 이번 변경에는 ECR 게시·AWS 서버 기동·운영 설정 변경·유료 호출·배포 승인이 포함되지 않는다.
