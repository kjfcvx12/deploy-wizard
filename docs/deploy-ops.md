# 운영 배포 (서버를 실제로 띄울 때)

개발 중에는 이 PC가 서버다. 다른 사람이 쓰게 하려면 서버를 AWS 위에 올린다. 이 문서는 **권장 구성**과 **열기 전 체크리스트**다.
구성은 아직 실제로 해 보지 않았다 (✅ 코드로 확인됨 / 🟨 권장·미검증으로 표시).

## 왜 EC2 한 대인가

- ✅ 배포 파이프라인이 **서버에서** `git clone` → `docker build --platform linux/amd64` → ECR push 를 한다 (`features/deploys/pipeline.py`). Docker 데몬이 필요해서 Lambda·일반 Fargate 는 맞지 않는다.
- ✅ 파이프라인·인시던트·알림 작업이 **프로세스 안**에서 돈다 (`Deploy_Pipeline.tasks`, `INCIDENT_TASKS`, `NOTIFICATION_TASKS`). 인스턴스 여러 대·프로세스 여러 개로 늘리면 작업이 갈린다. **한 대, 한 프로세스**가 전제다.
- 🟨 x86(amd64) Linux 면 빌드가 에뮬레이션 없이 빠르다.

## 구성

| 요소 | 권장 | 상태 |
|---|---|---|
| 서버 | EC2 1대 (x86, t3.medium 이상), Docker·git 설치. API 는 `uvicorn main:app --port 8081 --proxy-headers` 로 `systemd` 에 등록 | 🟨 |
| 서버의 AWS 자격 | **인스턴스 프로파일(IAM 역할)**. `.env` 의 `AWS_PROFILE` 을 비우면 boto3 기본 자격 탐색이 역할을 쓴다 (`shared/aws_session.py`). `aws login`·액세스 키 없음 → 12시간 만료 없음 | ✅ 코드 / 🟨 실제 |
| 화면 | `npm run build` → `dist/`. 있으면 FastAPI 가 같은 주소로 서빙 (`main.py`). 같은 출처라 CORS 설정이 필요 없다 | ✅ |
| 주소·HTTPS | 도메인 + Caddy(자동 인증서) 또는 ALB+ACM. 8081 은 보안 그룹에서 외부에 열지 않고 80/443 만 연다 | 🟨 |
| DB | 처음은 SQLite(`DB_URL`, EBS) + 정기 백업, 이후 MySQL(`mysql+asyncmy://…`) | ✅ 지원 / 🟨 MySQL 실제 |
| 비밀값 | SSM Parameter Store(또는 Secrets Manager)에 보관하고 시작 시 `.env` 로 내린다 (아래 표) | 🟨 |
| 앱(모바일) | EAS **production** 프로파일 빌드, `EXPO_PUBLIC_API_BASE_URL=https://<도메인>`, FCM V1 서비스 계정 키를 EAS 에 등록 | 🟨 |

### 서버 역할(인스턴스 프로파일)에 줄 권한

사용자 계정의 ECS·ECR·IAM 작업은 모두 **사용자가 만든 역할을 assume 한 세션**으로 한다. 그래서 서버 계정 쪽 권한은 작게 둔다.

| 권한 | 용도 |
|---|---|
| `sts:GetCallerIdentity` | 등록 시작 때 서버 계정 ID 를 알려 줌 (`services_aws_account_create`) |
| `sts:AssumeRole` — 대상 `arn:aws:iam::*:role/DeployWizard*` | 사용자 계정 역할 위임 (ExternalId 필수). 퀵 생성이 만드는 `DeployWizardCrossAccountRole` 도 이 패턴에 이미 들어간다 |
| 소유자 본인 개발 배포(`users.server_aws_allowed`)용 ECS·ECR·IAM 권한 | **소유자 한 명용이다.** 쓰지 않으면 주지 않는다. 쓰면 별도 역할로 분리하고 `docs/aws-notes.md` 의 호출 목록과 맞춘다 |

