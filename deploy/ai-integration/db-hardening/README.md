# 준비물 DB 보강 후보 검증 (#500)

#496에서 검토한 PostgreSQL 16.16 이미지를 부모로 고정한다. 이 디렉터리는 로컬 검토용이며 배포 구성, 보안 승인 목록, 운영 볼륨을 변경하지 않는다.

## 빌드와 확인

Linux amd64, BuildKit, Python 3, 로컬에 준비된 Dockerfile의 부모 이미지가 필요하다. 부모의 인덱스와 레이어를 유지하는 Docker 저장소를 사용한다. 아래 배포본 세 개만 빈 디렉터리에 원래 파일명으로 준비한다. MetaCPAN의 SHA-256을 Dockerfile에 고정했다.

- [File-Path-2.23.tar.gz](https://cpan.metacpan.org/authors/id/J/JK/JKEENAN/File-Path-2.23.tar.gz)
- [Module-Load-0.40.tar.gz](https://cpan.metacpan.org/authors/id/B/BI/BINGOS/Module-Load-0.40.tar.gz)
- [CPAN-Meta-YAML-0.022.tar.gz](https://cpan.metacpan.org/authors/id/E/ET/ETHER/CPAN-Meta-YAML-0.022.tar.gz)

저장소 루트에서 `ARCHIVES`에 위 디렉터리의 절대 경로를 지정한다. 빌드 단계에서는 네트워크를 끄고 설치 스크립트를 실행하지 않는다. 스캔은 기존 도구를 사용하므로 Docker 소켓 접근과 Trivy DB 갱신용 네트워크가 필요하다.

```sh
set -eu
base=deploy/ai-integration
out=$(mktemp -d)
tag="hobbytree-item-prep:db-review-$(basename "$out")"
docker build --network none --pull=false --platform linux/amd64 \
  -f "$base/db-hardening/Dockerfile" -t "$tag" "${ARCHIVES:?}"
image=$(docker image inspect --format '{{.Id}}' "$tag")
python3 "$base/scan_item_security.py" --image "$tag" --role db \
  --output "$out/scan" --cache "$out/cache"
python3 "$base/check_db_hardening.py" "$image" "$out/scan"
```

마지막 JSON의 `REVIEW_ONLY`는 신뢰할 수 있는 로컬 빌드의 지정 항목이 일치한다는 뜻이다. 검사기는 부모 레이어, 추가 레이어 수, 실행 설정, 스캔 대상과 시각, 패키지 목록 및 잔여 HIGH·CRITICAL을 대조한다. 추가 레이어의 전체 파일 무결성이나 출처를 증명하지 않는다. 출처가 불명확한 이미지를 실행하지 않는다.

## 확인 범위와 한계

- Perl 5 라이선스의 순수 Perl 파일과 원본 고지를 유지한다. CPAN-Meta-YAML의 LICENSE도 함께 설치한다. 일반 모드와 `-T`에서 로드 경로, 버전과 파일 해시를 확인한다. Debian 원본은 남아 있어 검색 경로 변경이나 직접 로드로 우회할 수 있다.
- `less` 패키지만 제거한다. `login`은 dpkg에 권한 0000을 기록한다. 권한 제한은 패키지 보안 패치와 다르며 특권 사용자의 변경을 막지 못한다.
- 2026-12-15 로컬 Trivy 비교에서 부모 대비 `less`의 MEDIUM 1건만 사라졌다. HIGH 65건과 CRITICAL 1건이 남았다. 기존 검토 기한은 2026-12-16 09시 한국 시간까지다. 만료되거나 결과가 달라지면 다시 검사하고 차이를 검토한다.
- 이 후보의 ECR 검사는 미실시 상태다. 부모의 ECR 결과를 승계하지 않는다. 게시, 독립 백업과 복구 검증, 운영 전환은 별도 승인 대상이다. CI의 합성 테스트는 실제 이미지 검사와 PostgreSQL 전환·복귀 시험을 대체하지 않는다.
