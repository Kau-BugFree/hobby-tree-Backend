# AI 운영 이미지 패치 (#507)

빌드 컨텍스트는 이 디렉터리다. 운영 이미지 digest와 로컬 amd64 자식 manifest를 먼저 검증한다. 코치와 추천은 배포기에서 이전 이미지와 동일한 실행 설정과 데이터 계약을 요구한다. 백엔드 작업 트리 외부의 소스 체크아웃은 필요 없다.

```sh
python check_bases.py
docker build --platform linux/amd64 --provenance=false --sbom=false -f next.Dockerfile -t local/ai:next .
for service in item rec coach
do
  docker build --platform linux/amd64 --provenance=false --sbom=false -f runtime.Dockerfile --target "$service" -t "local/ai:$service" .
done
```

- Alpine은 패치된 BusyBox·SQLite·Kerberos를 요구한다. Debian은 서명된 trixie 패키지를 갱신하고 glibc 2.41-12+deb13u6 이상을 검사한다. 실행에 필요한 패키지의 파일과 dpkg 상태 레코드를 함께 복사한다. 셸·설치 도구·Perl·util-linux와 이 도구에 의존하는 선택적 확장 모듈은 최종 파일 시스템에서 제거한다. 원본 레이어는 참조를 유지한다.
- layer.py는 별도 빌드 스테이지 전용이다. 운영 서버나 개발 호스트에서 직접 실행하지 않는다. 보안 패치는 이미지 재빌드로 적용한다. CUDA 레이어를 재사용하며 애플리케이션·사용자·모델과 데이터는 교체하지 않는다.
- [SQLite 공식 배포판](https://www.sqlite.org/download.html)의 3.55.0 소스와 [PostgreSQL 17.12](https://ftp.postgresql.org/pub/source/v17.12/postgresql-17.12.tar.bz2.sha256)를 각각 SHA3-256과 SHA-256으로 확인한다. 메모리 내 FTS5와 기존 파일 호환성, TLS·SCRAM용 libpq를 검증한다. LDAP·SASL·GSSAPI는 사용하지 않는다. 직접 빌드한 두 라이브러리는 OS 패키지 검사 대상 밖이며 /usr/share/native-versions에 별도 기록한다. 원본 Debian 패키지에 포함된 이전 라이브러리는 최종 런타임에서 제거한다.
- rec_probe.py와 coach_probe.py는 읽기 전용·네트워크 차단·임시 /tmp·capability 제거 환경에서 python -B - 의 표준 입력으로 실행한다. 이전·신규 추천 응답과 파일 해시를 비교한다. 코치는 coach_probe.py와 이미지에 포함된 python /service/check_no_gpu.py를 모두 실행해 합성 FTS5 읽기·쓰기 거부, 무GPU 거부, CUDA 버전·모델 지문을 확인하고 실제 GPU는 운영 health로 별도 확인한다.
- 다음 활동은 deploy/next-activity/rehearse.py, 준비물은 deploy/ai-integration/matching/check_postgres.py에 후보와 동일한 런타임에 테스트 의존성만 추가한 이미지로 회귀 검증한다. 운영 DB·공급자를 사용하지 않는다.
- 배포에는 별도 불변 digest와 최신 ECR Basic 결과, Trivy OS·Python 검사, 관리자 승인 및 롤백 가능 여부 확인이 필요하다. 다음 활동은 단독 Compose, 준비물은 기존 데이터·동일 볼륨 복원본의 일치와 허용 시간대를 확인한 뒤 API와 워커를 함께 교체한다. PostgreSQL 이미지 교체는 제외한다.
## 2026-12-16 검증

- 고정된 세 이미지의 /var/lib와 /var/cache에는 OS 관리 파일만 있었다. check_bases.py로 애플리케이션 상태가 없는지 빌드 전에 확인한다. 새 입력을 승인하려면 삭제 경로 전체를 다시 검토한다. 운영 바인드 마운트는 빌드에 연결하지 않는다.
- 다음 활동 5bdb9ff905813d2fb3436bb3c54ed2d4c5f0402bb695d6bd3bafe1362a0a1cd9, 준비물 536c2e2fba1757311041780fece7aa86dbb5cee6664962c15c6c49c9263dab4b, 추천 4b5435d20eca5b2afbe5b8daf950bb7e39cfc6d48bf2c6210a6cc0c6b70e8542. 세 후보 모두 서울 ECR Basic COMPLETE 0건, Trivy HIGH·CRITICAL 0건이다. Debian 사용자 공간에 Trivy MEDIUM 26·LOW 20·미분류 7건이 남고 수정 버전 표시는 없다. 두 검사 범위는 다르다.
- 준비물 합성 PostgreSQL 16·pg_cron 회귀 403건 통과. 이전→신규→이전 SQLite 합성 검증과 앱·출처 29개 지문이 일치했다. 다음 활동은 인증·분석·추천을 포함한 합성 왕복 6개와 잘못된 인증 파일 기동 실패 후 복구를 검증했다. 추천의 상세 결과는 recommender.md에 기록했다.
