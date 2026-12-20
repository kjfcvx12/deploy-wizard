# 스택 생성 후 계정 번호 자동 입력 설계 (2026-12-20)

상태: **구현됨, 단위 시험까지** (2026-12-20, 브랜치 feat/stack-callback). 실제 AWS 검증 전 - 공개 서버에서 두 번째 계정으로 확인해야 한다.
구현에서 설계와 달라진 것: 알려 준 번호는 DB 열이 아니라 **프로세스 메모리**(`Aws_Callback_Registry`, 1시간)에 둔다 - 마이그레이션이 필요 없고, 서버가 다시 켜져도 번호를 직접 넣으면 되기 때문. Lambda 런타임은 `python3.12`, 응답은 AWS 문서로 확인한 `cfn-response`(인라인 `ZipFile` 전용)로 보낸다.

## 목표와 안 하는 것
- 첫 사용자가 AWS 계정 번호를 직접 찾아 넣지 않게 한다. 링크 → 체크 → 생성만 하면 서버가 번호를 알아서 받아 연결을 확인한다.
- 번호 직접 입력은 **예비 방법으로 남긴다** (콜백이 막힌 환경, 이미 만든 v7·v8 스택).
- 안 하는 것: 사용자 계정에 상시 돌아가는 것을 두는 것 (하드 룰 8 정신), 번호를 콜백만 믿고 연결하는 것.

## 흐름
1. 계정 등록(`POST /api/accounts/aws`) - 지금처럼 `external_id` 를 만든다. 서버 설정 `AWS_CALLBACK_URL`(예: `https://<도메인>/api/accounts/aws/callback`)이 있으면 퀵 생성 링크에 `param_CallbackUrl`·`param_SetupId=<a_id>` 를 더한다. 없으면 기능 꺼짐 = 지금과 같다.
2. 사용자가 링크로 스택을 만든다 (IAM 승인 체크는 그대로).
3. 템플릿의 커스텀 리소스 `DeployWizardCallback`(인라인 Lambda, Python)이 스택 생성·업데이트 때 한 번 호출된다: `POST CallbackUrl` 본문 `{setup_id, external_id, account_id}`. `account_id` 는 Lambda 자신의 ARN 에서 꺼낸다. 삭제 때는 아무것도 보내지 않는다. **어떤 경우에도(실패·시간 초과 포함) `cfnresponse.SUCCESS` 를 보낸다** - 아니면 스택이 최대 1시간 걸린다. 호출 제한 시간 10초.
4. 서버 `POST /api/accounts/aws/callback` (인증 없음, `PUBLIC_PATHS` 에 추가):
   - `a_id=setup_id` 행을 읽고 저장된 ExternalId(복호화)와 `hmac.compare_digest` 로 비교한다. 틀리거나 없으면 **항상 같은 204** (존재 여부를 알려 주지 않는다).
   - 맞으면 `reported_account_id`(12자리 검증)·`reported_at` 만 저장한다. 연결은 하지 않는다.
   - 제한: IP 당 분당 30회, `a_id` 당 분당 5회 (`AWS_CONNECT_LIMITER` 옆에 같은 방식의 제한기).
5. 화면의 연결 확인(`POST /api/accounts/aws/{a_id}/connect`)은 번호 없이도 부를 수 있게 한다 (`aws_account_id` 선택). 번호가 없으면 `reported_account_id` 를 쓰고, 아직 없으면 `pending`(기존 "기다리는 중") 을 돌려 준다. 번호가 정해지면 **지금과 같은 `attach_role(probe=True)`** 로 실제 assume 을 해 본 뒤에만 `verified` 가 된다.
6. 화면: 콜백이 켜진 setup(`auto_connect: true`)이면 번호 칸을 "번호 직접 입력 (자동으로 안 될 때)" 로 접고, `AWS에서 만들기` 를 누르면 바로 확인 폴링을 시작한다 (이미 구현한 동작 그대로 - 번호만 비어 있어도 된다).