## 필요한 `.env` 값 (운영)

| 키 | 값 / 메모 |
|---|---|
| `AUTH_ENABLED` | `true` |
| `AUTH_COOKIE_SECURE` | **`true`** (기본 `false`. HTTPS 에서만 쿠키가 가도록. `features/auth/router.py`) |
| `AUTH_ALLOWED_EMAILS` | 허용할 이메일. 다른 사용자를 넣기 전에 P4(실제 GitHub 확인)를 끝낸다 (D7 은 구현했으나 실제 GitHub 로 확인 안 됨) |
| `AWS_PROFILE` | **줄 자체를 넣지 않는다** (인스턴스 프로파일 사용). `AWS_PROFILE=` 처럼 빈 값으로 두면 systemd 가 빈 환경변수로 넘겨 boto3 가 `ProfileNotFound` 로 실패한다 (2026-12-15 서버에서 AWS 계정 연결이 500 으로 실패). 서비스 파일이 `UnsetEnvironment` 로도 막는다 |
| `AWS_REGION`, `ECS_EXECUTION_ROLE_ARN`, `ECS_INFRASTRUCTURE_ROLE_ARN` | 서버 계정의 값 (소유자 개발 배포를 쓸 때만 의미가 있다) |
| `CORS_ORIGINS` | 화면을 같은 주소로 서빙하면 비워도 된다 |
| `GOOGLE_CLIENT_ID_WEB/ANDROID` | 그대로. 단 콘솔의 승인된 JavaScript 원본에 `https://<도메인>` 추가 |
| `GITHUB_APP_*` | 그대로. 앱 설정의 Redirect URI·Setup URL 을 `https://<도메인>/api/accounts/github/oauth-callback`·`…/callback` 으로 변경. `.pem` 은 `GITHUB_APP_PRIVATE_KEY_PATH` |
| `APP_LINK_BASE` | 알림이 여는 앱 링크 (앱 스킴) |
| `MAIL_*` | 메일 알림을 쓸 때. 채운 뒤 `python scripts/check_mail.py --send` 로 시험 메일 1통 |
| `TRUSTED_PROXY_HEADER` | 갤러리 공개 읽기(분당 60회/클라이언트)의 클라이언트 키로 읽을 헤더 이름(예: `X-Forwarded-For`). **프록시·ALB 뒤에서는 꼭 설정한다** - 비우면 모든 방문자가 프록시 주소 하나로 보여 상한이 전체 공통이 되고 모두 429 를 받는다. 값은 첫 쉼표 앞 주소를 쓰므로 **프록시가 이 헤더를 덮어쓰거나 정리해 클라이언트가 보낸 값이 앞에 남지 않게** 해야 한다(안 그러면 방문자가 상한을 속일 수 있다). 서버가 프록시 없이 직접 열려 있으면 비워 둔다 |
| `BUILDER` | `local`(기본, 서버의 Docker 에서 빌드) 또는 `remote`(빌드마다 새 EC2 를 켠다 - 실제 AWS 미검증). 아래 "원격 빌더 켜기" |
| `BUILDER_BUCKET`, `BUILDER_LAUNCH_TEMPLATE_ID`, `BUILDER_JOB_ROLE_ARN` | `BUILDER=remote` 일 때만. 스택 출력값 `BuilderBucketName`, `BuilderLaunchTemplateId`, `BuilderJobRoleArn` 을 그대로 넣는다. 빠지면 시작 전에 한국어 오류. 그 밖의 `BUILDER_MAX_RUNNING`(2)·`BUILDER_MAX_MINUTES`(90)·`BUILDER_POLL_SECONDS`·`BUILDER_CONTEXT_MAX_MB`(300)는 `.env.example` 기본값을 쓴다 |
| `AWS_TEMPLATE_URL` | (선택) 퀵 생성 링크용 템플릿 주소. `python scripts/publish_template.py --yes` 가 출력하는 `AWS_TEMPLATE_URL=` 줄을 그대로 넣는다. 비우면 예전 수동 안내(템플릿 다운로드 + 콘솔 업로드 + ARN 붙여넣기)만 쓴다. `TEMPLATE_VERSION` 을 올릴 때마다 다시 발행하고 값을 바꾼다 |

