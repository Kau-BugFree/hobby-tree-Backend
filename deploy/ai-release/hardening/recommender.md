# recommender 호환성 기준

원본 소스 9364bface2638fb62c54edef6782ea58d5d73df9, 기존 이미지 e75b221c6a1a240003065d2e149f80297b8ab17d01f3e4b3c17f1fca5a726d80.

이 서비스는 8000 포트의 무상태 규칙 기반 추천 API다. DB·색인·모델·사용자 세션을 저장하거나 변환하지 않는다. Python 3.11.18, appuser 및 uvicorn app.main:app을 유지한다. 온보딩 설문 버전은 onboarding-2026-10-13이다. 질문·규칙·카탈로그와 엔진 9개 파일을 그대로 사용한다.

rec_probe.py로 실행한 이전 및 교체 이미지에서 /health 200, OpenAPI, 설문과 카탈로그, 기본 추천 및 커피 선호 추천 200, 범위 초과와 올바르지 않은 질문 422를 대조했다. 정렬한 해시 결과 파일(UTF-8, 줄 끝 LF 포함)의 SHA-256은 40f7fef418ca9377f305c5bfaf71d8c4dd19e5cc8f6a322741fc3365c8666e70 이다.

- catalog.json db271194f5e260f5d879bf93b61e92493a299d6147f5f72e6e54d0cfba2ba9f1
- questionnaire.json 2dc0508d4b858d1e299fe752abe585c91209433e76ceba16c8f92f692242d941
- rules.json 730528289688e7a49b8a51c53971eb5a8d0a3d9eb6ca7b95f73468edd0c1fcfc

이 기준은 이미지 내부 패키지 보안 수정에 한해 사용한다. 데이터·응답·상태 저장 또는 계정·마운트·실행 설정이 달라지면 별도 검토한다.
