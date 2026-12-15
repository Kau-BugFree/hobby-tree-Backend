# 백엔드 보안 검토 #503

2026-12-15 KST. #484 병합 후 [실행 49560559656](https://github.com/Kau-BugFree/hobby-tree-Backend/actions/runs/49560559656)에서 게시한 이미지 `sha256:0ec25d7b91417450ba46fa82aa858d8fc711ccd499eeb1c0f26289d0ef368f4f`에 ECR 미검토 20건이 있어 운영 배포가 중단됐다. 이 이미지의 배포는 계속 차단한다.

## 수정

- [Apache Tomcat 보안 공지](https://tomcat.apache.org/security-11.html)를 확인하고 임베디드 모듈을 11.0.30으로 정렬했다. Jackson 2·3 BOM은 각각 2.22.4와 3.1.10을 사용한다. [FasterXML 공지](https://github.com/FasterXML/jackson-databind/security/advisories/GHSA-cxp5-3px4-pw24)와 패키징 결과를 대조했다. bootJar 생성 시 Tomcat core와 두 계열의 Jackson core·databind 누락 및 버전 불일치를 거부한다.
- Jammy gcc-12-base, libgcc-s1, libstdc++6 하한을 [Ubuntu 수정 버전](https://ubuntu.com/security/CVE-2026-95619) 12.3.0-1ubuntu1~22.04.5로 올렸다. develop의 shadow·ncurses·tar 갱신도 유지했다.
- 기존 운영 JAR을 쓴 Jammy 시험본의 Trivy 결과는 Java 18건, OS 74건이었다. 이번 develop 기반 로컬 후보에서는 Java 166패키지 탐지 0건, OS 152패키지 중 MEDIUM 49건, LOW 22건이다. Trivy 0.77.0, DB 2026-12-15 13시 08분 UTC 기준이다. OS 검사에서 수정 버전이 표시된 항목은 없었다. 기존 JAR과 이번 JAR은 애플리케이션 코드도 다르다.

## 한시적인 위험 수용 범위

사용자 승인에 따라 2026-12-16 23시 KST까지만 적용한다. 직전 실행의 원본과 ECR 재조회 결과가 같은 20건 중 아래 MEDIUM 5건만 기존 검증기 지문 형식으로 고정했다. 새 이미지에서 일치 여부를 다시 검사한다. 원본 메타데이터, 패키지 버전 또는 심각도가 바뀌거나 미검토 항목이 생기면 차단한다. 공급자 수정본 출시, 호출 경로 변경, 기한 만료 시 재평가하고 기한을 자동 연장하지 않는다.

| 공지 | 격리 후보 및 코드 확인 |
| --- | --- |
| [libtirpc 85231](https://ubuntu.com/security/CVE-2026-85231) | RPCSEC_GSS 서비스 구성을 찾지 못했다. rpcbind와 rpcinfo 명령은 없다. |
| [libtirpc 85977](https://ubuntu.com/security/CVE-2026-85977) | 앱과 진입점에서 pmap_getmaps 호출을 찾지 못했다. 라이브러리는 남는다. |
| [Perl 40558](https://ubuntu.com/security/CVE-2026-40558) | 실행 사용자로 Net::FTP를 로드할 수 없었고 앱에서 Perl FTP 사용을 찾지 못했다. |
| [OpenSSL 120666](https://ubuntu.com/security/CVE-2026-120666) | Python TLS 설정 검사는 로컬 CA를 읽는다. AES-SIV의 본문 처리 후 추가 인증 데이터를 넣는 경로를 찾지 못했다. |
| [GnuTLS 127039](https://ubuntu.com/security/CVE-2026-127039) | curl은 OpenSSL을 사용하고 GnuTLS도 간접 링크한다. 상태 확인은 루프백 HTTP를 사용한다. 외부 TLS 경로 추가 시 재검토한다. |

이 점검은 모든 전이 의존성의 호출 불가능성을 보장하지 않는다. 기존 ECR 검사, 운영 환경 승인 및 배포 직전 검사 절차는 유지한다. 실제 배포 대상은 해당 릴리스 실행에서 검증한 digest로 한정한다.
