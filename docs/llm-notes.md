# LLM 메모

LLM 은 "빈칸 채우기"로만 쓴다 (CLAUDE.md 규칙 4·5·6). 출력은 pydantic 스키마로 고정하고, 레포 전체를 보내지 않고, `mask_text` 를 거친 글만 보낸다. 이 문서는 **제공자(Anthropic·Gemini) 설정과 검증한 사실**을 적는다. 검증하지 못한 것은 "미검증"이라고 적었다.

## 동작 요약

- 제공자는 둘: `anthropic`(Claude), `gemini`(Google). `LLM_PROVIDER` 에 **쉼표로 이은 순서**로 적는다. 앞이 주, 뒤는 자동 대체. 권장값 `anthropic,gemini` (코드 기본값도 같다). 하나만 적어도 된다.
- `LLM_Client.llm_parse(system, prompt, scheme)` 은 그대로다 (스키마 인스턴스를 돌려준다). 호출하는 쪽 코드는 바뀌지 않았다.
- 순서대로 시도하다가 아래 중 하나면 다음 제공자로 넘어간다: 키 없음 · 인증 실패 · 호출 한도 · 서버 오류(5xx·과부하) · 연결/시간 초과 · 거절(안전 차단) · 잘림 · 응답이 스키마에 안 맞음. 전부 실패하면 `LLM_Unavailable` — 호출한 쪽이 잡아서 규칙 기반으로 넘어가는 지금 방식 그대로.
- **키가 없는 Gemini 는 조용히 건너뛴다** (경고 한 줄, 프로세스당 한 번, 키 값은 없음). Claude 는 `ant auth login` 프로파일처럼 코드가 확인할 수 없는 로그인이 있어서 건너뛰지 않고 호출해 본다.
- **쿨다운 60초**: 인증 실패·한도 초과·패키지 없음으로 실패한 제공자는 60초 동안 다시 두드리지 않는다 (서버 오류·거절·잘림·형식 불량은 요청마다 다를 수 있어 쿨다운 없음). 프로세스 메모리에만 있다.
- 누가 답했는지: `LLM_Client.last_provider` / `last_model` (이름만), 또는 `await LLM_Client.llm_parse_with_provider(...)` 가 `(결과, 제공자 이름)` 을 돌려준다. 대체 제공자가 답하면 `wizard.llm` 로그에 `provider=…` 한 줄이 남는다. 프롬프트·키는 로그에 남기지 않는다. 배포 로그 줄에 쓰는 일은 `features/deploys/pipeline.py` 담당이라 아직 안 했다 (위 속성으로 나중에 붙이면 된다).
- 프롬프트는 두 제공자에 **똑같이** 간다 (`llm_prompt_build` = `mask_text`, 한 곳에서 한 번).
- Gemini 는 `google-genai` 를 **처음 쓸 때 불러온다**. 패키지가 없어도 Claude 경로와 시험은 돈다 (그때 Gemini 는 `setup` 실패 → 쿨다운 → 건너뜀).

## 설정 (`.env` 또는 Windows 환경변수)

| 이름 | 뜻 | 기본 |
|---|---|---|
| `LLM_ENABLED` | `false` 면 어떤 제공자도 부르지 않는다 | `true` |
| `LLM_PROVIDER` | 순서 목록 (`anthropic,gemini` / `gemini,anthropic` / 하나) | `anthropic,gemini` |
| `ANTHROPIC_API_KEY` | 선택. 있으면 SDK 에 직접 넘긴다. 없으면 SDK 가 환경변수·`ant auth login` 프로파일에서 찾는다 | 없음 |
| `GEMINI_API_KEY` | 선택. 있으면 SDK 에 직접 넘긴다. 없으면 `GOOGLE_API_KEY` 환경변수 | 없음 |
| `LLM_MODEL_ANTHROPIC` · `LLM_MODEL_GEMINI` | 제공자별 모델 | `claude-opus-5` · `gemini-3.5-flash-lite` |
| `LLM_MODEL` | 옛 설정. **주 제공자**의 모델로만 쓴다. 다른 제공자 이름(예: Gemini 가 주인데 `claude-…`)이면 무시 | 없음 |

