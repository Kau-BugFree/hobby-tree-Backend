# 코치 런타임 검토 · #507

이전 f3a87a945a90489909a9fc153388623404b8e892ad87e34613092885ef52c5bb, 후보 cca53d8ea94a8090f82725ddcde37286c5ec37ac5f5c17f36cec1fe72bba8e31. 원본 279ea74ed9d54cd5d6f2548b9779b628dbc43350 및 기존 데이터 계약을 유지한다. 이 문서는 기존 모델과 CUDA 스택을 유지하는 이번 전환에만 적용한다.

## 확인한 동작

- 운영 이미지의 CUDA 레이어를 그대로 유지했다. torch 2.11.0+cu128, sentence-transformers, 검색용 SQLite FTS5 한글 검색 및 쓰기 거절, 무결성, 신뢰 루트 로드와 zstd를 격리 환경에서 확인했다.
- 이미지의 check_no_gpu.py에서 CUDA 12.8 및 지식 파일, 모형 인코더 지문과 GPU가 없는 환경의 실행 거부를 확인했다. 로컬 GPU 추론을 수행하지 않았다. 운영 전환 시 기존 장비에서 모델과 자산을 다시 검사하고 health 실패 시 이전 digest로 복구한다.
- ECR Basic 0건이며 reviewedFindings는 비워 둔다. Trivy 0.77.0에서 OS 20개와 Python 96개 패키지를 검사했고 HIGH·CRITICAL은 0건이었다. Debian의 남은 수정 버전 미표시 항목은 README.md에 기록했다.

## 이번 이미지에 한한 Trivy 검토

사용자 승인 후 2026-12-17 00시 KST까지 24시간 미만으로 한정했다. 다음 3건의 보안 업데이트가 남는다. 버전·호출 경로가 바뀌면 다시 검토한다. ECR 지문이나 배포기의 검증 코드는 완화하지 않는다.

| 항목 | 설치 버전과 영향 검토 |
|---|---|
| CVE-2026-59890 MEDIUM | setuptools 81.0.0의 배포 소스 압축 파일 생성 시 경로 정규화 문제다. 실행 중 sdist나 MANIFEST.in을 처리하지 않는다. |
| GHSA-xmj3-9gf7-h52w LOW | 같은 버전의 Windows 레거시 wheel 설치 경로에 해당한다. 운영체제는 Linux이고 런타임 설치기를 제거했다. |
| CVE-2025-3000 LOW | torch 2.11.0+cu128에서 torch.jit.script 관련 진단이다. 서비스 소스의 직접 호출이 없고 사용자가 제출한 코드나 모델을 컴파일하지 않는다. 전이적 호출 가능성은 남는다. |

수정된 setuptools 84.1.0으로 별도 빌드했으나 pip check가 torch의 setuptools<82 제약 때문에 거부했다. [PyTorch 2.13.0 공식 배포 조합](https://pytorch.org/get-started/previous-versions/)에는 기존 cu128이 없다. 후속 런타임 교체는 CUDA 호환성과 모델·인덱스 지문을 함께 재검증해야 한다.
