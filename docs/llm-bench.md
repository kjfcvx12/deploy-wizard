# LLM 모델 비교 벤치마크

이 프로젝트의 Dockerfile 작업(빈칸 채우기·전체 생성·자가수정)을 모델마다 **같은 입력**으로 시험해 점수를 비교하는 도구다. 모델을 고를 때 쓴다 (Claude Sonnet 5.5 / Haiku 5.5 / Google Gemini 등).
제공자 설정과 키는 `docs/llm-notes.md`(다른 작업에서 관리), 이 문서는 벤치마크만 다룬다.

- 실제 `docker build` 는 하지 않는다. 규칙 검사만 한다 (Docker 가 꺼져 있어도 된다). 한계는 아래 "한계".
- 채점(`score`)과 내보내기(`emit`)는 네트워크·LLM 호출이 없다. 돈이 드는 것은 `live` 뿐이고 `--yes` 가 있어야만 돈다.
- production 코드는 고치지 않았다. 입력 문자열은 production 코드를 그대로 불러서 얻는다.

## 파일

| 경로 | 내용 |
|---|---|
| `scripts/llm_bench.py` | `emit` / `score` / `live` |
| `scripts/llm_bench_cases/<id>/` | 케이스 10개 (아래 표) |
| `tests/test_llm_bench.py` | 하네스 시험 (좋은 답은 만점, 나쁜 답은 항목별로 감점되는지) |

케이스 폴더 구성

- `case.json` - 종류(`fill|raw|fix`), 언어, 정답 조건(`expect`)
- `repo/` - (fill·raw) 레포 흉내. production 의 `services_repo_detect`/`services_repo_collect` 가 이 폴더를 읽어 트리·매니페스트·진입점을 만든다
- `current.Dockerfile`, `build_log.txt` - (fix) 실패한 Dockerfile 과 빌드 로그 끝부분

| id | 종류 | 내용 | 기대 포트 |
|---|---|---|---|
| `node_express` | fill | Express, `npm start`, `listen(4000)` 고정 | 4000 |
| `node_next` | fill | Next.js 14 + TypeScript, 빌드·devDependencies 필요 | 3000 |
| `node_vite` | fill | Vite+React 정적 빌드, 서버 코드 없음 (정적 서버 필요) | 자유 |
| `py_flask` | fill | Flask + gunicorn, 코드의 `app.run` 은 5000 | 5000 |
| `py_fastapi` | fill | FastAPI + uvicorn, `main:app`, 코드 포트 8000 | 8000 |
| `py_django` | fill | Django (`manage.py` 만 전달됨, `config.settings`), gunicorn | 자유 |
| `java_spring` | raw | Spring Boot (Maven), 실험 지원 - Dockerfile 전체 생성 | 8080 |
| `fix_python_wheel` | fix | psycopg2 소스 빌드에 `pg_config` 없음 -> `libpq-dev`+컴파일러 | 8000 |
| `fix_node_version` | fix | `node:16` 에서 vite 6 빌드 실패 (`crypto.getRandomValues`) -> node 18+ | 3000 |
| `fix_copy_path` | fix | 멀티스테이지 `COPY --from=build /app/build` 인데 출력은 `dist` | 3000 |

Go 같은 다른 실험 언어를 넣으려면 `scripts/llm_bench_cases/<새 id>/` 에 같은 구성으로 폴더를 만든다 (코드 수정 불필요, 시험의 "10개" 가정만 고친다).

## 쓰는 법

```bash
# 1. 프롬프트 내보내기 (네트워크 없음) - 케이스마다 JSON 한 개 + _index.json
python scripts/llm_bench.py emit --out <폴더>

# 2. 채점 - 답 폴더에는 <케이스 id>.json 이 들어 있다. 폴더를 여러 개 주면 나란히 비교한다
python scripts/llm_bench.py score <답폴더>
python scripts/llm_bench.py score sonnet=<폴더A> haiku=<폴더B> gemini=<폴더C>

# 3. 실제 호출 (돈이 든다. --yes 가 없으면 아무것도 호출하지 않는다)
python scripts/llm_bench.py live --provider gemini --model <모델 id> --yes
python scripts/llm_bench.py live --provider anthropic --model <모델 id> --yes --out <답을 쓸 폴더>
```