- 모델 우선순위: `LLM_MODEL_<제공자>` > (주 제공자일 때) `LLM_MODEL` > 기본값.
- **키는 `.env`(gitignore 됨)에 적어도 되고 Windows 환경변수에 둬도 된다.** 같은 이름이 둘 다 있으면 **환경변수가 먼저**다 (pydantic-settings 규칙: 환경변수 > `.env`. 시험 `test_llm_settings_read_keys_from_env_file` 과 `tests/conftest.py` 의 빈 값 덮어쓰기가 이 규칙을 쓴다). 그래서 `.env` 의 값을 바꿨는데 안 먹으면 같은 이름의 Windows 환경변수가 있는지 본다. (`GOOGLE_API_KEY` 는 환경변수로만 읽는다. SDK 는 둘 다 있으면 `GOOGLE_API_KEY` 를 쓰지만 우리는 `GEMINI_API_KEY` 를 먼저 읽어 직접 넘긴다.)
- 키 값은 로그·API 응답·`scripts/check_llm.py` 어디에도 나오지 않는다. 오류 글에 키가 섞여 있으면 `****` 로 바꾼다. (`shared/masking.py` 에는 Google 키 모양(`AIza…`) 패턴이 아직 없다 — `KEY=값` 꼴은 이미 가려진다. 필요하면 그 파일에 패턴을 더한다.)
- 확인: `python scripts/check_llm.py` (호출 없음) · `--call` (주 제공자에게 아주 작은 구조화 호출 1번) · `--call --all` (제공자마다 1번). 키는 "환경변수에서 읽음 / .env 에서 읽음 / 없음" 으로만 나온다.

## Gemini API 키 만들기 (Google AI Studio)

1. 브라우저에서 <https://aistudio.google.com/apikey> 를 연다 (구글 계정으로 로그인).
2. **Create API key** 를 누른다 (처음이면 약관 동의, 프로젝트를 고르거나 새로 만든다).
3. 만들어진 키를 복사한다.
4. 둘 중 하나에 붙여 넣는다.
   - 프로젝트의 `.env` 파일에 `GEMINI_API_KEY=복사한키` (커밋되지 않는 파일).
   - 또는 Windows: 시작 메뉴에서 "환경 변수" 검색 → 사용자 변수 **새로 만들기** → 이름 `GEMINI_API_KEY`, 값 복사한 키 → 확인 → **새 터미널**을 연다.
5. `.env` 에 `LLM_PROVIDER=anthropic,gemini` (Claude 먼저, Gemini 는 대체).
6. `python scripts/check_llm.py` 로 "키 .env 에서 읽음/환경변수에서 읽음" 이 보이는지 보고, 한 번 시험하려면 `python scripts/check_llm.py --call --all`.

주의 (공식 문서): 키는 비밀번호처럼 다룬다 · Git 에 올리지 않는다 · 웹/앱 화면 코드에 넣지 않는다 · 새어 나갔으면 새 키를 만들어 바꾼 뒤 옛 키를 끈다. 위 절차는 문서에 적힌 대로이고, 실제 화면 버튼 이름은 구글이 바꿀 수 있다 (미검증: 직접 눌러 보지는 않았다).

## 검증한 사실 (조회일 2026-11-29)

출처는 공식 문서이고, 문서 주소가 `ai.google.dev/gemini-api/docs/*` 에서 `aistudio.google.com/docs/*` 로 옮겨져 있었다 (301). 문서 본문은 요약 도구를 거쳐 읽었다 — SDK 쪽은 실제 소스를 직접 읽었다.

