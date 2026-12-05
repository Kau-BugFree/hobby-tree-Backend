# 준비물 전용 DB 이미지 재검토 — Issue #451

2026-12-05 UTC GitHub Actions [AI integration package validation 실행 #47477084209](https://github.com/Kau-BugFree/hobby-tree-Backend/actions/runs/47477084209)의 Trivy 0.76.2 전체 JSON을 확인했다. 실패한 CI의 `item-image-vulnerability-reports` artifact ID는 `15913839979`이며 원본은 그대로 보존한다. 이 문서는 기존 DB 검토 기한 만료에 따른 **DB 역할만의 재검토**다. API·worker 검토와 ECR Basic scan의 기한을 연장하지 않는다.

- `db.json`의 이미지 ID: `sha256:52e4f5fc205e7e24a76feaf596c08d5406c1f4f07a94114ef8c2130469d8d75c`. OS는 Debian 13.8이고, Trivy가 OS 패키지와 Go 바이너리를 검사했다.
- HIGH 65건·CRITICAL 1건(패키지×CVE). 기존 `security-review.json` DB 허용 목록 73건의 부분집합이며 새 CVE·패키지·설치 버전·심각도 조합은 0건이다. 수정 버전이 표시된 HIGH/CRITICAL은 0건이다.
- 기존 검토에서 OpenSSL 6건과 libxml2 1건이 이번 검사에서 사라졌다. libxml2 `CVE-2026-6653` CRITICAL 1건은 그대로 남아 있다. [기존 영향·격리 조건](SECURITY-REVIEW.md)의 내부망 전용 PostgreSQL, 임의 SQL·XML 입력 차단, 비특권 실행 범위를 계속 전제로 한다.
- DB Dockerfile과 DB 실행 경로는 이번 #451 변경에 포함되지 않는다. 이 검토는 새 DB 이미지 게시, 운영 설치, 취약점 0건 또는 유료 호출 승인을 뜻하지 않는다.

`roleReviews.db`의 검토 기간은 **2026-12-05~2026-12-06 UTC**다. CI는 새 Trivy 결과의 이미지 ID·OS·언어 패키지, 모든 HIGH/CRITICAL 튜플, 수정 버전 유무를 다시 검사한다. 항목이 새로 나타나거나 수정 버전이 제공되거나 기간이 지나면 실패하도록 유지한다.
