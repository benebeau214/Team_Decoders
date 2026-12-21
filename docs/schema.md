# 파이프라인 입출력 스키마

`franchise_checkup/pipeline.py`의 진입 함수 `run_checkup`이 받는 입력과 돌려주는 결과의 구조를 정리한 문서입니다.
화면(`app.py`)과 통합 테스트(`tests/test_pipeline.py`)는 모두 이 함수를 호출합니다.

## 1. 전체 흐름

```
사용자 입력 + CSV 5종
  → 공통 기준연도 선택 (본사 재무 ∩ 정보공개서)
  → 재무 비율·계약 해지율 계산 → 위험 신호 판정        (signals.py)
  → 자료 최신성 경고
  → 문서 검토: LLM 추출 + 교차 점검                    (llm_tasks.py, signals.py)
  → 투자 회수 기간 시뮬레이션                          (data_loader.py, payback.py)
  → 비전문가용 리포트 작성 (LLM)                       (llm_tasks.py)
  → 결과 dict 반환
```

## 2. 함수 시그니처

```python
def run_checkup(
    user_input: dict[str, Any],
    tables: dict[str, pd.DataFrame],
    call_llm: Callable[[str], str] | None = None,
) -> dict[str, Any]
```

## 3. 입력

### 3-1. `user_input`

`data_loader.validate_user_input`으로 검증을 마친 값을 넣습니다. 키가 하나라도 없으면 `PipelineError`가 발생합니다.

| 키 | 타입 | 설명 |
|---|---|---|
| `brand` | str | 브랜드명 |
| `region` | str | 지역명 (지역 평균 매출 선택에 사용) |
| `monthly_rent` | float | 월 임대료 (만원) |
| `key_money` | float | 권리금 (만원) |
| `loan_amount` | float | 대출금 (만원) |
| `loan_rate` | float | 대출 금리(%) |
| `user_type` | str | `"예비"` 또는 `"기존"` (리포트 관점) |

### 3-2. `tables`

`load_tables(root)` 또는 `load_tables_from_uploads(uploaded_files)`(7절)의 반환값이며, 형식은 `{CSV 파일명: DataFrame}`입니다. 필수 컬럼이 빠지면 `PipelineError`가 발생합니다.
필수 파일 목록(`CSV_NAMES`)과 필수 컬럼(`REQUIRED_COLUMNS`)은 `data_loader.py`에 정의된 값을 기준으로 합니다.

| 파일 | 필수 컬럼 |
|---|---|
| `hq_financials.csv` | brand, year, total_liabilities, total_equity, capital_stock, revenue, operating_income |
| `franchise_disclosure.csv` | brand, year, startup_cost, avg_annual_sales, stores_begin, contract_terminated, contract_ended, related_party, relationship, transaction_type, amount |
| `region_sales.csv` | brand, year, region, avg_annual_sales |
| `audit_notes.csv` | brand, year, note_text |
| `disclosure_clauses.csv` | brand, year, clause_text |

### 3-3. `call_llm`

`prompt(str) → response(str)` 형태의 함수입니다. 생략하면 `llm_client.llm_call`을 씁니다.
환경변수 `USE_MOCK`이 `true`(기본값)이면 실제 API를 부르지 않고, `[MOCK]` 표시가 붙은 고정 응답을 돌려줍니다.

## 4. 출력 (반환 dict)

| 키 | 타입 | 설명 |
|---|---|---|
| `user_input` | dict | 입력값 사본 |
| `year` | int | 선택된 공통 기준연도 |
| `year_summary` | dict | `financial_latest`, `disclosure_latest`, `selected` (각각 int 또는 None) |
| `fin_row` | dict | 기준연도의 본사 재무 행 |
| `disc_row` | dict | 기준연도의 정보공개서 행 |
| `ratios` | dict | `debt_ratio`, `op_margin` (float 또는 None), `capital_status` (`"정상"`, `"부분잠식"`, `"완전잠식"`, `"NA"`) |
| `termination_rate` | float \| None | 계약 해지율(%) |
| `signals` | list[dict] | 위험 신호. 각 항목은 `item`, `value`, `level`, `reason` |
| `freshness` | list[str] | 자료 최신성 경고 문장 |
| `review_flags` | list[dict] | 사용자가 확인해야 할 항목. 각 항목은 `issue`, `evidence` (불리한 조항에는 `quote`도 있음) |
| `audit_text` | str \| None | 감사보고서 주석 원문 |
| `clause_text` | str \| None | 계약 조항 원문 |
| `avg_sales_info` | dict \| None | `value`(평균 매출), `basis`(지역명 또는 `"전국"`) |
| `payback_df` | DataFrame \| None | 컬럼: `scenario`, `monthly_cash_flow`, `payback_months`, `uncertain` |
| `report` | dict \| None | `summary`(str), `checklist`(list[str]) |
| `warnings` | list[str] | 자료 누락·중복 등 진행 중 수집된 경고 |