| 사실 | 출처 |
|---|---|
| 패키지 `google-genai`, 설치 `pip install -U google-genai`, 키는 환경변수 `GEMINI_API_KEY` | <https://aistudio.google.com/docs/get-started> |
| `GEMINI_API_KEY` 와 `GOOGLE_API_KEY` 둘 다 쓸 수 있고 둘 다 있으면 `GOOGLE_API_KEY` 가 우선 | <https://aistudio.google.com/docs/api-key> + 설치한 SDK 소스 `_api_client.py: get_env_api_key` (둘 다 있으면 경고하고 `GOOGLE_API_KEY` 사용, 빈 문자열은 없는 것으로 봄) |
| 키 만들기: AI Studio 의 API Keys 페이지(`aistudio.google.com/apikey`) → **Create API key** → 복사 | <https://aistudio.google.com/docs/api-key> |
| 키 보안: 비밀번호처럼, Git 금지, 클라이언트 코드 금지, 유출 시 새 키 → 옛 키 비활성 | 같은 문서 |
| PyPI 에 `google-genai` 3.6.1 이 최신 (`pip index versions google-genai`), `Requires-Python >=3.11`. **3.6.1 로 고정**하고 `.venv` 에 설치해 시험했다 | PyPI (pip index), SDK 메타데이터 |
| 구조화 출력(`generateContent` 방식): `config={"response_mime_type": "application/json", "response_json_schema": Model.model_json_schema()}` 후 `Model.model_validate_json(response.text)` | <https://aistudio.google.com/docs/structured-output.md?generate-content=true> |
| 위 설정 필드(`system_instruction`, `max_output_tokens`, `response_mime_type`, `response_json_schema`, `http_options.timeout`(ms))와 `client.aio.models.generate_content(model=, contents=, config=)`, `genai.Client(api_key=, vertexai=, http_options=)` 시그니처 | 설치한 SDK 3.6.1 소스(`types.py`, `models.py`, `client.py`)를 직접 확인 |
| 오류: SDK 는 `google.genai.errors.ClientError`(4xx)·`ServerError`(5xx), 둘 다 `.code` `.status` `.message` `.details`. 429 `RESOURCE_EXHAUSTED`=한도, 503 `UNAVAILABLE`=과부하, 403 `PERMISSION_DENIED`=틀린·막힌 키, 400 `INVALID_ARGUMENT`(이유 `API_KEY_INVALID`)=틀린 키로도 온다 (문서가 둘 다 적음), 402 `RESOURCE_EXHAUSTED`=선결제 잔액 소진 | <https://aistudio.google.com/docs/api-errors.md?generate-content=true> + SDK `errors.py` (`ClientError(429,…)`·`(400,…)` 를 직접 만들어 필드를 확인) |
| 차단: `prompt_feedback.block_reason`, 후보의 `finish_reason`(`SAFETY` `PROHIBITED_CONTENT` `BLOCKLIST` `SPII` `RECITATION` `MAX_TOKENS` 등) | SDK `types.py` 의 열거형 (문서 쪽 설명은 못 찾음) |
| 모델 ID (문서 표에서 "Stable" 표시): `gemini-3.5-flash-lite`, `gemini-3.8-flash`(2026-09-02 출시, 종료일 미정), `gemini-3.6-flash`, `gemini-3.1-flash-lite` | <https://aistudio.google.com/docs/models>, <https://aistudio.google.com/docs/deprecations.md> |
| `gemini-2.5-flash` 는 Deprecated (2026-12-01 에 `gemini-3.5-flash-lite` 로 라우팅), `gemini-2.5-pro` 도 Deprecated, `gemini-2.0-flash` 는 종료됨 | <https://aistudio.google.com/docs/models> |
| 요금: 무료 등급이 있다. 가격 표에 `gemini-3.8-flash`·`gemini-3.5-flash-lite` 의 Standard 가 "Free of charge". 유료는 입력/출력 100만 토큰당 `gemini-3.8-flash` $0.75/$3.75 (2026-12-31 까지, 2027-01-01 부터 $1.50/$7.50), `gemini-3.5-flash-lite` $0.30/$2.50. **무료 등급의 입력은 구글 제품 개선에 쓰이고 유료 등급은 안 쓰인다** | <https://aistudio.google.com/docs/pricing> (본문 앞 100000자까지만 읽음) |

### 설계 결정 (근거)

- **기본 Gemini 모델 `gemini-3.5-flash-lite`**: 공식 요금표에서 Stable 이고 무료 등급이 있는 가장 싼 모델. 빈칸 채우기·Dockerfile 수정·에러 해설에 충분하다. 바꾸려면 `LLM_MODEL_GEMINI`.
  - 품질 대안 `gemini-3.8-flash` (Stable, 무료 등급 있음). 단 **2027-01-01 부터 값이 두 배** (입력 $0.75→$1.50, 출력 $3.75→$7.50 /100만 토큰).
  - 다른 무료 등급 선택지 `gemini-4-hydrogen` (Stable 표시는 확인하지 못함 - 문서 예제에 나옴).
  - 기본값으로 쓰지 않는 것: `-latest` 별칭(`gemini-flash-latest` 등 - 가리키는 모델이 몰래 바뀐다) · `gemini-2.5-*` (Deprecated, 2026-12-01 부터 다른 모델로 라우팅).
