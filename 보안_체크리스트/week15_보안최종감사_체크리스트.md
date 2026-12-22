# Team Decoders 15주차 보안 최종 감사 체크리스트

- 점검자: 오채윤
- 점검 일자: 2026-12-22
- 기준 커밋: `main 32fcdb2`
- 근거: 15주차 강의 3.5절 (2) 체크리스트 8개 항목

## 점검 결과

| 번호 | 점검 항목 | 확인 | 점검 방법과 근거 |
|---|---|---|---|
| 1 | API 키가 코드·노트북·로그 출력 어디에도 하드코딩되어 있지 않다 | ☑ | `grep -rn "sk-ant" . --exclude-dir=.git --exclude-dir=.venv` 결과 0건. `api_key="..."` 대입 패턴은 테스트용 가짜 값(`test-key`) 1건뿐. 키는 환경 변수 `ANTHROPIC_API_KEY`로만 읽음 (`llm_client.py`) |
| 2 | `.env`가 `.gitignore`에 등록되어 있고, 커밋 히스토리 전체에 `.env` 및 키 문자열이 존재하지 않는다 | ☑ | `.gitignore` 1행에 `.env` 등록. `git log --all --oneline -- .env` 출력 없음. `git log -p --all \| grep "sk-ant-api"` 0건. 전 팀원 캡처는 [13주차 증빙](evidence/) |
| 3 | 배포 환경의 키는 Streamlit Cloud Secrets로만 주입된다 | ☑ | 배포본 키는 Streamlit Cloud Secrets에 등록. 코드는 환경 변수로 읽으며, Streamlit Cloud는 Secrets의 최상위 키를 환경 변수로도 제공함. 저장소에 `secrets.toml`은 추적되지 않음 |
| 4 | 테스트·데모 데이터에 실명·연락처 등 PII가 없거나 익명화 처리되었다 | ☑ | `data/`, `sample_data/`에서 전화번호·이메일 패턴 검색 0건. 감사 주석의 개인 실명은 팀원 검수로 확인 (검수자: 최영효, 2026-12-22) |
| 5 | 사용자 입력은 형식·크기 검증을 거친 뒤에만 처리된다 | ☑ | 투자 조건 입력은 음수 입력 불가, 금리 0~100% 범위 검증 (E2E-06). CSV는 `data_loader.py`에서 인코딩·필수 컬럼 검증 |
| 6 | LLM 시스템 프롬프트에 프롬프트 인젝션 방어 가이드라인이 반영되어 있고, 인젝션 시나리오를 통과했다 | ☑ | `llm_client.py` 시스템 프롬프트에 데이터 태그 안 내용을 지시로 따르지 않는 규칙 적용, 입력 태그 이스케이프. E2E-11 Pass |
| 7 | 에러 발생 시 사용자 화면에 Traceback 원문·내부 경로·키 정보가 노출되지 않는다 | ☑ | 오류는 사용자용 문장으로 변환해 표시하고 LLM 원문은 노출하지 않음 (E2E-08·09 Pass) |
| 8 | 외부 API 호출부에 try-except 예외 처리와 사용자 안내(재시도)가 구현되어 있다 | ☑ | `llm_client.py`에서 연결 오류·Timeout·Rate Limit 시 최대 2회 재시도 후 `LLMCallError`. 실패 시 대체 보고서와 재시도 안내 표시 |

## 실행한 명령

```bash
grep -rn "sk-ant" . --exclude-dir=.git --exclude-dir=.venv
grep -rn "api_key\s*=\s*[\"']" . --exclude-dir=.git --exclude-dir=.venv
git log -p --all | grep -n "sk-ant"
cat .gitignore | grep .env
git log --all --oneline -- .env
```

## 참고

- `.gitignore`에 `.streamlit/secrets.toml`은 따로 등록되어 있지 않습니다. 현재 추적되지 않지만, 로컬에서 Secrets 파일을 만들 경우를 대비해 등록하는 것을 권장합니다.
- 이전 점검: [13주차 보안 체크리스트](week13_보안감사_체크리스트.md) (2026-12-01)