## 5. 예외와 부분 실패

### 분석을 중단하는 경우 (`PipelineError` 발생)

다음 경우에는 `PipelineError`가 발생합니다. `error.warnings`에는 중단 전까지 모은 경고가 담깁니다.

- 분석 모듈 import 실패
- `user_input`이 dict가 아니거나 키가 누락된 경우
- 테이블 또는 필수 컬럼이 없는 경우
- 선택한 브랜드의 본사 재무 또는 정보공개서 자료가 없는 경우
- 두 자료의 공통 기준연도가 없는 경우
- 기준연도 행이 없거나 여러 개인 경우

### 중단하지 않고 계속 진행하는 경우

| 실패 단계 | 처리 |
|---|---|
| 감사보고서·계약 조항 자료 없음 | `review_flags`에 "자료 누락" 항목 추가 |
| LLM 추출 실패 또는 교차 점검 실패 | `review_flags`에 "확인 필요" 또는 "실패" 항목 추가 |
| 투자 회수 기간 계산 실패 | `payback_df = None`, `review_flags`에 항목 추가 |
| 리포트 생성 실패 | `report = None` |

## 6. 명령줄 실행

```powershell
python -m franchise_checkup.pipeline --brand <브랜드> --region <지역> --user-type 예비
```

인자를 생략하면 공통 브랜드와 지역 중 첫 번째 값을 씁니다.

## 7. CSV 업로드 입력 (11주차, Streamlit 화면용)

화면(`app.py`)은 사용자가 올린 CSV를 `data_loader.load_tables_from_uploads`로 읽어 `tables`를 만든 뒤 `run_checkup`에 넘깁니다.

```python
from franchise_checkup.data_loader import DataLoadError, load_tables_from_uploads

tables = load_tables_from_uploads(uploaded_files)  # → run_checkup(user_input, tables)
```

### 7-1. 입력과 반환

| 항목 | 내용 |
|---|---|
| 입력 | `uploaded_files`: Streamlit `UploadedFile` 목록 (`st.file_uploader(..., accept_multiple_files=True)`의 반환값) |
| 읽는 방식 | 필수 CSV 5종을 UTF-8로 먼저 읽고, 실패하면 `seek(0)`으로 파일 포인터를 처음으로 되돌린 뒤 CP949로 다시 읽음 |
| 반환 | 기존 `load_tables()`와 같은 `dict[str, pandas.DataFrame]` (키는 3-2절의 파일명 5개) |
| 기준 목록 | `data_loader.py`의 `CSV_NAMES`, `REQUIRED_COLUMNS` |

### 7-2. 예외 (`DataLoadError`)

아래 경우는 모두 `DataLoadError`가 발생하며, 오류 메시지에 **파일명과 원인**을 넣습니다. 화면은 이 메시지를 `st.error`로 보여 주고 분석을 멈춥니다.

| 경우 | 메시지 |
|---|---|
| 필수 파일 누락 | `필수 파일이 누락되었습니다: audit_notes.csv, region_sales.csv` (빠진 파일을 한 번에 모두 표시) |
| 같은 파일명 중복 | `hq_financials.csv 파일이 중복 업로드되었습니다.` |
| 빈 파일 | `region_sales.csv 파일이 비어 있습니다.` |
| 디코딩 실패 | `franchise_disclosure.csv 파일을 UTF-8 또는 CP949로 읽을 수 없습니다.` |
| CSV 형식 오류 | `franchise_disclosure.csv CSV 형식이 올바르지 않습니다.` |
| 필수 열 누락 | `hq_financials.csv에 필수 열 'total_liabilities'가 없습니다.` |

