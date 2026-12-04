# Spotless 의존성 설정 충돌 회귀 검증

## 확인한 원인과 한계

`b208bad`의 [Docker CI 실패](https://github.com/Kau-BugFree/hobby-tree-Backend/actions/runs/47268596518)는
포맷 위반이 아니라 `spotless865488016` configuration 중복 등록이다.
`mavenCentral()`은 이미 선언돼 있다. 상위 오류의 저장소 추가 안내는 여러 예외를 감싸는
일반 메시지이므로 이 메시지만으로 저장소나 네트워크 장애를 판단하지 않는다.

[Spotless 8.0.0의 GradleProvisioner](https://github.com/diffplug/spotless/blob/gradle/8.0.0/plugin-gradle/src/main/java/com/diffplug/gradle/spotless/GradleProvisioner.java)는
의존성 요청에서 만든 고정 이름으로 configuration을 생성한다. 같은 이름이 남아 있는
상태에서 다시 생성하면 CI와 같은 예외가 발생한다. 원래 runner에서 최초 설정 생성 뒤
재진입하게 된 정확한 계기까지 확정한 것은 아니다.

8.5.0의 공식 [수정 #2929](https://github.com/diffplug/spotless/pull/2929)는
이 경로를 `detachedConfiguration`으로 바꾼다. 이 수정이 포함된 8.5.1을 사용하고,
Java 포맷터는 기존 `google-java-format 1.28.0`으로 명시한다. 이 버전의
`removeUnusedImports()`도 같은 포맷터 버전을 사용한다. Gradle·Java 버전과 앱 의존성은
바꾸지 않으며 포맷 검사·테스트를 생략하거나 실패를 성공 처리하지 않는다.

## 실행과 기대 결과

Java 21과 Python 3.9 이상에서 실행한다.

```sh
python3 scripts/ci/verify-spotless-provisioning.py
```

이미 플러그인·포맷터가 캐시되어 있으면 `--offline`을 사용할 수 있다.
저장소의 Gradle wrapper와 `build.gradle` 포맷 설정을 사용하되, 실행 대상은
`build/spotless-provisioning-regression` 아래에 생성한 임시 Java 프로젝트뿐이다.

- 실패 로그와 동일한 configuration 이름을 선점한 상태에서도 정상 포맷 검사 성공
- 같은 fixture를 다시 실행해 의존성 재해석 성공
- 잘못된 포맷은 실제 포맷 위반으로 실패
- fixture에만 `spotlessApply` 실행 후 미사용 import 제거·기존 예상 포맷과 일치
- 수정된 fixture의 최종 포맷 검사 성공

8.0.0에서는 첫 항목이 동일한 중복 configuration 예외로 실패한다. 이것은 충돌 조건을
주입하는 회귀 시험이며 원래 CI runner의 전체 발생 과정을 재현했다는 의미는 아니다.
각 로그는 `build/spotless-provisioning-regression/logs`에 남고 임시 소스는 정리된다.
운영 Secret·AWS·DB·외부 AI를 사용하지 않는다. CI에는 별도 필수 실행 step으로 포함하며
뒤의 이미지 빌드·격리 통합 검증은 이 검사가 성공한 뒤 진행된다.
