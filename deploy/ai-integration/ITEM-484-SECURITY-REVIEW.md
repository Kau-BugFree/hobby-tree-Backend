# 준비물 #484 이미지 보안 재검토

2026-12-15 KST 기준으로 **운영 전환을 보류한다.** 이 기록은 #489의 검토 근거다.
이미지 허용 목록과 배포 승인은 변경하지 않는다. 기존 검토 기한은 2026-12-16 09시 KST다.
기한이 지났거나 이미지 또는 검사 결과가 바뀌면 다시 검사한다.

## 검토 대상

| 구분 | 고정 식별자 |
| --- | --- |
| [백엔드 승격 후보](https://github.com/Kau-BugFree/hobby-tree-Backend/pull/484) | `7f8ff5cbc21a2f53a79eba64cfde041fab9379a3` |
| AI 소스 | `7efac750b65c91d00dc51f044cff048afa5529c8` |
| API·워커 공통 인덱스 | `sha256:1905fd7fc7b6c42b634a5169731f78b32e2a8e69512b00e95908d135822bc49c` |
| ECR 검사 대상 linux/amd64 매니페스트 | `sha256:61eb6affd843c043549dbc8353d98331acccb4576abba378b0574474b1049077` |

## API·워커 검사 결과

19시 14분 45초 KST에 완료된 ECR Basic 검사에서 Critical 0건, High 6건, Medium 2건,
미분류 2건을 확인했다. 별도 Trivy 검사에서는 Critical 0건, High 47건이었고
High에 수정 버전이 표시된 항목은 없었다. 두 검사 결과는 합산하지 않는다.

| 소스 패키지와 버전 | CVE-2026 번호와 ECR 등급 | 격리 이미지 확인 결과 |
| --- | --- | --- |
| util-linux 2.41.5-0+deb13u1 | 76642, 78408, 78409, 78410 High | mount와 nsenter 실행 파일이 없다. 관련 라이브러리의 모든 호출 경로를 배제하지는 못했다. |
| util-linux 2.41.5-0+deb13u1 | 3184 Medium | login 실행 파일에 setuid가 없다. 대화형 로그인 경로 추가 시 다시 확인한다. |
| dpkg 1.22.22 | 91094 Medium | dpkg-source 실행 파일이 없다. |
| cyrus-sasl2 2.1.28+dfsg1-9 | 107161 High | DIGEST-MD5 플러그인을 찾지 못했다. |
| perl 5.40.1-6+deb13u1 | [148636](https://security-tracker.debian.org/tracker/CVE-2026-148636) High | CPAN::Meta::YAML 모듈을 찾거나 로드할 수 없었다. |
| perl 5.40.1-6+deb13u1 | [151128](https://security-tracker.debian.org/tracker/CVE-2026-151128), [151129](https://security-tracker.debian.org/tracker/CVE-2026-151129) 미분류 | Module::Load 모듈을 찾거나 로드할 수 없었다. |

기존 검토와 패키지·버전·등급이 일치하는 항목은 7건이다. 신규 Perl 3건은 perl-base가
설치된 이미지에서 확인했다. 애플리케이션 Python 파일 14개에 Perl 직접 참조가 없었다.
모듈을 추가하거나 외부에서 마운트하면 다시 평가한다. 이 관찰만으로 패치 완료나 위험 수용을 판정할 수 없다.

## 검증과 한계

- [ECR 검사기](check_ecr_scan.py)는 기존 검토서의 매니페스트가 달라
  `REVIEW_IMAGE_MISMATCH`로 거부했다. 실제 보고서와 대조한 로컬 초안에서 10건을
  한 건씩 제외한 경우와 기존 검토서, 만료, 미완료, 다음 페이지 존재, 수정 버전 추가,
  결과 행 누락을 합한 16건 모두 거부했다. 검사기는 초안의 승인 여부를 판단하지 않는다.
  초안을 배포 입력으로 사용하지 않는다.
- 외부 통신을 차단하고 합성 인증값으로 시작한 API의 8001 포트에서 `/health`가 200을
  반환했다. 워커는 `OUTSIDE_BATCH_WINDOW` 상태였다. 실제 공급자 호출은 검증하지 않았다.
- 운영 구성 렌더링에서 API와 워커 이미지만 바뀌고 복구 구성은 원래와 일치했다.
  운영 환경에서 후보 기동과 실제 롤백은 수행하지 않았다.

## 별도 DB 검토

| 로컬 비교 대상 | 이미지 ID | Critical | High | 수정 가능 High |
| --- | --- | ---: | ---: | ---: |
| 운영 이미지 사본 | `sha256:ba447a055c5336586ef4aad9d536cef5a05d6908817789ed417dd4fdd0cd2ebd` | 1 | 75 | 10 |
| 보강 후보 | `sha256:791290531301a2d002ee2ce66842f2d526618bf11bf463a337e9f5f049a76fae` | 1 | 65 | 0 |

Trivy에서 수정 가능한 High 10건은 세 CVE의 패키지별 결과다.
보강 후보는 [glibc 136270](https://security-tracker.debian.org/tracker/CVE-2026-136270) 관련
4개 패키지를 `2.41-12+deb13u6`으로, [OpenSSL 107494](https://security-tracker.debian.org/tracker/CVE-2026-107494)와
[124709](https://security-tracker.debian.org/tracker/CVE-2026-124709) 관련 3개 패키지를
`3.5.10-1~deb13u1`로 갱신했다.

두 이미지에 [libxml2 6653](https://security-tracker.debian.org/tracker/CVE-2026-6653)이 남았다.
보강 후보의 PostgreSQL 16.16은 libxml2.so.2를 연결한다. 검사 당시 수정 버전이 표시되지 않았다.
수정본이 제공되면 재빌드한다. 그 전에 교체를 검토한다면 XML 처리 경로와 접근 권한을 확인하고
잔여 위험에 대한 결정을 별도로 기록한다.

보강 후보의 새 임시 DB에서 초기화 SQL 001, 예약 SQL 002와 합성 백엔드 테이블 대상
선택 SQL 003을 검증했다. 회귀 테스트 403건이 통과했고 TestClient 사용 중단 예정 경고가
1건 있었다. 기존 운영 볼륨 업그레이드는 검증 범위에서 제외했다.

## 전환 전 확인

1. 후보 다이제스트에 대한 최신 검사 결과와 보안 검토 승인을 확인한다. DB 교체는 별도 변경으로 다룬다.
2. 동일 볼륨에서 복원 검증한 백업과 현재 데이터 지문을 대조한다. 독립 저장은 보류 중이다.
   지문이 달라지면 전환을 중단하고 백업을 다시 검증한다.
3. 운영 승인 후 실제 실행 구성을 검증한다. 정책·원장·이미지가 다르면 전환을 중단하고
   기존 API·워커 이미지 쌍으로 복귀한다. DB를 자동으로 덮어쓰지 않는다.

## 후보 보고서 재검증

`check_ecr_scan.py`의 기존 인자에 `--role api --candidate-api`를 지정하면
`ecr-security-review.json`의 `candidateReview`만 사용한다. 매니페스트, 레지스트리,
저장소, 검사 시각, 취약점 정보 갱신 시각과 10건의 패키지·버전·등급이 일치해야 한다.
기본 검사는 현재 운영 이미지 기준을 유지한다. 후보 검사 성공은 게시나 배포를 승인하지 않는다.