### 비밀값 보관

| 값 | 잃으면 | 보관 |
|---|---|---|
| `SECRET_KEY` | **DB 의 암호화 값(ExternalId, 토큰 등)을 못 읽는다** | SSM + 서버 밖 사본 1벌 (DB 백업과 따로) |
| `BLIND_INDEX_KEY` | 이메일·푸시 토큰 검색이 깨진다 | 위와 같음 |
| `AUTH_JWT_KEY` | 로그인 토큰이 모두 무효 (다시 로그인하면 됨) | SSM |
| GitHub `.pem`, client secret | 앱에서 새로 발급 | SSM / 비밀번호 관리자 |

키를 바꿔야 할 때는 `scripts/migrate_login.py rotate-keys` (README "로그인 이전" 참고).

## 원격 빌더 켜기 (`BUILDER=remote`, 2026-12-20 서버 스택 사본 위에서 빌드·정리·타이머 실제 확인 - API 서버로 한 배포 한 바퀴는 미검증)

순서 (소유자 "예" 뒤에만 - 스택 업데이트와 빌드 시험은 요금이 나간다):
1. `deploy/server-stack.yaml` 로 스택 **업데이트** - 역할 `DeployWizardBuilderJob` 에 고정 이름이 있어 `--capabilities CAPABILITY_NAMED_IAM` 이 필요하다 (스택을 새로 만들 때도 같다). `LatestAmiId` 가 새 AMI 로 풀리면 서버 인스턴스가 교체될 수 있으니 **변경 세트를 먼저 본다**.
2. 스택 출력 `BuilderBucketName`·`BuilderLaunchTemplateId`·`BuilderJobRoleArn` 을 `.env` 의 `BUILDER_BUCKET`·`BUILDER_LAUNCH_TEMPLATE_ID`·`BUILDER_JOB_ROLE_ARN` 에 복사.
3. `.env` 에 `BUILDER=remote`, 서버 재시작.

알아 둘 것:
- 서버 역할에는 S3 권한이 없다. 서버는 `DeployWizardBuilderJob` 을 assume 해서 버킷을 만진다 - 서버 역할의 기존 `sts:AssumeRole`(`role/DeployWizard*`)이 그것을 허용하므로 **역할 이름이 `DeployWizard` 로 시작하는 데 기댄다**.
- **서버 시작 때 정리는 계정 안의 태그가 맞는 빌더 인스턴스(`managed-by=deploy-wizard` + `dw-role=builder`)를 전부 끈다.** 한 계정에서 서버를 둘 띄우면 서로의 진행 중인 빌드를 죽인다 (서버는 한 대가 전제 - "왜 EC2 한 대인가").
- `scripts/session_end.py`·`scripts/cleanup.py` 도 같은 태그의 빌더 인스턴스를 찾아 끈다 (`BUILDER=remote` 일 때). 작업 버킷은 지우지 않고(`Retain`), `jobs/` 객체는 하루 뒤 저절로 지워진다.
- 한 번에 켜는 빌더는 `BUILDER_MAX_RUNNING`(기본 2)대까지다. 빌더는 빌드하는 동안만 요금이 나간다 (t3.medium).
- 호출 모양과 실제로 확인 안 된 항목: [`aws-notes.md`](./aws-notes.md) "원격 빌더 호출".

## 열기 전 필수 (체크리스트)