- **`generate_content` 를 쓴다** (`client.interactions.create` 가 아니라): 문서의 새 시작 예제는 Interactions API 를 쓰고 `generateContent` 는 "legacy" 로 분류되며, 폐지·종료일은 못 찾았다 (미검증: 이 한 줄은 문서 색인(`llms.txt`)의 요약을 거친 것). 우리는 SDK 소스로 시그니처를 직접 확인한 `generate_content` 를 썼다. 나중에 Interactions 로 옮길 때는 `LLM_Client.llm_gemini_parse` 한 곳만 바꾸면 된다.
- **`response_json_schema` + 직접 `model_validate_json`**: 문서 예제와 같다. 문서는 `minLength`·`maxLength`·`uniqueItems` 같은 제약을 Gemini 가 **조용히 무시한다**고 적었다(`minItems`/`maxItems` 는 지킨다). 그래서 응답을 받은 뒤 pydantic 으로 **반드시 다시 검증**하고, 틀리면 다음 제공자로 넘긴다 (규칙 4).

### 쓸 수 있는 모델 목록 (소유자 키로 ListModels 조회, 2026-11-29)

`generateContent` 를 지원한다고 나온 것: `gemini-3.5-flash-lite` `gemini-3.8-flash` `gemini-3.6-flash` `gemini-3.1-flash-lite` `gemini-4-hydrogen` `gemini-4-neon` `gemini-4-carbon` `gemini-4-argon` `gemini-3.1-pro-preview` `gemini-2.5-flash` `gemini-2.5-pro` 와 별칭 `gemini-flash-latest` `gemini-flash-lite-latest` `gemini-pro-latest`. (이 조회는 코디네이터가 소유자 키로 한 결과를 전달받은 것이고 나는 직접 호출하지 않았다.) 요금 문서 기준 `gemini-3.5-flash-lite`·`gemini-3.8-flash` 는 Stable 이면서 무료 등급이 있다.

### 무료 등급 주의 (데이터 사용)

요금 문서에 따르면 **무료 등급에서 보낸 내용은 구글이 제품 개선에 쓸 수 있고, 유료 등급은 쓰지 않는다.** 그래서 무료 등급(= 결제를 연결하지 않은 키)으로는 **공개 레포나 시험용 레포만** 배포한다. 비공개 레포의 코드·로그가 LLM 에 갈 수 있는 작업(Dockerfile 채우기·자가수정·에러 해설)을 하려면 결제를 연결한 유료 등급 키를 쓰거나 `LLM_PROVIDER=anthropic` 으로 Gemini 를 끈다. (프롬프트는 `mask_text` 를 거치고 레포 전체는 보내지 않지만, 요약·진입 파일·로그 일부는 간다.)

## 미검증 / 못 한 것

- **실제 Gemini 호출을 한 번도 하지 않았다** (키·네트워크 호출 금지 조건). 시험은 가짜 클라이언트와 SDK 의 실제 오류·응답 타입 객체로만 돌렸다. 첫 실제 확인은 `python scripts/check_llm.py --call --all`.
- 무료 등급의 분당·일일 요청 한도: 문서에서 이 모델들의 값을 찾지 못했다 (미검증). 한도에 닿으면 429 → Claude 로 대체된다.
- 틀린 키가 400 으로 올지 403 으로 올지: 문서가 둘 다 적어서, 둘 다 인증 실패로 처리한다 (`API_KEY_INVALID`·403·글에 "api key").
- 구글 키 모양 (`AIza…`) 이 `mask_text` 에 없다 (위 설정 절).
- `gemini-3.5-flash-lite` 가 구조화 출력(`response_json_schema`)을 지원하는지를 모델 표에서 직접 확인하지 못했다. 문서는 구조화 출력을 Gemini 모델 일반 기능으로 설명한다. 안 되면 `invalid`/`error` 로 실패해 Claude 로 대체된다.
- Claude 쪽(`claude-opus-5`, `client.messages.parse`, 서버측 대체 헤더)은 기존 코드 그대로이고 이번에 문서를 다시 확인하지 않았다.
