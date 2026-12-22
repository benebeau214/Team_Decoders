# Team Decoders - 프랜차이즈 본사 재무 건강검진

공시 자료를 바탕으로 프랜차이즈 본사의 재무 상태와 계약 관련 확인 사항을
비전문가도 이해하기 쉽게 보여 주는 Streamlit 대시보드입니다. 예비 가맹점주가
계약 전에 본사의 재무 위험 신호, 예상 투자금 회수 기간, 문서에서 확인해야 할
사항을 한 번에 검토할 수 있도록 돕습니다.

이 서비스는 가맹 여부를 추천하거나 법률·투자 판단을 대신하지 않습니다.
점주가 계약 전에 본사에 확인할 질문을 근거와 함께 정리해 줍니다.

## 목차

1. [배포 앱](#배포-앱)
2. [주요 기능](#주요-기능)
3. [처리 흐름](#처리-흐름)
4. [팀원 역할](#팀원-역할)
5. [저장소 구조](#저장소-구조)
6. [입력 데이터](#입력-데이터)
7. [설치 및 실행](#설치-및-실행)
8. [테스트와 검증](#테스트와-검증)
9. [보안](#보안)
10. [문서](#문서)
11. [현재 범위와 제한](#현재-범위와-제한)
12. [주차별 개발 기록](#주차별-개발-기록)

## 배포 앱

[Streamlit 앱 열기](https://teamdecoders-jejavchdn3bbqbfmeazh7y.streamlit.app/)

파일 업로드나 로그인 없이 접속하면 바로 브랜드를 선택해 사용할 수 있습니다.
팀원이 아닌 기기에서 정상 흐름 1건을 완주하는 배포 후 스모크 테스트(E2E-12)를
마쳤습니다.

## 주요 기능

- **본사 재무 신호 진단**: 지원 브랜드 9개 중 하나를 고르면 부채비율,
  영업이익률, 자본잠식 여부를 계산하고 `검토 필요도: 낮음·보통·높음`으로
  표시합니다. 한국은행 기업경영분석의 업종 종합값을 비교 기준으로 쓰며,
  적용 업종·기준연도·출처를 함께 안내합니다.
  - 상대 비교만으로는 최대 `보통`까지만 부여하고, `높음`은 영업손실·자본잠식처럼
    확인된 사실에만 부여합니다.
  - 자료가 빠진 지표가 있으면 `낮음`으로 추정하지 않고 `자료 확인 필요`로
    표시합니다.
- **계약 현황**: 3개년 계약 종료·해지 현황을 판정 없이 사실값으로 보여 줍니다.
- **투자금 회수 기간 시뮬레이션**: 창업 예정 지역, 월 임대료, 영업 권리금,
  창업 대출금, 대출 금리를 입력하면 보수·평균·낙관 시나리오별 월 현금흐름과
  원금 회수 예상 기간을 계산합니다.
  - 회수 대상 투자비는 창업비용과 권리금의 합입니다.
  - 회수 가능·장기 회수·회수 불가를 구분해 표시합니다.
  - 조건을 바꾸면 회수 기간 계산만 다시 실행하고 브랜드 진단과 LLM은 다시
    호출하지 않습니다.
- **지역 매출 기준 선택**: 선택한 지역의 가맹점 평균매출을 사용하고, 해당
  지역 데이터가 없으면 전국 평균을 사용하며 그 사실을 표시합니다.
- **문서 확인 목록**: 감사보고서 주석의 특수관계자 거래와 정보공개서의
  불리한 계약 조항을 원문 인용과 함께 추출하고, 두 문서의 내용을 교차
  점검합니다. 감사 주석 표는 Python이 먼저 추출하고, 필요할 때만 LLM으로
  보완합니다.
- **AI 맞춤 보고서**: 버튼을 눌렀을 때만 LLM을 호출해 브랜드 공통 확인
  사항과 개인 투자 부담을 나누어 해설하고, 본사에 확인할 질문을 제시합니다.
  LLM 호출이나 응답 파싱이 실패하면 같은 화면에 같은 구조의 규칙 기반 대체
  보고서를 보여 줍니다.
- **입력 검증**: 월 임대료 음수 입력을 막고 금리는 0~100% 범위를 벗어나면
  안내합니다. CSV는 UTF-8·CP949 인코딩과 파일별 필수 컬럼을 검증합니다.

## 처리 흐름

1. 앱이 시작되면 저장소의 실제 데이터 5종과 내부 기준자료 2종을 자동으로
   불러옵니다.
2. 파일 인코딩과 필수 컬럼을 검증하고 DataFrame으로 읽습니다.
3. 사용자가 브랜드를 선택하면 재무 신호와 계약 현황을 계산하고 검토 필요도를
   판정합니다. 감사 주석·계약 문서 확인 목록도 이때 만듭니다.
4. 예비 가맹점주가 지역·투자 조건을 입력하면 시나리오별 투자금 회수 기간을
   계산합니다.
5. 사용자가 보고서 생성 버튼을 누르면 Python이 만든 근거 목록을 바탕으로
   LLM이 근거를 골라 해설과 확인 질문을 작성합니다. 원본 수치는 Python
   결과를 기준으로 검증합니다.
6. 결과 표, 차트, 원문 인용, 맞춤 보고서를 화면에 표시하고
   `st.session_state`에 저장해, 같은 브랜드·같은 조건에서는 다시 계산하거나
   다시 호출하지 않습니다.

숫자 계산과 판정은 Python 함수가 맡고, LLM은 문서 추출 보완과 해설만
맡습니다. 그래서 LLM이 원본 수치나 판정 결과를 바꿀 수 없습니다.

## 팀원 역할

### 최종(15주차) 역할

| 이름 | 담당 영역 | 주요 파일 |
|---|---|---|
| 김리나 | 실제 데이터·한국은행 기준자료 연결 | `data/`, `data_loader.py`, `pipeline.py` |
| 오채윤 | 브랜드 진단 분리·검토 필요도 구현 | `signals.py`, `pipeline.py` |
| 최영효 | 투자 시뮬레이션 독립 실행 | `payback.py`, `pipeline.py` |
| 임채희 | AI 맞춤 보고서·LLM 문서 추출 | `llm_tasks.py` |
| 이혜원 | Streamlit 통합·상태 관리·UI·배포 검증 | `app.py`, `app.css`, `ui_state.py`, `ui_backend.py` |

세부 작업, 완료 기준, 담당자별 Plan B는
[최종 설계 문서 부록 A](docs/최종설계문서.md#a-15주차-역할-분담표와-plan-b)에
있습니다.

### 백엔드 모듈 개발 담당(9~10주차)

| 이름 | 모듈 | 담당 함수 |
|---|---|---|
| 김리나 | `data_loader.py` | 데이터 적재·인코딩·입력값 검증 함수 3개 |
| 오채윤 | `payback.py` | `calc_payback_months`, `simulate_payback` |
| 최영효 | `signals.py` | `calc_financial_ratios`, `calc_termination_rate`, `judge_risk_signals` |
| 임채희 | `signals.py`, `llm_tasks.py` | `cross_check_documents`, `extract_unfavorable_clauses`, `extract_related_party_deals` |
| 이혜원 | `llm_tasks.py` | `write_report`와 보조 함수 |

각 팀원의 AI 활용 과정은 [ai_log/](ai_log/)에 개인별로 기록했습니다.

## 저장소 구조

```text
Team_Decoders/
├── franchise_checkup/
│   ├── assets/brand_logos/   # 첫 화면 브랜드 로고
│   ├── app.py                # Streamlit 화면과 사용자 입력·결과 표시
│   ├── app.css               # 화면 공통 스타일
│   ├── ui_state.py           # session_state 저장·재사용 규칙
│   ├── ui_backend.py         # 화면과 백엔드 연결
│   ├── data_loader.py        # CSV 적재, 인코딩 및 입력값 검증
│   ├── pipeline.py           # 전체 분석 파이프라인 조정
│   ├── signals.py            # 재무·계약 신호 계산과 검토 필요도 판정
│   ├── payback.py            # 투자금 회수 기간 시뮬레이션
│   ├── audit_table.py        # 감사보고서 주석 표 추출
│   ├── document_guidance.py  # 문서 확인 안내 문구
│   └── llm_tasks.py          # 문서 추출 및 AI 맞춤 보고서 생성
├── data/                     # 실제 브랜드 CSV와 한국은행 기준자료
├── sample_data/              # 정상·CP949·필수 컬럼 누락 검증용 데이터
├── prompts/                  # LLM 작업별 프롬프트 템플릿
├── tests/                    # 모듈 및 통합 테스트
├── docs/                     # 최종 설계 문서, 스키마, 검증 기록·스크린샷
├── ai_log/                   # 팀원별 AI 활용 기록
├── 보안_체크리스트/          # 주차별 보안 점검 기록
├── 제출_체크리스트/          # 주차별 제출 체크리스트
├── .streamlit/config.toml    # Streamlit 테마·업로드 설정
├── llm_client.py             # mock/실제 LLM 호출을 분기하는 계층
├── requirements.txt          # Python 의존성
├── design_doc_v1.md          # 문제 정의와 초기 설계 문서
└── flowchart.png             # 처리 흐름도
```

## 입력 데이터

앱은 다음 5개 CSV와 내부 기준자료 2개를 사용합니다. 모두 `data/`에 있으며
앱 시작 시 자동으로 불러옵니다.

| 파일 | 내용 |
|---|---|
| `hq_financials.csv` | 브랜드별 본사 재무 정보 |
| `franchise_disclosure.csv` | 브랜드별 정보공개서와 가맹점 현황 |
| `region_sales.csv` | 시도별 가맹점 평균매출 |
| `audit_notes.csv` | 감사보고서 특수관계자 거래 주석 발췌 |
| `disclosure_clauses.csv` | 정보공개서 계약 조항 발췌 |
| `brand_industry_map.csv` | 브랜드별 비교 업종 매핑 (내부 기준자료) |
| `bok_benchmarks.csv` | 한국은행 기업경영분석 업종 종합값 (내부 기준자료) |

- 지원 브랜드 9개: 공차, 컴포즈커피, 도미노피자, 투썸플레이스, 이디야커피,
  메가MGC커피, 빽다방, 카페베네, 명륜진사갈비
- 원천 데이터에는 더리터를 포함한 10개 브랜드가 있습니다. 더리터는 비교 업종
  근거가 불확실해 조사 기록만 보존하고 앱의 선택 목록과 판정에서 제외했습니다.
- 금액 단위는 만원입니다. 결측값은 자료 없음 또는 미공시를 뜻하며 0으로
  바꾸지 않습니다.

`sample_data/`에는 다음 검증 시나리오가 있습니다.

- `utf8_normal/`: 정상적인 UTF-8 CSV
- `cp949_normal/`: CP949 인코딩 CSV
- `missing_column/`: 필수 컬럼이 누락된 CSV

자세한 내용은 [실제 데이터 안내](data/README_real_data.md),
[업종 매핑·기준자료 안내](data/README_industry_mapping_and_benchmarks.md),
[데이터 스키마](docs/schema.md)를 참고하세요.

## 설치 및 실행

Python 환경에서 저장소 루트로 이동한 뒤 실행합니다.

```powershell
python -m pip install -r requirements.txt
python -m streamlit run franchise_checkup/app.py
```

앱을 실행하면 브라우저에서 기본 데이터가 자동으로 로드됩니다. 브랜드를
선택하고, 예비 가맹점주라면 지역과 투자 조건을 입력한 뒤 맞춤 보고서를
생성합니다. 명령줄 파이프라인은 다음과 같이 실행할 수 있습니다.

```powershell
python -m franchise_checkup.pipeline
```

### LLM 모드 설정

기본값은 데모용 mock 모드이며, mock 응답에는 `[MOCK]` 표시가 붙습니다.
실제 Claude API를 쓰려면 `.env.example`을 복사해 `.env`를 만들고 값을
채웁니다.

```text
ANTHROPIC_API_KEY=발급받은 키
USE_MOCK=false
ANTHROPIC_MODEL=claude-haiku-5-5
```

배포본은 Streamlit Community Cloud의 Secrets에 같은 키를 등록해 사용합니다.

## 테스트와 검증

전체 테스트 실행:

```powershell
python -m pytest tests/ -q
```

주요 모듈만 선택해서 실행:

```powershell
python -m pytest tests/test_data_loader.py tests/test_payback.py tests/test_signals.py -v
```

| 검증 | 결과 | 기록 |
|---|---|---|
| pytest 자동 테스트 | `main 32fcdb2` 기준 **447개 전체 통과** | [tests/pytest_result_final.txt](tests/pytest_result_final.txt) |
| 수동 E2E 시나리오 | E2E-01~12, **12개 모두 Pass** | [docs/e2e_final_record.md](docs/e2e_final_record.md) |
| 15주차 팀 간 교차 테스트 | 이슈 목록과 조치 내역 | [docs/cross_test_week15.md](docs/cross_test_week15.md) |

수동 E2E는 정상 흐름, 경계·오입력, 외부 장애(LLM 오류·Timeout·JSON 오류),
상태 유지, 프롬프트 인젝션, 배포 스모크를 모두 포함합니다. 시나리오의 입력과
기대 결과는 [최종 설계 문서 5.2](docs/최종설계문서.md#52-수동-e2e-시나리오-점검표)에
있습니다.

## 보안

- API 키는 코드·문서·로그에 적지 않고 환경 변수 또는 Streamlit Secrets로만
  주입합니다.
- `.env`는 `.gitignore`로 추적에서 제외하며, 전체 커밋 이력에서 키 패턴과
  `.env` 커밋이 없음을 확인했습니다.
- LLM 시스템 프롬프트에 데이터 태그 안의 문장을 지시로 따르지 않는 규칙을
  적용하고, 추출 인용문은 원문과 대조합니다.
- 오류가 나면 Traceback이나 LLM 원문 대신 사용자용 안내와 대체 보고서를
  보여 줍니다.

최종 점검 결과는
[15주차 보안 최종 감사 체크리스트](보안_체크리스트/week15_보안최종감사_체크리스트.md)에
있습니다.

## 문서

- [최종 설계 문서](docs/최종설계문서.md): 문제 정의, Scope Lock, 모듈 분해,
  함수 명세, LLM JSON 스키마, 플로우차트, 통합 테스트 시나리오
- [설계 문서 V1](design_doc_v1.md): 문제 정의, 기능 범위, 모듈 설계
- [데이터 스키마](docs/schema.md): CSV 컬럼과 입출력 구조
- [수동 테스트 기록](docs/manual_test.md): 업로드·오류·화면 검증 결과
- [session_state 설계](docs/session_state.md): 상태 저장 항목과 흐름
- [교차 테스트 피드백 반영 기록](docs/FEEDBACK_LOG.md): 12주차 피드백 처리
- [LLM 연동 기록](docs/llm_integration_log.md)
- [프롬프트 목록](prompts/prompt_inventory.md): LLM 작업별 프롬프트 설명
- [AI 활용 기록](ai_log/): 팀원별 프롬프트·검증·수정 기록

## 현재 범위와 제한

- 데이터는 실행 중 DART·공정위에서 자동 수집하지 않고, 팀이 확보·정제한
  CSV를 사용합니다.
- 기존 가맹점주에게는 브랜드 공통 진단만 제공합니다. 개별 점포의 맞춤
  분석에는 실제 매출, 잔여 대출금 같은 별도 입력이 필요해 제외했습니다.
- 브랜드 비교와 후속 질문 챗봇은 Should 범위로 보류했습니다.
- 시나리오별 매출 계수와 이익률은 팀의 가정값이며, 화면에 가정값임을
  표시합니다.
- 입지·상권 분석과 개별 점포 매출 예측은 포함하지 않습니다.
- PDF·이미지 업로드와 OCR, 로그인, 사용자별 결과 저장은 지원하지 않습니다.
- 분석 결과는 참고용이며 법률·투자 판단을 대신하지 않습니다.

---

## 주차별 개발 기록

아래는 각 주차에 작성한 기록입니다. 당시 기준의 내용이므로 현재 구조와 다른
부분은 괄호로 표시했습니다.

### 9~10주차 모듈 테스트 결과

(1) data_loader.py (담당자: 김리나)

pytest를 사용하여 data_loader.py의 백엔드 3개 함수의 정상·경계·예외 테스트를 검증했습니다.

- 테스트 실행 명령어: `python -m pytest tests/test_data_loader.py -v`
- 실행 결과: [tests/data_loader_pytest_result.txt](tests/data_loader_pytest_result.txt)

(2) payback.py (담당자: 오채윤)

pytest를 사용하여 payback.py의 백엔드 2개 함수(calc_payback_months, simulate_payback)의 정상·경계·예외 테스트와 코드 리딩에서 발견한 결함의 회귀 테스트를 검증했습니다.

- 테스트 실행 명령어: `python -m pytest tests/test_payback.py -v`
- 실행 결과: [tests/payback_pytest_result.txt](tests/payback_pytest_result.txt)

(3)-1 signals.py (담당자: 최영효 (yhyhoii))

pytest를 사용하여 signals.py의 백엔드 3개 함수(calc_financial_ratios, calc_termination_rate, judge_risk_signals)의 정상·경계·예외 테스트, 계산→판정 연결 테스트, 코드 리딩에서 발견한 결함(NaN이 "정상"으로 판정됨, 숫자가 아닌 값에서 TypeError 발생)의 회귀 테스트를 검증했습니다.

- 테스트 실행 명령어: `python -m pytest tests/test_signals.py -v`
- 실행 결과: [tests/signals_pytest_result.txt](tests/signals_pytest_result.txt)

(3)-2 signals.py cross_check_documents 관련 (담당자: 임채희 (lch419955-git))

pytest를 사용하여 signals.py의 문서 교차 검증 함수(cross_check_documents)의 정상·경계·예외 테스트를 검증했습니다. 두 문서의 거래 정보가 일치하는 경우, 감사보고서 거래가 없는 경우, 거래 목록에 잘못된 자료형이 전달된 경우의 반환 결과와 예외 처리를 확인했으며, 총 3개 테스트가 모두 통과했습니다.

- 테스트 실행 명령어: `python -m pytest tests/test_signals.py -v`
- 실행 결과: [tests/signals_pytest_result.txt](tests/signals_pytest_result.txt)

(4)-1 llm_tasks.py write_report 관련 (담당자: 이혜원 (hyeonwlee))

pytest를 사용하여 llm_tasks.py의 보고서 생성 함수(write_report)와 보조 함수(_json_safe, _analysis_prompt, _fallback_report)의 정상·경계·예외 테스트 및 공통 LLM mock 연동 테스트를 검증했습니다.

- 테스트 실행 명령어: `python -m pytest tests/test_llm_tasks.py -v`
- 테스트 범위:
  - write_report: 반환 형식, 사용자 유형별 프롬프트 차이, LLM 호출 및 응답 오류 처리, 공통 mock 연동
  - _json_safe: 중첩 자료형 및 DataFrame의 JSON 변환, 빈 DataFrame과 결측값 처리
  - _analysis_prompt: 분석 결과 직렬화, 사용자 유형별 설명 초점, 빈 입력과 결측 입력의 구분
  - _fallback_report: 사용자 유형별 체크리스트, 면책 문구 및 예외 상황 처리
- 실행 결과: [tests/llm_tasks_pytest_result.txt](tests/llm_tasks_pytest_result.txt)

(4)-2 llm_tasks.py extract_unfavorable_clauses, extract_related_party_deals 관련 (담당자: 임채희 (lch419955-git))

pytest를 사용하여 llm_tasks.py의 추출 함수 2개(extract_unfavorable_clauses, extract_related_party_deals)의 정상·경계·예외 테스트를 검증했습니다. 불리한 조항의 유형·원문 인용 추출, 특수관계자 거래의 필드 추출, 추출 결과가 없는 경우의 정상 처리, 빈 입력 시 LLM 호출 생략, 잘못된 JSON 응답의 오류 처리, 원문에 없는 조항 인용의 제외 여부를 확인했습니다.

- 테스트 실행 명령어: `python -m pytest tests/test_llm_tasks.py -v`
- 실행 결과: [tests/llm_tasks_pytest_result.txt](tests/llm_tasks_pytest_result.txt)

### 10주차 교차 리뷰 반영 내역

| # | 리뷰어 | 대상 | 판단 | 이유 | 커밋 | 근거 |
|---|---|---|---|---|---|---|
| A | 강민규 | `llm_tasks.py`의 JSON 파싱 로직 3곳 | 수용 | 파싱 로직을 공통화해 수정 시 동작이 어긋날 위험을 줄임 | `eba07d8` | [오채윤 AI 로그](ai_log/오채윤.md) |
| B | 신동훈 | `signals.py`의 `cross_check_documents()`에 `deals_status` 추가 제안 | 보류 | 호출부에서 정상 추출 0건과 추출 실패를 이미 구분함. 일부 성공 시에는 확보한 거래가 있을 때만 호출하며, 이 조건을 docstring에 명시함 | `86d5728` | [임채희 AI 로그](ai_log/임채희.md) |
| C | 이다현 | `signals.py`의 `value_for` 중복 정의 | 수용 | 두 함수가 공유하는 숫자 검증 규칙을 한곳에서 관리하도록 정리함 | `6b9e13c` | [최영효 AI 로그](ai_log/최영효.md) |

### 10주차 통합 테스트

- 통합 테스트 파일은 [tests/test_pipeline.py](tests/test_pipeline.py)입니다.
- `python -m pytest tests/ -v`로 전체 테스트 122개가 통과했습니다.
- [최종 테스트 결과](tests/pytest_result_week10.txt)
- [파이프라인 fixture 실행 로그](tests/pipeline_run_week10.txt)

### 11주차 Streamlit 화면과 CSV 업로드

강의자료의 `app.py`는 팀 저장소의 `franchise_checkup/app.py`(Streamlit 화면)에,
`backend.py`는 `data_loader.py`, `payback.py`, `signals.py` 등 팀의 데이터 처리·분석
모듈에 해당합니다.

CSV 업로드 기능을 검증하기 위한 데이터셋 3종은
`cp949_normal`, `missing_column`, `utf8_normal`입니다. 앱의 각 업로드 항목에
`hq_financials.csv`, `franchise_disclosure.csv`, `region_sales.csv`,
`audit_notes.csv`, `disclosure_clauses.csv`를 넣어 검증했습니다. 검증용 데이터셋
관련 자세한 사항은 [sample_data/README.md](sample_data/README.md)를 참고하세요.
(14주차 최종 설계에서 사용자 업로드 화면은 제외하고, 실제 데이터를 앱이 자동으로
불러오도록 바꿨습니다. 업로드 검증 함수는 백엔드에 유지합니다.)

#### `st.session_state` 사용 이유

Streamlit은 위젯의 값이 변경될 때마다 앱을 다시 실행하므로, 데이터와 분석
결과가 불필요하게 초기화되거나 반복 처리되지 않도록 `st.session_state`를
활용했습니다. 11주차에는 업로드 파일의 식별값과 DataFrame을 세션에 저장해 같은
파일을 다시 읽지 않도록 했습니다. 최종 버전에서는 브랜드별 진단 결과와 조건별
맞춤 보고서를 세션에 저장해, 같은 브랜드·같은 조건에서는 다시 계산하거나 LLM을
다시 호출하지 않습니다. 투자 조건이 바뀌면 회수 기간 계산만 갱신합니다.

#### 11주차 수동 검증

[수동 검증 결과 및 실행 화면](docs/manual_test.md)에서 정상 CSV, CP949 인코딩 CSV,
필수 컬럼이 누락된 CSV의 실행 결과와 관찰 내용을 확인할 수 있습니다.

### 12주차 교차 테스트 반영

4조에게 받은 피드백 16건 중 7건(B1, B2, B3, U2, U5, U7, U10)을 반영하고,
나머지 9건은 최종 설계에서 처리 방향을 정했습니다.

- 반영 내역과 수정 전후 화면: [docs/FEEDBACK_LOG.md](docs/FEEDBACK_LOG.md)
- 미반영 피드백 처리: [최종 설계 문서 부록 C.3](docs/최종설계문서.md#c3-12주차-교차-테스트-미반영-피드백-처리)

### 13주차 실제 LLM 연동과 보안 점검

- mock 모드와 실제 Claude API 호출을 `llm_client.py`에서 환경 변수로 전환하도록
  구현했습니다.
- API 오류·Timeout·Rate Limit 시 재시도 후 대체 보고서로 전환합니다.
- 보안 점검 결과: [보안_체크리스트/week13_보안감사_체크리스트.md](보안_체크리스트/week13_보안감사_체크리스트.md)

### 14주차 최종 설계

- V1 대비 변경 이력, Scope Lock(Must 3개), 함수 명세, E2E 시나리오 12개를
  [최종 설계 문서](docs/최종설계문서.md)로 정리했습니다.
- 제출 체크리스트: [제출_체크리스트/week14_제출_체크리스트.md](제출_체크리스트/week14_제출_체크리스트.md)

### 15주차 최종 구현과 검증

- 실제 9개 브랜드 데이터와 한국은행 기준자료를 연결하고, 검토 필요도 규칙과
  AI 맞춤 보고서를 구현했습니다.
- 투자 조건 입력을 보증금에서 월 임대료로 바꿨습니다.
- pytest 447개 전체 통과, 수동 E2E 12개 Pass, 보안 최종 감사를 마쳤습니다.
- 제출 체크리스트: [제출_체크리스트/week15_제출_체크리스트.md](제출_체크리스트/week15_제출_체크리스트.md)