- [x] **D7(쿠키 nonce) 구현.** 완료(브랜치 `feat/github-d7-nonce`) - 단 **실제 GitHub 로 확인 안 됨 (P4)**. 설치를 시작하는 화면의 호스트와 GitHub App 의 Setup URL·Callback URL 호스트를 같게 맞춘다 (쿠키가 호스트에 묶인다)
- [x] (2026-12-15 실제 확인) `AUTH_COOKIE_SECURE=true` 와 HTTPS 확인 (HTTP 로 들어오면 로그인 쿠키가 가지 않는다)
- [x] (2026-12-15) `AWS_PROFILE` 비움 + 인스턴스 프로파일 연결 (`check_aws.py` 자격 확인은 서버에서 아직 안 돌렸다)
- [x] (2026-12-20 실제 확인: 조직 멤버 계정으로 템플릿 v8, 번호를 직접 입력하는 흐름. 번호 자동 입력(v9 콜백)은 아래 항목에서 따로) 사용자 등록 흐름 실제 확인: AWS 계정 등록 → 화면의 퀵 생성 링크 → 계정 번호 입력 → 자동 확인 → `verified` (`AWS_TEMPLATE_URL` 이 없으면 예전 수동 흐름: 템플릿 업로드 → ARN 붙여넣기)
- [x] (2026-12-21 실제 확인: 조직 멤버 계정 + ssh 터널, 번호 없이 verified·삭제 35~46초·서버 꺼진 채 생성 60초. 공개 서버 도메인에서는 아직 안 해 봄) (번호 자동 입력을 쓸 때) `.env` 에 `AWS_CALLBACK_URL=https://<도메인>/api/accounts/aws/callback` 을 넣고 `publish_template.py --yes` 로 **v9 템플릿**을 올린 뒤 `AWS_TEMPLATE_URL` 을 v9 로 바꾼다. 비우면 꺼지고 번호를 직접 넣는다. 실제 AWS(두 번째 계정, 공개 서버) 확인 전: 사용자 계정에서 서버로 가는 호출이라 localhost 로는 시험되지 않는다. 확인할 것: 번호 없이 `verified` 가 되는지, 서버가 꺼져 있어도 스택이 `CREATE_COMPLETE` 가 되는지, 스택 삭제가 걸리지 않는지
- [ ] (퀵 생성을 쓸 때) 운영자가 자기 세션으로 `python scripts/publish_template.py --yes` 를 한 번 실행하고 출력된 `AWS_TEMPLATE_URL` 을 `.env` 에 넣는다 (실제 AWS 미검증). 이 스크립트를 돌리는 쪽에 `s3:CreateBucket`, `s3:PutBucketTagging`, `s3:PutBucketPublicAccessBlock`, `s3:PutBucketPolicy`, `s3:PutObject` 가 필요하다 - 서버의 인스턴스 역할에는 **필요 없다** (운영자 본인 세션에서 실행). 계정 수준 S3 퍼블릭 액세스 차단 설정이 켜져 있으면 `put_bucket_policy` 가 실패하니 그 설정을 먼저 확인한다
- [x] (2026-12-15 서버 도메인에서 연결 성공, G 항목별 확인은 아님) GitHub 연결 실제 확인 (P4: `docs/github-notes.md` 의 "확인 안 됨" 항목 G1b·G2·G6·G10c·G11 기록)
- [ ] **남의 레포를 서버에서 빌드한다.** `BUILDER=local` 이면 사용자 Dockerfile 이 서버와 같은 호스트에서 돈다 → 서버 역할 권한 최소화, 비밀값은 파일이 아닌 SSM, Docker 소켓은 서버 프로세스만 접근. 별도 인스턴스로 분리하는 `BUILDER=remote` 는 코드·스택이 있고(2026-12-20) 실제 AWS 시험이 남았다 - 위 "원격 빌더 켜기"
- [ ] 갤러리: 프록시·ALB 뒤라면 `TRUSTED_PROXY_HEADER` 를 설정하고 프록시가 그 헤더를 덮어쓰는지 확인 (위 표, 확인 방법은 "비용 안전장치와 프록시 확인"). 운영자 스크립트 `python scripts/gallery_admin.py` 는 운영 DB 에서 실제로 돌려 본 적이 없다
- [x] (2026-12-15) 백업: `data/wizard.db` 매일 S3 업로드(`deploy/backup-db.sh`, 타이머 03:30 KST, 30일 보관) - 복원 시험은 사본으로 확인. **키(`SECRET_KEY`·`BLIND_INDEX_KEY`)는 DB 백업에 없으니 서버 밖에 따로 보관해야 한다 (소유자 작업, 아직 안 함)**
- [ ] 비용 안전장치: AWS Budgets 알림 (명령은 위 "비용 안전장치와 프록시 확인"), `session_end.py` 는 개발 세션용이고 운영 서버는 시작 때 정리·빌더 타이머가 대신한다
- [ ] FCM V1 키를 EAS 에 등록, 앱 production 빌드

