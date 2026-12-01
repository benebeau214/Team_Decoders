# Team Decoders 보안 체크리스트

- 점검일은 2026-12-01입니다.
- [GitHub main 기준 커밋 `5e92f33`](https://github.com/benebeau214/Team_Decoders/commit/5e92f33ae185472b6b1cb824ca4f8c859c873c5b)의 소스 ZIP과 코드로 재점검했습니다.
- 기준 커밋의 코드 점검 이후 6번과 9번의 상태를 갱신했습니다. 6번 수정 브랜치에서 로컬 테스트 132개가 통과했습니다. 실제 Anthropic 호출과 배포 설정은 확인하지 않았습니다.

## 점검 결과

- [x] **1. `.env`가 `.gitignore`에 등록되어 있고 일반 `git status`에 나타나지 않는다.**  
  소스 ZIP에는 `.env`가 없습니다. ZIP에서 풀어 만든 임시 Git 저장소에 빈 `.env`를 두고 확인했습니다. `git check-ignore -v -- .env`는 1행의 제외 규칙을 반환했고, 일반 `git status`에는 표시되지 않았습니다. [제외 설정](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/.gitignore#L1)

- [x] **2. 전 팀원의 저장소에서 키·`.env` 커밋 이력이 없다.**  

  - 이혜원은 두 명령 실행 후 일치 커밋이 출력되지 않았습니다. [이혜원 캡처](evidence/이혜원_캡처로그.png)
  - 임채희는 키 검색 결과가 비어 있는 것과 `.env` 검사 명령을 확인할 수 있습니다. `.env` 검사 결과는 앞서 별도 캡처에서 빈 출력으로 확인했습니다. [임채희 캡처](evidence/임채희_캡처로그.png)
  - 김리나는 두 명령 실행 후 일치 커밋이 출력되지 않았습니다. [김리나 캡처](evidence/김리나_캡처로그.png)
  - 오채윤은 두 명령 실행 후 일치 커밋이 출력되지 않았습니다. [오채윤 캡처](evidence/오채윤_캡처로그.png)
  - 최영효는 `git fetch --all --prune`으로 원격 참조를 갱신한 뒤 두 명령을 실행했고, 일치 커밋이 출력되지 않았습니다. 미푸시 커밋도 0건입니다. [최영효 캡처](evidence/최영효_캡처로그.png)


- [x] **3. 코드 전체에서 키 하드코딩 여부를 문자열 검색으로 확인했다.**  
  기준 커밋의 소스 ZIP에 포함된 113개 파일을 대상으로 검색했습니다. 대표 API 토큰, AWS 액세스 키, 개인키 헤더, 긴 비밀값 리터럴 대입 패턴에 일치한 텍스트는 없었습니다. Anthropic 호출부는 환경변수에서 키를 읽습니다. [키 로딩 코드](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/llm_client.py#L102)

- [x] **4. `.env.example`로 팀 설정 형식을 공유하고 있다.**  
  현재 `main`에 템플릿이 추적되고 있습니다. 키 자리에는 예시값을 쓰고, 실제 API 모드와 모델 설정을 제공합니다. [환경변수 템플릿](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/.env.example)

- [x] **5. 업로드 파일 형식·필수 컬럼·용량을 검증한다.**  
  업로더는 CSV를 받으며 로더에서 CSV를 파싱합니다. 파이프라인에서 필수 컬럼을 검사하고 Streamlit 설정은 파일당 최대 업로드 크기를 200MB로 제한합니다. [업로더](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/franchise_checkup/app.py#L149) · [CSV 로더](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/franchise_checkup/data_loader.py#L118) · [필수 컬럼 검사](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/franchise_checkup/pipeline.py#L131) · [용량 설정](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/.streamlit/config.toml#L19)

- [x] **6. 시스템 프롬프트에 인젝션 방어 문구와 데이터 구분자를 적용했다.**  
  Anthropic 요청의 `system` 인자에 인젝션 방어 지침을 적용했습니다. 주석·계약 조항·보고서 분석 데이터에는 각각 구분자를 적용하고 입력 안의 태그를 이스케이프했습니다. GitHub `chaehee` 브랜치의 [수정 커밋 `314b9ca`](https://github.com/benebeau214/Team_Decoders/commit/314b9caf0fa58058ceaff2962d2da4b22f5bf3f2)에서 확인했습니다. `main` 병합 여부는 확인하지 않았습니다.

- [x] **7. LLM 응답을 JSON 파싱과 키 검증 없이 실행·저장·표시하지 않는다.**  
  검토한 보고서·거래·조항 경로는 응답을 JSON으로 읽고 필수 필드와 자료형을 검사합니다. 추출 인용문은 원문과 대조하고, 화면과 세션에는 검사 후 구성한 결과나 실패 안내를 전달합니다. [응답 검증](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/franchise_checkup/llm_tasks.py) · [화면 표시](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/franchise_checkup/app.py#L505)

- [x] **8. RateLimit·Timeout·파싱 실패를 처리하고 사용자에게 안내한다.**  
  실제 API 호출부에는 요청 제한과 타임아웃 예외 처리 및 재시도가 있습니다. 호출이나 파싱에 실패하면 문서 확인 목록 또는 대체 보고서에 안내가 표시되는 경로를 확인했습니다. 요청 제한과 타임아웃에 공통 안내를 사용합니다. [호출 및 재시도](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/llm_client.py#L109) · [대체 보고서](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/franchise_checkup/llm_tasks.py#L250) · [문서 검토 안내](https://github.com/benebeau214/Team_Decoders/blob/5e92f33ae185472b6b1cb824ca4f8c859c873c5b/franchise_checkup/pipeline.py#L260)

- [x] **9. LLM 전송 내용에 개인정보(PII)가 없음을 팀원 2인 이상이 교차 확인했다.**  
  요청자가 알려 준 완료 상태를 반영했습니다.