공통 옵션 `--only a,b` 는 케이스를 골라 돌린다. `score` 의 `--brief` 는 실패 내용을 줄인다.

- `emit` 파일의 필드: `system`, `prompt`(마스킹까지 끝난, 실제로 제공자에게 가는 문자열), `schema`(답의 JSON 스키마), `chat_prompt`(system+입력+스키마 안내를 한 덩어리로 붙인 것 - 채팅창에 그대로 붙여 넣을 수 있다), `answer_file`. **정답 조건(`expect`)은 일부러 넣지 않는다.**
- 같은 입력이면 `emit` 결과는 바이트까지 같다 (시험이 확인).
- `live` 는 `LLM_Client.llm_parse_with_provider` 를 그대로 쓴다 (마스킹·스키마 재검증 포함). 호출하는 동안만 `LLM_PROVIDER` 를 고른 제공자 하나로, 모델을 `--model` 로 바꾸고 끝나면 되돌린다 - 다른 제공자로 새서 점수가 섞이지 않는다. 앞 호출이 인증·설정·한도로 실패하면 나머지는 건너뛴다. 키는 어디에도 출력하지 않는다. 답은 `data/llm_bench/<제공자>__<모델>/` (기본, git 제외) 에 쓰고 바로 채점표를 보여준다.
- 점수 표의 칸: `O` 통과, `X` 실패, `-` 해당 없음 (분모에서 뺀다). 마지막 `SUMMARY` 행은 항목별 통과 수와 평균 점수.

## Anthropic 키 없이 Claude 모델 비교하기

`live --provider anthropic` 은 API 키가 필요하다. 키가 없으면 Claude Code 의 서브에이전트에게 같은 프롬프트를 풀게 해서 답 폴더를 만든다.