## 비용 안전장치와 프록시 확인 (소유자가 서버에서 한 번)

**AWS Budgets 알림** - 예상 밖의 요금을 하루 안에 알아채기 위한 것이다. 서버 계정에서 소유자 세션으로 한 번 만든다 (요금은 나가지 않는다):
```bash
aws budgets create-budget --account-id <계정번호> \
  --budget '{"BudgetName":"deploy-wizard-monthly","BudgetLimit":{"Amount":"50","Unit":"USD"},"TimeUnit":"MONTHLY","BudgetType":"COST"}' \
  --notifications-with-subscribers '[{"Notification":{"NotificationType":"ACTUAL","ComparisonOperator":"GREATER_THAN","Threshold":80,"ThresholdType":"PERCENTAGE"},"Subscribers":[{"SubscriptionType":"EMAIL","Address":"<알림 받을 메일>"}]}]'
```
금액과 메일은 소유자가 정한다. 이 호출은 `docs/aws-notes.md` 에 확인된 시그니처가 아니므로 처음 돌릴 때 `aws budgets create-budget help` 로 모양을 대조한다. 서버 쪽 안전장치는 이미 있다: 시작 때 빌더 인스턴스 정리, 빌더 자체 종료 타이머, `session_end.py`.

**프록시 헤더** - `deploy/Caddyfile` 이 `X-Forwarded-For` 를 실제 접속 주소로 덮어쓰고 `check_prod_ready.py` 가 `TRUSTED_PROXY_HEADER` 가 비면 실패로 알려 준다. 서버에서 실제로 덮어쓰는지는 이렇게 본다 (갤러리 공개 목록은 분당 60회 상한이다):
```bash
# 헤더를 속여 보내도 같은 주소로 세어지면(61번째부터 429) 정상이다
for i in $(seq 1 65); do curl -s -o /dev/null -w "%{http_code}\n" -H "X-Forwarded-For: 10.0.0.$i" https://<도메인>/api/gallery; done | sort | uniq -c
```
`200` 이 65번 모두 나오면 헤더를 덮어쓰지 않는 것이다 (Caddy 설정 확인). 갤러리 경로는 실제 공개 목록 주소에 맞춰 바꾼다.

## 알아 둘 것
- **멀티 유저 전 필수 (M7 후속) - 새 DB 는 해결**: 배포 번호(`d_id`)로 만드는 DB 이름(`dw-db-<d_id>`·스냅샷·`deploy-wizard/db-<d_id>`)에 소유 구분이 없어, `DELETE /api/me` 뒤 번호가 다른 사람에게 다시 배정되면 AWS 에 남은 자원과 겹친다. `deploys` 표에 `sqlite_autoincrement` 를 넣어 새 DB 는 번호를 다시 쓰지 않는다. 이미 있는 옛 `wizard.db` 는 표를 다시 만들 때까지 재사용될 수 있다. 운영 서버는 새 DB 로 시작하므로 해당 없음 (`milestones.md` M7).
- GitHub 연결의 nonce 쿠키(`dw_gh_nonce`)는 `__Host-` 접두어를 못 쓰는 경로(`/api/accounts/github`)라, **같은 도메인 아래에 믿을 수 없는 하위 도메인을 두지 않고** `AUTH_COOKIE_SECURE=true`(HTTPS)로 운영한다. 그렇지 않으면 하위 도메인에서 쿠키를 심어 넣는 공격이 가능하다.