## 보안 판단
- 콜백은 **번호를 알려 주는 힌트**일 뿐이다. 연결은 항상 우리 서버가 그 계정의 역할을 ExternalId 로 실제로 assume 해 성공해야 만들어진다. 틀린 번호를 보내도 연결이 안 될 뿐 권한은 생기지 않는다.
- ExternalId(24바이트 난수)를 모르면 아무것도 저장되지 않는다. 비교는 상수 시간. 응답은 항상 204.
- 새로 열리는 것: 인증 없는 `POST` 하나. 본문 크기 상한(1KB)과 위의 호출 제한을 둔다. 로그에는 ExternalId 를 남기지 않는다(`mask_text`·접근 로그 쿼리 제외 목록 확인).
- 사용자 계정에 생기는 것: Lambda 1개 + 그 실행 역할 1개(CloudWatch Logs 쓰기만). 스택을 지우면 사라진다. 평소 요금 없음. 역할 이름은 고정하지 않는다(충돌 방지).
- Lambda 가 우리 서버 외의 주소로 보내지 못하게 `CallbackUrl` 은 `https://` 만 허용하는 파라미터 패턴을 둔다.

## 바꾸는 곳
| 곳 | 변경 |
|---|---|
| `features/accounts/cloudformation/deploy_wizard_role.yaml` | 파라미터 `CallbackUrl`·`SetupId`(빈 값 허용, 조건 `HasCallback`), Lambda + 실행 역할 + 커스텀 리소스. `TEMPLATE_VERSION` 8→9 (이미 쓰는 v8 사용자는 "업데이트 필요" 안내가 뜬다 - 지금 사용자가 소유자뿐이라 허용) |
| `features/accounts/models.py` | `aws_accounts.reported_account_id`, `reported_at` (둘 다 null 허용). 기존 DB 는 마이그레이션 한 줄 |
| `features/accounts/{scheme,crud,services,router}.py` | 콜백 라우트·제한기, `connect` 의 번호 선택화, `Aws_Account_Setup.auto_connect` |
| `shared/settings.py`, `.env.example`, `docs/deploy-ops.md` | `AWS_CALLBACK_URL` (비어 있으면 꺼짐), `check_prod_ready.py` 참고 줄 |
| `features/auth/services.py` | `PUBLIC_PATHS` 에 콜백 경로 |
| 웹 `AwsStackGuide.jsx`, 앱 `QuickConnect.js` | 번호 칸 접기, 안내 문구 |
| `docs/api-spec.md`, `docs/aws-notes.md` | 새 라우트, 커스텀 리소스·`cfnresponse` 호출 모양(검증된 것만) |

## 검증 계획
- 단위: 콜백(맞는/틀린 ExternalId, 제한, 잘못된 번호, 본문 상한), `connect` 의 번호 없음 pending→번호 있음 verified, 템플릿 파라미터·조건(테스트가 YAML 을 읽는다 - 기존 NoEcho 테스트와 같은 방식), 꺼짐(`AWS_CALLBACK_URL` 비움)일 때 지금과 같은 퀵 링크.
- 실제 AWS (소유자 승인 필요, 공개 서버 위에서): 두 번째 계정에서 새 스택 → 번호 입력 없이 `verified`; Lambda 가 서버에 닿지 못할 때(서버 중지) 스택이 정상 `CREATE_COMPLETE` 되고 번호 입력 예비 방법이 동작하는지; 스택 삭제가 걸리지 않는지.
- localhost 에서는 콜백이 닿지 않으므로(사용자 계정 → 공개 주소) 개발 PC 시험은 위 단위 시험까지다.

## 열린 점
1. **실패 시 1시간 걸림 위험**: 위 "항상 SUCCESS" 로 막지만 실제 AWS 에서만 확인 가능하다.
2. **`cfnresponse` 는 인라인(`ZipFile`) Python 런타임에서만 자동 제공**된다. 런타임 버전은 구현 때 AWS 문서로 확인한다 (하드 룰 2: 모양을 지어내지 않는다).
3. v8 사용자의 업데이트 안내를 이 변경만으로 띄우는 것이 맞는가 - 사용자가 늘면 `TEMPLATE_VERSION` 과 별도의 "기능 버전" 으로 나눌지 정한다.