메시지는 `data_loader.py`(PR #24) 구현 기준입니다. 파일명 부분은 실제 업로드한 파일 이름으로 바뀝니다.

### 7-3. 검증용 데이터셋

수동 검증 3개 시나리오에 쓰는 데이터셋은 `sample_data/`에 있습니다. 구성과 확인 방법은 `sample_data/README.md`를 참고하세요.

## 문서 검토 결과 반환 구조 (review_flags)

기존 목록 구조와 `issue`(사용자용 제목), `evidence`(사용자용 근거),
`quote`(원문 인용, 선택)를 유지한다. 문서 관련 항목에는 다음 구조화 필드를
추가하며, UI는 `kind`를 우선 사용한다. 기존 테스트용 응답과 재무·계약 현황의
레거시 플래그는 기존 필드로 처리할 수 있다.

| kind | 추가 필드 | 의미 |
| --- | --- | --- |
| `related_party_transaction` | `source`, `related_party`, `relationship`, `transaction_type`, `amount`, `quote` | 감사보고서에서 추출·검증된 거래 정보 |
| `document_comparison` | `comparison_type`, `field`, `audit_deals`, `disclosure_deal`, `audit_value`, `disclosure_value` | 비교 대상과 비교 결과 |
| `contract_clause` | `source`, `clause_type`, `explanation`, `quote` | 정보공개서 계약 조항 검토 |
| `document_notice` | `source`, `status`, `accepted_count`·`rejected_count`(선택) | 추출 실패, 부분 성공, 자료 누락 등 분석 한계 |

`comparison_type`은 `audit_only_party`, `disclosure_only_party`,
`ambiguous_match`, `scope_difference`, `not_comparable`, `missing_audit_field`,
`missing_disclosure_field`, `value_difference` 중 하나다. `field`는
비교 대상 필드명이며, `audit_deals`는 실제 비교 후보 목록,
`disclosure_deal`은 정보공개서 행(없으면 null)이다.
거래 스냅샷에는 거래처·관계·유형·금액·원문과 아래의 선택적 표 근거를 포함한다.

| 필드 | 의미 |
| --- | --- |
| `amount_unit` | 확인된 원문 단위(원, 천원 등); 확인되지 않으면 빈 문자열 |
| `amount_period` | 당기, 전기, 당기말, 전기말 중 원문에서 확인된 기준; 모르면 빈 문자열 |
| `table_kind` | 기간 중 거래(`transaction`) 또는 잔액(`balance`); 미확인 시 빈 문자열 |
| `current_amount`, `previous_amount` | 대응하는 금액의 원문 표기; '-'는 원문 그대로이며 0으로 변환하지 않음 |
| `context_quote`, `row_quote` | 표 제목·단위·열 제목·필요한 행의 원문 발췌(비연속 가능) 및 실제 거래 행 |

`amount`는 지원하는 당기/전기 표에서는 당기 열의 원문 값, 전기 단독 표에서는 전기 열의 원문 값이다.
다른 표나 일반 문장은 기존 추출값을 보존하되 기간·단위를 추정하지 않는다.
지원되는 원문 표의 행·열·기간·단위가 확인되는 항목을 Python에서 우선 선택한다.
당기 거래, 당기 잔액, 전기만 있는 항목 순으로 선택하고 같은 우선순위에서는 거래 유형별 한 건씩 먼저 선택하고 각 유형 안에서는 원문 순서를 유지한다.
최대 8건의 표시 한도는 유지한다. 검증된 표에서 8건을 확보하면 다른 구간의 LLM 추출은 수행하지 않으며, 그보다 적으면 나머지 후보를 LLM으로 보완한다. 보완 추출 실패 시 이미 확인한 표 항목은 유지한다.
전체 거래 목록이나 완전한 추출을 보장하지 않는다.
거래 유형이 열 제목에 있는 표는 명시된 기간·하위 열과 데이터 칸 수가 일치할 때 지원한다. 거래처가 열 제목에 있는 단일 그룹 표는 명시된 합계가 개별 금액 합과 일치하는 경우만 지원하며, 관계 그룹의 너비가 유실된 경우 관계를 추정하지 않는다. 복합 통화·복합 잔액 표 등 안전하게 대응할 수 없는 경우에는 표 근거를 미확인으로 둔다.

`scope_difference`는 같은 거래처이지만 거래 유형이 대응하지 않는 경우로, 금액 불일치로 판정하지 않는다.
감사보고서 금액의 기준이 검증되더라도 현재 정보공개서 CSV에는 금액의 기준 기간·집계 범위가 별도로 없으므로 직접 금액 비교를 보류한다.
기존 형식의 mock/저장 데이터는 호환한다.

`source`는 audit / clause / comparison 중 해당 출처이며, status는 내부 상태
코드다. 사용자 화면에는 issue/evidence 등 사용자용 문장만 표시한다.
맞춤 보고서 입력에도 기존 사용자용 필드만 전달하여 내부 분류 코드가 근거로
노출되지 않도록 한다. 자동 비교 결과는 실제 거래 불일치나 위법성을 확정하지 않는다.

### 분석 설명 및 확인 질문

- 거래 및 비교 플래그에 `impact`(가맹점 운영과의 잠재적 관련성), `questions`(확인 질문)를 추가한다.
- 비교 플래그의 `explanation`은 확인된 정보와 비교 불가 사유를 구분한다. `comparison_reasons`는 내부 이유 코드 목록이며 UI 및 맞춤 보고서 근거에는 코드 자체를 노출하지 않는다.
- 거래 유형이 정확히 일치하지 않는 경우 `audit_deals`에는 명시적 주제 연관성이 있는 후보만 담는다. 빈 후보 목록도 동일 거래처 존재를 부정하지 않는다. 후보는 동일 거래 또는 금액의 대응을 확정하지 않는다.
- 계약 조항은 최대 480자의 연속 원문을 인용하고 설명의 근거가 함께 확인되도록 요청한다. 위약금·위약벌·손해배상 등 명시적 주장과 위반 없이 책임이 발생한다는 일부 표현은 원문 인용에 근거가 없으면 제외한다. 다만 위반·미이행 조건과 금액 지급 의무가 원문에 명시된 경우 확인되지 않은 위약금 등의 명칭 대신 중립적인 금액 지급 확인 문구를 사용한다. 동일 유형의 서로 다른 조항도 최대 8건 범위에서 폭넓게 검토한다. 모든 의미적 일치가 자동 검증되는 것은 아니다. 판매가격 제한만 있는 인용은 구매 강제로 분류하지 않는다.
- 계약 조항 인용은 원문과 정확히 일치하는 경우를 우선 사용하고, 공백·줄바꿈만 다른 경우에는 유일한 연속 원문으로 복원한다. 숫자·영문 토큰이 합쳐지거나 분리되는 경우, 후보가 여러 곳에 있는 경우, 복원된 인용이 길이 제한을 초과하는 경우에는 제외한다. 원문과 설명 근거 검증의 제외 사유는 원문이나 LLM 응답을 기록하지 않고 유형별 건수로 로그에 남긴다. 기존 반환 형식은 유지한다.
- 계약 조항 추출 응답은 선택적으로 `questions: [{basis, question}]`을 받는다. 질문의 인용 표현과 숫자·형식을 확인하고, 유효한 질문만 조항의 `questions: list[str]`로 전달한다. 질문 누락·오류는 유효한 조항 자체를 폐기하지 않으며 원문 키워드 기반 질문으로 대체한다.
- 질문은 추가 확인을 위한 제안이며, 자동 검증은 인용 및 형식 일치만 보장한다. 사실과 가능성을 구분한다.

### 세션 내 브랜드 진단 재사용

- `session_state.diagnosis_cache`는 브랜드별 공통 진단(재무 신호, 문서 추출·비교, 계약 조항 및 분석 한계)을 저장한다. 같은 세션에서 A → B → A로 이동하면 A의 저장된 진단을 복원한다.
- 투자 조건과 계산 결과는 기존처럼 현재 조건을 기준으로 관리하며, 보고서는 독립적인 기존 조건별 캐시를 사용한다.
- 전체 진단 실패는 브랜드 캐시에 저장하지 않는다. 문서 분석의 일부 실패가 포함된 유효한 진단은 경고와 함께 재사용하며, 명시적인 재시도로 갱신할 수 있다. 재진단 시에는 해당 브랜드의 맞춤 보고서 캐시도 무효화한다.
- 데이터 재로딩 또는 데이터 경로·프리뷰/모의 모드·모델 설정 변경 시 두 캐시를 초기화한다. 캐시는 사용자 세션 전용이며 새 세션, 새로고침으로 세션이 종료되는 경우 또는 서버 재시작 이후의 영구 저장은 지원하지 않는다.