- 서버 AWS 자격이 끊기면 등록·assume 이 **사용자 전체에게** 실패한다. 그래서 `AWS 계정 등록`은 이때 503 과 사용자용 문장("서버의 AWS 연결이 잠시 끊겨…")을 돌려준다 (`MESSAGE_SERVER_AWS_UNAVAILABLE`). 운영자는 서버 로그와 `check_aws.py` 로 본다.
- 개발 PC 의 `aws login` 은 최대 12시간이다 (`docs/aws-notes.md`). 운영에서는 쓰지 않는다.
- 사용자 AWS 계정에는 아무것도 상시 두지 않는다: 사용자가 만든 CloudFormation 스택(역할)만 남고, 배포 리소스는 `managed-by: deploy-wizard` 태그로 구분한다 (하드 룰 8).

## 홈페이지 화면 자동 캡처 (갤러리)
- 서버에서 이미지를 한 번 만든다: `docker build -t dw-screenshot:1 deploy/screenshot` (공식 playwright 이미지 2.4GB + 라이브러리, 디스크 약 3GB).
- `.env` 에 `SCREENSHOT_ENABLED=true` 를 넣고 서비스를 재시작해야 켜진다 (기본 꺼짐). 이미지 이름은 `SCREENSHOT_IMAGE`(기본 `dw-screenshot:1`).
- 사용자 앱의 자바스크립트가 컨테이너에서 돌기 때문에 인스턴스 메타데이터를 막는다: 메타데이터 홉 제한 1 (`server-stack.yaml` 의 `HttpPutResponseHopLimit: 1`). 2026-12-16 서버에 `modify-instance-metadata-options` 로 직접 적용했고, 컨테이너에서 토큰 요청이 실패(000)하고 서버 프로세스는 200 임을 확인했다. **스택 업데이트는 `LatestAmiId` 가 최신 AMI 로 풀리면 인스턴스가 교체될 수 있으니 변경 세트를 먼저 본다.**

## 서버 내림 (2026-12-16)
- 소유자 지시로 스택 `deploy-wizard-server` 를 지웠다: EC2·고정 IP 없음. 서버 안 DB 와 `.env` 키는 서버 밖에 백업이 없어 S3 DB 백업(`deploy-wizard-backup-…` 버킷, Retain)은 열 수 없다.
- **백업 버킷 이름 (2026-12-20 확인·수정)**: 백업 버킷 `deploy-wizard-backup-<계정>-<리전>` 은 `Retain` 이라 스택을 지워도 남는다. 그 이름으로 새 스택을 만들면 `BackupBucket` 이 겹쳐 실패해서, 템플릿에 `BackupBucketName` 파라미터를 두었다 (소유자 결정 2026-12-20: 옛 버킷은 지우지 않고 새 이름으로). 서버를 다시 올릴 때 `--parameter-overrides BackupBucketName=deploy-wizard-backup-2-<계정>-<리전>` 을 준다 (비우면 옛 이름, 첫 스택용). `deploy/bootstrap.sh` 는 스택 출력 `BackupBucketName` 을 쓰니 영향 없다. 또 윈도 AWS CLI 는 템플릿을 cp949 로 읽어 한글 주석이 있으면 실패하니 ASCII 사본을 만들어 쓴다.
- 다시 올리려면 `deploy/server-stack.yaml` 로 새 스택 → `deploy/bootstrap.sh` → DuckDNS IP 변경 → 새 `.env`(새 키) → 사용자는 계정을 다시 연결한다.