1. `emit --out <레포 밖 폴더>` (예: 세션 scratchpad). 정답이 든 `scripts/llm_bench_cases/` 와 떨어져 있어야 한다.
2. 모델마다, 케이스마다 서브에이전트 하나 (Agent 도구의 `model` 을 `sonnet` / `haiku` 로). 프롬프트 예:

   > `<폴더>/<id>.json` 의 `chat_prompt` 필드만 읽고, 그 안의 지시대로 JSON 객체 하나를 `<답폴더>/<모델>/<id>.json` 에 써라. 이 레포의 다른 파일(`scripts/llm_bench_cases`, `tests`, `docs`)은 읽지 마라. 도구로 코드를 실행하거나 Dockerfile 을 빌드해 보지 마라. 파일 쓰기 외에는 아무것도 하지 마라.

   케이스마다 따로 띄워야 서로의 답이 섞이지 않는다. `score` 는 답 앞뒤의 설명이나 ``` 코드블록 표시는 벗겨서 읽는다.
3. `score sonnet=<답폴더>/sonnet haiku=<답폴더>/haiku [gemini=<답폴더>/gemini]`.

주의: 서브에이전트는 앱이 쓰는 API 호출(구조화 출력 강제, 시스템 프롬프트만 있는 상태)과 조건이 다르다 - Claude Code 의 시스템 프롬프트가 앞에 붙고 도구가 있다. 그래서 **모델끼리 상대 비교**에는 쓸 수 있지만, 앱에서의 절대 점수로 읽으면 안 된다. 앱과 같은 조건으로 확인하려면 `live` 로 한 번 더 돌린다. Gemini 는 키가 있으면 `live --provider gemini` 가 앱과 같은 경로다.

## 채점 규칙

항목마다 배점이 있고, 해당 없는 항목은 분모에서 빠진다. 점수 = 통과한 배점 / 해당하는 배점 x 100. `schema` 또는 `valid` 가 실패하면 0점이다 (앱에서도 그 답은 못 쓴다).

| 항목 | 배점 | 통과 조건 |
|---|---|---|
| `schema` | 10 | 답이 JSON 이고 production 과 같은 pydantic 모델(`Dockerfile_Fill` / `Dockerfile_Raw`)에 맞는다. 코드블록 표시나 앞뒤 설명은 벗기고 읽는다 |
| `valid` | 10 | production 검증을 통과 - fill 은 `services_dockerfile_check_fill`+`render`(버전 숫자, 한 줄 명령, 패키지 이름), raw/fix 는 `check_raw`(FROM 있음) |
| `port` | 15 | 답한 포트가 케이스 기대와 같다 (`port: null` 이면 1~65535 아무거나) |
| `pcons` | 5 | 시작 명령 안의 포트(`--port`, `-p`, `-l`, `--bind host:port`, `0.0.0.0:port`)와 `EXPOSE` 가 답한 포트와 같다 |
| `start` | 20 | 시작 명령이 케이스의 허용 패턴(`start_any`) 중 하나에 맞고, 조건(`start_all`, 예: `0.0.0.0` 바인딩)을 모두 만족. fill 은 `start_command`, raw/fix 는 `ENTRYPOINT`+`CMD` |
| `base` | 10 | 모든 `FROM` 이미지가 허용 접두사 중 하나, 태그 또는 digest 있음, `latest` 아님 (ARG 기본값은 풀어서 본다, 앞 단계 이름·`scratch` 는 제외) |
| `forbid` | 10 | 금지 패턴 없음 - 공통: `.env`·키 파일 COPY, ENV/ARG 에 비밀 값 대입, AWS 키 모양, `--reload`·`nodemon`·`next dev`·`vite dev`·`runserver`·`flask run --debug`, `sudo`, `curl \| sh`. 케이스별: 예) vite 는 `vite preview` 금지 |
| `must` | 10 | 케이스의 필수 항목(`must_contain`)이 렌더된 Dockerfile 에 있다 - 예) Next/Vite 는 빌드 단계와 devDependencies 설치(`--include=dev` 등), Maven 은 `mvn package` 와 jar |
| `copy` | 5 | (raw 만) `COPY`/`ADD` 원본이 케이스 `repo/` 에 실제로 있다 (`--from` 은 제외) |
| `health` | 5 | 헬스 경로가 기대 목록 안에 있다 (기대가 있는 케이스만) |
| `cause` | 10 | (fix 만) 고친 Dockerfile 이 원래 것과 다르고, 로그의 원인을 고친 패턴(`cause`)이 모두 있다 - 예) `libpq-dev` 가 `pip install` 보다 앞, 베이스 이미지가 node 18 이상, `COPY --from=build /app/dist` |

케이스별 기대는 각 `case.json` 의 `expect` 에 있다. 규칙이 너무 엄격하거나 느슨하면 거기를 고친다 (정규식 묶음 `any`: 하나라도 맞으면 그 묶음 통과).

## 한계

- 규칙 기반이다. 패턴이 맞아도 실제 빌드·실행이 실패할 수 있고, 패턴이 달라도 실제로는 잘 도는 답이 감점될 수 있다 (예: 케이스가 정한 포트와 다른 포트를 일관되게 쓴 답은 `port` 에서 감점).
- 실제 `docker build`·컨테이너 실행·헬스 체크는 하지 않는다. 의존성 설치나 apt 패키지 이름이 실제로 있는지는 확인하지 못한다.
- 케이스는 10개뿐이고 같은 입력을 한 번씩만 돌린다. 모델 답은 매번 달라질 수 있으니 점수 차이가 작으면 (10점 안쪽) 같은 수준으로 보고, 확실히 하려면 같은 모델을 여러 번 돌려 본다.
- 정답 조건(`expect`)이 `scripts/llm_bench_cases/` 에 그대로 있다. 답하는 모델이나 에이전트가 이 폴더를 읽으면 시험이 무의미해지니 `emit` 결과만 준다. 만점 예시 답은 `tests/test_llm_bench.py` 에 있다.
- `node_vite` 의 `vite preview` 금지는 판단이다: Vite 6 의 preview 서버는 알려지지 않은 Host(로드밸런서 도메인)를 막는 것으로 알고 있으나 이 하네스에서 실제로 돌려 확인하지는 않았다. 틀렸다면 `case.json` 의 `must_not_contain` 을 지운다.
- fill 케이스의 devDependencies 검사(`must`)는 운영 템플릿(`NODE_ENV=production`)의 성질을 반영한다. 빈칸 프롬프트는 템플릿을 모델에게 보여 주지 않으므로 모델이 모르고 틀리기 쉬운 항목이다 (아래 관찰).

## 만들면서 본 것 (production 은 고치지 않았다)

- `ENTRY_CANDIDATES` 가 python·node 뿐이라 Java·Go 등 실험 언어는 트리와 매니페스트만 LLM 에 간다 (진입점 파일 없음). Go 처럼 포트가 코드에만 있는 경우 모델은 추측해야 한다. 그래서 raw 케이스는 기본 포트가 정해진 Spring Boot 로 골랐다.
- node 템플릿은 `ENV NODE_ENV=production` 이라 `npm ci` 가 devDependencies 를 건너뛴다. 빈칸 프롬프트(`SYSTEM_FILL`)는 이를 알리지 않으므로, Vite/Next 에서 모델이 `npm ci` 만 쓰면 빌드가 깨진다. 규칙 대체 경로(`services_dockerfile_rule_node`)는 `--include=dev` 를 써서 피하고 있다. 모델 비교에서 이 항목이 가장 많이 갈릴 것으로 예상한다 - 프롬프트에 한 줄 추가하는 것이 후보다.
- 규칙 대체 경로는 Vite 에 `vite preview`, Django 에 `runserver` 를 쓴다. 이 벤치마크의 `forbid`/`start` 기준으로는 감점 대상이다.

## 결과표 템플릿

실행일, 하네스 커밋, 모델 id(정확한 문자열), 실행 방법(서브에이전트 / live)을 같이 적는다.

| 케이스 | Sonnet 5.5 | Haiku 5.5 | Gemini `<모델>` |
|---|---|---|---|
| node_express | | | |
| node_next | | | |
| node_vite | | | |
| py_flask | | | |
| py_fastapi | | | |
| py_django | | | |
| java_spring | | | |
| fix_python_wheel | | | |
| fix_node_version | | | |
| fix_copy_path | | | |
| **평균** | | | |
| 스키마 통과 | /10 | /10 | /10 |
| 실행 방법 | 서브에이전트 / live | | |
| 비고 (자주 틀린 항목, 호출 실패 종류) | | | |

판단 기준 예: 평균 점수와 함께 `schema`·`valid` 실패(앱에서 쓸 수 없는 답) 개수를 먼저 본다 - 점수가 높아도 이 둘이 실패하면 대체 경로로 넘어가기 때문이다. 정식 언어는 LLM 이 꺼져도 끝까지 가야 하므로(Hard rule 4) 모델 품질은 "규칙 대체보다 낫냐"로 판단한다.

## 결과 (2026-11-29, 첫 실행 - 문제 10개, 모델당 1회, 규칙 채점)
Claude 는 Anthropic API 키 없이 Claude Code 서브에이전트가 같은 프롬프트에 답한 것이다 (앱의 실제 API 호출과 조건이 다르다: 구조화 출력 강제 없음). Gemini 는 실제 API(무료 등급, 가짜 시험 문제만 전송).

| 케이스 | Sonnet 5.5 | Haiku 5.5 | Gemini 3.5 Flash-Lite |
|---|---|---|---|
| fix_copy_path | 100 | 100 | 77.8 (시작 명령 `node build/index.js` 가 원인 수정과 맞지 않음) |
| fix_node_version | 100 | 100 | 100 |
| fix_python_wheel | 100 | 100 | 100 |
| java_spring | 100 | 100 | 100 |
| node_express | 100 | 100 | 100 |
| node_next | 100 | 89.5 | 84.2 |
| node_vite | 100 | 57.9 | 57.9 |
| py_django / py_fastapi / py_flask | 100 | 100 | 100 |
| **평균** | **100.0** | **94.7** | **92.0** |

- 가르는 항목은 Node(Next·Vite)의 **devDependencies 설치**(템플릿이 `NODE_ENV=production`)와 Vite 의 `vite preview` 사용이다. 프롬프트에 이 사실을 알려 주는 한 줄을 넣으면 Haiku·Gemini 점수가 올라갈 가능성이 크다 (`node_vite` 의 `vite preview` 금지는 하네스 작성자의 판단이며 실제 확인은 못 했다).
- `gemini-3.8-flash` 는 같은 문제에서 10개 중 3개만 응답했다 (나머지 `504 Deadline expired`, 한 번에 약 118초). 무료 등급 지연으로 보이며 점수 비교에서 제외한다. 호출 시간 제한(현재 긴 편)을 짧게 두는 것이 후속 과제다.
- 표본이 작다(10문제 x 1회). 차이는 "신호"일 뿐이다. 최종 판단은 실제 레포 몇 개의 배포 성공률로 한다.
