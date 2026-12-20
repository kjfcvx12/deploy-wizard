# AWS 메모

Express Mode는 2025년 11월 신규 기능이라 AI가 없는 파라미터를 지어낸다 (기획서 06장). **여기 적힌 것만 검증된 것이다.**

## 검증 출처 (2026-09-21)

- 설치된 `botocore` 서비스 모델 — boto3 1.43.126 (처음 2026-09-21 에는 1.43.98 로 조회, 2026-11-16 에 1.43.126 으로 다시 확인), `ecs` 클라이언트를 코드로 조회
- Amazon ECS 개발자 안내서 — *Create your first Express Mode service using the AWS CLI*

> ⚠️ 시그니처는 검증했지만 **실제 AWS 호출은 아직 한 번도 돌려 보지 않았다.** 아래 "M1에서 확인할 것"이 남아 있다.

## API

| 호출 | 필수 | 선택 |
|------|------|------|
| `create_express_gateway_service` | `infrastructureRoleArn` | `executionRoleArn` `serviceName` `cluster` `healthCheckPath` `primaryContainer` `taskRoleArn` `networkConfiguration` `cpu` `memory` `cpuArchitecture` `scalingTarget` `tags` `taskDefinitionArn` |
| `describe_express_gateway_service` | `serviceArn` | `include=['TAGS']` |
| `update_express_gateway_service` | `serviceArn` | create와 같음 (`serviceName`·`cluster`·`tags` 제외) |
| `delete_express_gateway_service` | `serviceArn` | |

- `primaryContainer`: **`image`(필수)**, `containerPort`, `environment[{name,value}]`, `secrets[{name,valueFrom}]`, `command[]`, `awsLogsConfiguration{logGroup,logStreamPrefix}`, `repositoryCredentials{credentialsParameter}`
- `tags`: **소문자** `[{key, value}]` (ECR은 대문자 `Key`/`Value` — 섞지 말 것)
- `cpuArchitecture`: `X86_64` | `ARM64`
- `scalingTarget`: `minTaskCount` `maxTaskCount` `autoScalingMetric`(`AVERAGE_CPU`|`AVERAGE_MEMORY`|`REQUEST_COUNT_PER_TARGET`) `autoScalingTargetValue`
  - 우리는 서비스를 **처음 만들 때만** 보낸다 (사용자가 고른 값, 4개가 다 있을 때만). 재배포·복구의 `update`에는 보내지 않는다. 허용 범위(최대 작업 수, 목표값 등)는 **미검증** — 우리 쪽 상한은 `MAX_TASKS_CAP`(기본 4), 목표값은 CPU·메모리 1~100, 요청 수 1~100000으로 직접 막은 값이다. 이 상한은 **사용자가 고른 증설 설정에만** 적용된다. 증설을 고르지 않으면 `scalingTarget`을 보내지 않으므로 AWS 기본 오토스케일이 동작하고, 그 기본 최대 작업 수는 **미확인**이라 우리 상한이 막아 주지 않는다. 서비스 모델의 기본: 지표 `CPUUtilization`, 목표값 60.
- `cpu`·`memory` 표기 (botocore 1.43.126 서비스 모델로 확인, 2026-11-16): `cpu` = **CPU 단위 문자열**(`"256"` = 0.25 vCPU), `memory` = **MiB 문자열**(`"512"`). 우리는 프리셋 4개(256/512, 512/1024, 1024/2048, 2048/4096)만 서비스를 **처음 만들 때** 보낸다 (우선순위: 배포별 값 → `.env`의 `ECS_CPU`/`ECS_MEMORY` → 보내지 않음). `.env` 값은 **둘 다 있고 프리셋 쌍일 때만** 쓰고, 아니면 무시하고 경고를 남긴다 (비용 추정의 기본 사양도 같은 규칙: `shared/specs.py`).
- `taskDefinitionArn`은 `primaryContainer`·`executionRoleArn`·`taskRoleArn`·`cpu`·`memory`와 함께 쓸 수 없다.
- 기본값: 포트 80, CPU 기준 오토스케일(기본 최대 작업 수는 미확인 — 우리 `MAX_TASKS_CAP`은 적용되지 않는다), 기본 VPC의 퍼블릭 서브넷에 인터넷 연결 ALB.
- ⚠ **기본 사양 충돌 (2026-11-16)**: 예전 메모(개발 안내서 기준)는 기본값을 1 vCPU / 2 GB 라고 적었지만, botocore 1.43.126 서비스 모델은 `cpu` 기본 **256 (.25 vCPU)**, `memory` 기본 **512 MiB**라고 적는다. 어느 쪽이 맞는지 **미검증** — 사양을 안 정하고 만든 실제 서비스를 `describe`로 읽어 보기 전까지 믿지 않는다. 비용 추정은 `.env`에 유효한 `ECS_CPU`/`ECS_MEMORY` 쌍이 있으면 그 값(서비스 생성이 실제로 보내는 값), 없으면 모델 값(256/512)으로 계산하고 "확인 전"이라고 밝힌다.

### 응답에서 읽는 것

```
service.serviceArn
service.status.statusCode                      ACTIVE | DRAINING | INACTIVE
service.activeConfigurations[].ingressPaths[]  { accessType: PUBLIC|PRIVATE, endpoint }
```

주소 형식: `https://<service-name>.ecs.<region>.on.aws/`

정리 목록의 서비스 상태 (botocore 1.43.126 서비스 모델로 확인, 2026-11-16): 태그 API(`get_resources`)는 삭제가 끝난 `INACTIVE` 서비스의 태그도 계속 돌려준다. 그래서 `services_express_list_managed` 는 `ecs.describe_services(cluster=, services=[ARN...])`(한 번에 **10개까지**, 클러스터는 ARN `service/<클러스터>/<이름>` 에서 읽는다)로 다시 물어 `status == "INACTIVE"` 이거나 `failures[].reason == "MISSING"` 인 것은 뺀다. `DRAINING` 은 아직 끝나지 않았으니 남긴다. 호출이 실패하거나 클러스터가 없는 옛 형식 ARN 이면 확인하지 않고 남긴다.

배포 진행은 일반 ECS API로 본다: `list_service_deployments(service=arn)` → `describe_service_deployments(...)`.
`status`: `PENDING` `IN_PROGRESS` `SUCCESSFUL` `STOPPED` `STOP_REQUESTED` `ROLLBACK_REQUESTED` `ROLLBACK_IN_PROGRESS` `ROLLBACK_SUCCESSFUL` `ROLLBACK_FAILED`
`describe_service_deployments` 의 각 항목에는 `createdAt`(시간대 있는 datetime)이 있다 (botocore 1.43.x 서비스 모델, 2026-12-06 확인). `update_express_gateway_service` 직후 몇 초 동안은 `list_service_deployments(maxResults=1)` 가 **직전 배포(이미 SUCCESSFUL)** 를 돌려준다 (2026-12-06 실제 확인 - 갱신 3초 뒤 "배포 완료", 실제 끝은 8분 뒤). 그래서 `services_express_wait(..., since=)` 는 `createdAt` 이 없거나 `since - 10초`(`DEPLOY_SINCE_SKEW_SECONDS`, 이 PC 시계가 AWS 보다 빠를 수 있어서 - 실제로 2초 차이)보다 이른 배포를 "아직 시작 전"으로 보고 계속 기다린다. `since` 는 갱신·생성을 보내기 직전의 UTC 시각.

Express 배포 경보 읽기 (botocore 1.43.x 서비스 모델로 서명 확인 + 2026-12-06 실제 확인, 템플릿 v5): Express Mode 는 서비스를 만들 때 지표 수식 경보 `<클러스터>/<서비스 이름>/RollbackAlarm`(예: `default/dw-deploy-test-app-private-1/RollbackAlarm`)을 만들고 `ecs.describe_services(cluster=str, services=[str])` 의 `services[0].deploymentConfiguration.alarms` 에 `{alarmNames:[...], rollback: true, enable: true}` 로 건다. 경보 상태는 `cloudwatch.describe_alarms(AlarmNames=[str])` → `MetricAlarms[].StateValue`(`OK`|`ALARM`|`INSUFFICIENT_DATA`) - 지표 수식 경보도 `MetricAlarms` 에 들어온다. `Express_Service.services_express_rollback_alarm_state(session, service_arn)` 이 읽기만 한다: 하나라도 `ALARM` → `"ALARM"`, 전부 `OK`/`INSUFFICIENT_DATA` → `"OK"`, 경보 설정이 없거나·클러스터 없는 옛 ARN·`ClientError`/`BotoCoreError`(템플릿 v4 이하의 AccessDenied 포함) → `None`(모름). 경보·배포 설정은 바꾸지 않는다.

배포 실패 때 앱 로그 꼬리 읽기 (botocore 1.43.126 서비스 모델로 서명 확인 + 로그 위치는 2026-12-06 실제 확인, 템플릿 변경 없음 - `LogsRead` 에 `logs:DescribeLogStreams`·`logs:GetLogEvents` 가 이미 있다): 로그 위치는 `describe_express_gateway_service(serviceArn=)` → `service.activeConfigurations[0].primaryContainer.awsLogsConfiguration` = `{logGroup: "/aws/ecs/default/dw-<이름>-<16진 4자>", logStreamPrefix: "ecs"}`, 스트림 이름은 `ecs/Main/<작업 id>`. `logs.describe_log_streams(logGroupName=str, orderBy="LastEventTime", descending=True, limit=int)` → `logStreams[].logStreamName` (`orderBy=LastEventTime` 은 `logStreamNamePrefix` 와 같이 쓸 수 없어 접두어는 보내지 않는다), `logs.get_log_events(logGroupName=str, logStreamName=str, limit=int, startFromHead=False)` → `events[].message` (오래된 것부터). `Express_Service.services_express_app_log_tail(session, service_arn, limit=30)` 이 최근 5개 스트림 중 `creationTime` 이 가장 나중인(= 가장 최근에 뜬 작업) 스트림의 마지막 줄들을 읽기만 한다 - 실패한 재배포에서는 옛 작업이 아직 로그를 쓰고 있어 "마지막으로 쓴" 스트림이 죽은 새 작업의 것이 아닐 수 있다 - 로그 설정·스트림이 없거나 `ClientError`/`BotoCoreError` 면 빈 목록. 파이프라인은 배포 단계가 `Express_Error` 로 실패하고 서비스 ARN 이 있을 때만 부르고, 줄마다 `mask_text` 를 거쳐 배포 로그(`앱 로그 (마지막 N줄)`)와 해설 입력에 붙인다. 근거: 장애 시험 D2(`server.js` 2번째 줄 `throw`)·D4(start 스크립트 없음)는 둘 다 `배포 실패 (ROLLBACK_FAILED) :No rollback candidate was found to run the rollback.` 로만 끝났고 실제 원인(스택 트레이스, `MODULE_NOT_FOUND`)은 이 로그에만 있었다.

우리 판정 (`features/express/services.py`): `SUCCESSFUL` + 공개 주소 → 완료 · `STOPPED`/`ROLLBACK_*` 완료 → 실패.

## IAM 역할 (`scripts/setup_roles.py`)

| 역할 | 신뢰 주체 | 관리형 정책 |
|------|-----------|-------------|
| `ecsTaskExecutionRole` | `ecs-tasks.amazonaws.com` | `arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy` |
| `ecsInfrastructureRoleForExpressServices` | `ecs.amazonaws.com` | `arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices` |

방금 만든 역할은 전파에 1분쯤 걸린다. 바로 배포하면 `Unable to assume the service linked role`이 난다 → 기다렸다 다시.

## 내 자격증명 — `aws login` (액세스 키 없이)

검증 출처 (2026-10-06): 설치된 `botocore` 1.43.98 소스(`credentials.py`의 `LoginProvider`) + AWS CLI 사용 설명서 *Login for AWS local development using console credentials*. **2026-10-06 실제 로그인 확인** — IAM 사용자로 `aws login` → boto3가 방식 `login`으로 읽고 `sts:GetCallerIdentity`·`iam:GetRole`·`ec2:DescribeVpcs`·`cloudformation:ValidateTemplate` 성공.

- 브라우저에서 콘솔 로그인(OAuth 2.0 + PKCE)하면 임시 자격증명이 로컬에 저장된다. 우리 앱은 OAuth 클라이언트가 아니다 — AWS CLI가 받아 둔 것을 boto3가 읽는다. 코드는 `get_aws_session()` 그대로.
- 필요한 것: **AWS CLI 2.32.0 이상**, 파이썬 쪽은 **`awscrt`** (`requirements.txt`의 `boto3[crt]`). 없으면 `MissingDependencyException`.
- 권한: 루트는 그대로 됨. IAM 사용자·역할은 관리형 정책 **`SignInLocalDevelopmentAccess`** 필요.
- `aws login` → `~/.aws/config`에 `login_session = arn:aws:iam::<계정>:user/<이름>` + `region`. 토큰은 `%USERPROFILE%\.aws\login\cache\<sha256(login_session)>.json` (`AWS_LOGIN_CACHE_DIRECTORY`로 변경 가능).
- 이름 있는 프로파일: `aws login --profile <이름>` → `.env`의 `AWS_PROFILE=<이름>`. 비워 두면 `default`.
- 수명: 15분 단위로 자동 갱신, **전체 세션은 최대 12시간.** 지나면 `LoginRefreshRequired` → 다시 `aws login`. (`explains` 규칙이 한국어로 안내)
- 갱신은 `signin` 서비스의 `CreateOAuth2Token`을 **세션 리전**(`AWS_REGION`)의 엔드포인트(`https://signin.<region>.amazonaws.com`)로 부른다. 로그인할 때 고른 리전과 `.env`의 `AWS_REGION`을 같게 둔다.
- 확인: `python scripts/check_aws.py` (읽기 전용, `sts:GetCallerIdentity` 한 번).
- 자격증명 공급자 순서: 환경변수 키 → web identity → sso → `~/.aws/credentials` → **login** → process → config. 환경변수나 `credentials` 파일에 키가 남아 있으면 그쪽이 먼저 잡힌다.

- 만료를 실제로 봤다 (2026-10-07): 전날 17:40경 로그인한 세션으로 다음 날 아침 호출 → `Your session has expired or credentials have changed. Please reauthenticate using 'aws login'.` 작업을 시작할 때와 `scripts/session_end.py`를 돌리기 전에 `python scripts/check_aws.py`로 먼저 확인한다.

### `aws login`으로 확인할 것

- [ ] 로그인 리전과 `AWS_REGION`이 다를 때 갱신이 실패하는가 (지금은 `check_aws.py`가 경고만 한다)
- [ ] 12시간 세션이 긴 배포 도중 끝나면 어느 단계에서 어떤 문구로 실패하는가
- [ ] `aws login` 세션을 기반으로 한 `sts:AssumeRole`(M6 `get_assumed_session`)이 그대로 되는가

## 필요한 것

- 해당 리전에 **기본 VPC + 퍼블릭 서브넷**. 없으면 생성이 실패한다.
- 내 자격증명에 `ecs:*ExpressGatewayService`, `ecs:*ServiceDeployments`, `ecr:*`, `iam:PassRole`, `tag:GetResources`. 처음엔 넓게 열고 나중에 좁힌다 (최소 권한부터 하려다 이틀을 쓴다).

## M1에서 확인할 것

- [ ] `services_express_wait`의 완료 판정이 실제 상태 흐름과 맞는가 — 생성 직후 배포 기록이 언제부터 보이는가
- [x] `cpu` / `memory` 표기 — CPU 단위 문자열(`"256"`)과 MiB 문자열 (botocore 1.43.126 모델, 2026-11-16). 기본 사양은 위 "기본 사양 충돌" 참고
- [ ] 프리셋 4개(256/512, 512/1024, 1024/2048, 2048/4096)를 Express 가 모두 받는가 (작업 크기 조합 제한이 있는가) — **512/1024 는 2026-12-07 실제 확인** (`describe`의 `activeConfigurations[0].cpu=512, memory=1024`), 나머지 셋은 아직
- [ ] `cpu`·`memory`를 안 정하고 만든 서비스의 **실제 기본 크기** (`describe` 결과로 256/512 인지 1024/2048 인지)
- [ ] ALB 가 서비스마다 하나 생기는가, 여러 서비스가 공유하는가 (아래 "비용"의 "같은 VPC에서 25개 서비스까지 1개 공유"는 문서 기준이고 실제 확인 전. 비용 추정은 서비스마다 하나라고 가정한다)
- [ ] `scalingTarget`의 허용 범위 — **min 1·max 2·`AVERAGE_CPU`·70 은 2026-12-07 실제로 받아들여지고 `describe`에 그대로 나온다**; 나머지 한계(`minTaskCount=0`, 최대·목표값 상한)는 아직 — `minTaskCount=0`이 되는가, 최대 작업 수·목표값 한계는 얼마인가 (사용자가 고른 증설 설정에서만 우리는 최소 1 이상, 최대 `MAX_TASKS_CAP`로 막는다)
- [ ] 기본 오토스케일의 최대 작업 수(`maxTaskCount` 기본값) — 증설을 고르지 않은 서비스가 트래픽에 따라 몇 개까지 늘어나는가 (우리는 `scalingTarget`을 보내지 않아 `MAX_TASKS_CAP`이 막지 못한다. 비용 추정은 작업 1개 기준이고 이 사실을 가정에 적는다)
- [ ] 배포 서킷 브레이커 + 카나리 + 5XX 알람이 **롤백을 대신해 주는가**. 된다면 롤백을 직접 구현하지 않는다 (기획서 03장)
- [ ] Express Mode가 자동 생성한 ALB·보안그룹에 우리 `managed-by` 태그가 전파되는가 — M6의 "태그 기준 권한 한정"이 여기에 달려 있다
- [ ] 서비스 삭제 후 ALB가 실제로 회수되기까지 걸리는 시간
- [ ] `serviceName` 길이·문자 제한 (지금은 `dw-<레포 24자>-<d_id>`)

## M7 RDS·보안그룹·Secrets Manager 호출 (2026-12-07, 서명만 확인 - 실제 AWS 미검증)

검증 출처: 설치된 `botocore` 1.43.126 서비스 모델(`tests/test_databases_signatures.py` 가 아래 인자·응답 이름과 waiter 를 코드로 확인한다) + AWS Service Authorization Reference(RDS·EC2·Secrets Manager 페이지의 "API operations" 표, 2026-12-07 조회). **실제 호출은 한 번도 돌려 보지 않았다.** 아래 "M7에서 확인할 것"이 남아 있다.

정리 목록의 DB 자원 (2026-12-07, 서명만 확인 - 실제 AWS 미검증): `services_express_list_managed` 의 태그 API `ResourceTypeFilters` 에 `rds:db`, `rds:snapshot`, `rds:subgrp`, `secretsmanager:secret`, `ec2:security-group` 을 더했다. botocore 1.43.126 `GetResources` 문서: 형식은 `service[:resourceType]` 이고 "각 문자열은 리소스 ARN 에 들어 있는 것과 같다". 그래서 ARN 모양(`arn:aws:rds:<리전>:<계정>:db:<이름>`·`snapshot:<이름>`·`subgrp:<이름>`, `arn:aws:secretsmanager:…:secret:<이름>-<6글자>`, `arn:aws:ec2:…:security-group/<sg-id>`)에서 이 다섯 문자열을 얻었다. **실제로 이 필터로 우리 태그 자원이 나오는지는 아직 돌려 보지 않았다** (Task 13 실제 확인). 종류는 ARN 에서 읽고(`rds_instance`·`rds_snapshot`·`rds_subnet_group`·`secret`·`security_group`), 모르는 ARN·자동 스냅샷(`snapshot:rds:…`)은 목록에서 뺀다. `CopyTagsToSnapshot=True` 를 `create_db_instance`·`restore_db_instance_from_db_snapshot` 에 보내는 이유: `delete_db_instance` 는 `Tags` 인자가 없어(botocore 모델 확인) AWS 가 만드는 최종 스냅샷(`dw-final-*`)에 태그를 줄 수 없다. DB 의 태그를 스냅샷이 물려받게 해야 태그 목록(정리·작업 종료)에 최종 스냅샷이 보인다. 멈춤 스냅샷(`dw-stop-*`)은 `create_db_snapshot(Tags=)` 로 직접 태그한다. `scripts/cleanup.py` 는 이 목록의 것만 지운다: `delete_db_instance(SkipFinalSnapshot=True, DeleteAutomatedBackups=True)` -> `describe_db_instances` 로 사라질 때까지 -> `delete_db_snapshot`·`delete_db_subnet_group`·`delete_security_group`(DependencyViolation 은 다시 시도) -> `delete_secret(SecretId=<ARN>, ForceDeleteWithoutRecovery=True)`. 호출 서명은 위 표와 같다. 보안그룹은 `describe_security_groups(GroupIds=[<id>])` 로 이름을 읽어 `dw-db-sg-` 로 시작할 때만 지우고(태그가 있어도 다른 이름은 건너뜀), DB 인스턴스를 지우지 못한 배포의 비밀(`deploy-wizard/db-<번호>`)은 비밀번호를 잃지 않게 지우지 않는다. 만드는 중인 스냅샷(`InvalidDBSnapshotState`)은 다시 시도한다. 출력에는 비밀의 ARN 대신 이름만 쓴다. `scripts/session_end.py` 는 이 목록 중 기록으로 설명되지 않는 것만 알리고 아무것도 지우지 않는다.

### 호출 표

| 호출 | 필수 | 우리가 쓰는 선택 인자 |
|------|------|------------------------|
| `rds.create_db_instance` | `DBInstanceIdentifier` `DBInstanceClass` `Engine` | `MasterUsername` `MasterUserPassword` `AllocatedStorage` `VpcSecurityGroupIds` `DBSubnetGroupName` `PubliclyAccessible` `StorageEncrypted` `CopyTagsToSnapshot=True` `Tags` |
| `rds.create_db_snapshot` | `DBSnapshotIdentifier` `DBInstanceIdentifier` | `Tags` |
| `rds.restore_db_instance_from_db_snapshot` | `DBInstanceIdentifier` | `DBSnapshotIdentifier` `DBInstanceClass` `VpcSecurityGroupIds` `DBSubnetGroupName` `PubliclyAccessible` `CopyTagsToSnapshot=True` `Tags` (다른 인자를 안 보냈을 때의 기본 동작은 **미검증**) |
| `rds.delete_db_instance` | `DBInstanceIdentifier` | `SkipFinalSnapshot` `FinalDBSnapshotIdentifier` `DeleteAutomatedBackups` (`SkipFinalSnapshot` 을 켜고 `FinalDBSnapshotIdentifier` 를 같이 주면 오류 - 서비스 모델 설명) |
| `rds.describe_db_instances` | | `DBInstanceIdentifier` - 응답 `DBInstances[].DBInstanceStatus` `Endpoint.Address` `Endpoint.Port` `DBInstanceArn` |
| `rds.describe_db_snapshots` | | `DBInstanceIdentifier` `DBSnapshotIdentifier` `SnapshotType`(`manual`) `Marker` - 응답 `DBSnapshots[].DBSnapshotIdentifier` `Status`(`creating`·`available`·`failed`…) `Marker`(다음 쪽) |
| `rds.delete_db_snapshot` | `DBSnapshotIdentifier` | |
| `rds.create_db_subnet_group` | `DBSubnetGroupName` `DBSubnetGroupDescription` `SubnetIds` | `Tags` |
| `rds.delete_db_subnet_group` | `DBSubnetGroupName` | |
| `rds.describe_db_subnet_groups` | | `DBSubnetGroupName` |
| `ec2.create_security_group` | `GroupName` `Description` | `VpcId` `TagSpecifications` - 응답 `GroupId` |
| `ec2.authorize_security_group_ingress` | | `GroupId` `IpPermissions` (그룹 참조 허용은 `IpPermissions[].UserIdGroupPairs`) |
| `ec2.revoke_security_group_ingress` | | `GroupId` `IpPermissions` (넣을 때와 같은 모양). 규칙이 없으면 `InvalidPermission.NotFound` 또는 성공 응답 - 둘 다 끝난 것으로 본다. 서비스 삭제 뒤 호출한다 (안 거두면 작업 보안그룹 삭제가 `DependencyViolation`) |
| `ec2.delete_security_group` | | `GroupId` |
| `ec2.describe_security_groups` | | `GroupIds` `Filters` |
| `ec2.describe_vpcs` | | `Filters` - 응답 `Vpcs[].VpcId` `IsDefault` |
| `ec2.describe_subnets` | | `Filters` - 응답 `Subnets[].SubnetId` `VpcId` `AvailabilityZone` |
| `secretsmanager.create_secret` | `Name` | `SecretString` `Tags` - 응답 `ARN` |
| `secretsmanager.put_secret_value` | `SecretId` | `SecretString` |
| `secretsmanager.get_secret_value` | `SecretId` | 응답 `SecretString` |
| `secretsmanager.describe_secret` | `SecretId` | |
| `secretsmanager.delete_secret` | `SecretId` | `ForceDeleteWithoutRecovery` (`RecoveryWindowInDays` 와 같이 못 쓴다고 알려져 있으나 **미검증**) |
| `ecs.create_express_gateway_service` | (위 "API" 표) | `networkConfiguration{securityGroups[], subnets[]}` `primaryContainer.secrets[{name, valueFrom}]` |
| `ecs.update_express_gateway_service` | (위 "API" 표) | 같은 두 인자 |
| `ecs.describe_services` | `services` | `cluster` |

- 태그 모양이 서비스마다 다르다: RDS `Tags=[{Key,Value}]`, EC2 `TagSpecifications=[{ResourceType:'security-group', Tags:[{Key,Value}]}]`, Secrets Manager `Tags=[{Key,Value}]`, ECS Express `tags=[{key,value}]`(소문자). 전부 `managed-by: deploy-wizard` (hard rule 8).
- `networkConfiguration` (서비스 모델 설명): "VPC 서브넷과 보안그룹을 정한다. 주지 않으면 ECS 가 기본 VPC 설정으로 보안그룹을 알아서 만든다." `describe_express_gateway_service` 응답의 `service.activeConfigurations[].networkConfiguration` 에도 `securityGroups[]`·`subnets[]` 가 있다 - 실제로 값이 채워져 오는지는 **미확인**.
- `primaryContainer.secrets[].valueFrom` (서비스 모델 설명): "Secrets Manager 비밀의 **전체 ARN** 또는 SSM 파라미터 ARN". 우리가 쓰려는 `<secret_arn>:<json-key>::` (JSON 키 하나만 주입) 형식은 서비스 모델 설명에 **나오지 않는다** - 일반 ECS 작업 정의의 형식을 Express 도 받는지 **미확인**.
- 오류 코드 (서비스 모델로 확인): `DBInstanceNotFound`·`DBSnapshotNotFound`·`DBSnapshotAlreadyExists`·`InvalidDBInstanceState`·`DBSubnetGroupNotFoundFault`·`InvalidDBSubnetGroupStateFault`. EC2 의 `DependencyViolation`·`InvalidGroup.NotFound`·`InvalidGroup.Duplicate` 는 서비스 모델에 없어 EC2 문서 기준 (실제 확인 전).
- waiter (서비스 모델로 확인): `rds` `db_instance_available`, `db_instance_deleted`, `db_snapshot_available`. 보안그룹·Secrets Manager 에는 쓸 만한 waiter 가 없다 (`ec2` 의 `security_group_exists` 만 있다).

### 필요한 IAM 동작 (Task 9 가 쓴다)

출처 표시: **확인** = Service Authorization Reference 의 "API operations" 표에서 직접 확인(2026-12-07). **미확인** = 보지 못했다.

| 호출 | IAM 동작 (확인) | 같이 필요한 동작 (확인, 표에 함께 적힌 것) |
|------|-----------------|--------------------------------------------|
| `create_db_instance` | `rds:CreateDBInstance` | `rds:AddTagsToResource`, `iam:PassRole`(`iam:PassedToService`=`rds.amazonaws.com`), `rds:CreateTenantDatabase` |
| `create_db_snapshot` | `rds:CreateDBSnapshot` | `rds:AddTagsToResource` |
| `restore_db_instance_from_db_snapshot` | `rds:RestoreDBInstanceFromDBSnapshot` | `rds:AddTagsToResource`, `iam:PassRole`(`rds.amazonaws.com`), `rds:CreateTenantDatabase` |
| `delete_db_instance` | `rds:DeleteDBInstance` | `rds:AddTagsToResource`, `rds:CreateDBSnapshot`, `rds:DeleteTenantDatabase` (최종 스냅샷을 만들 때) |
| `describe_db_instances` | `rds:DescribeDBInstances` | |
| `describe_db_snapshots` | `rds:DescribeDBSnapshots` | |
| `delete_db_snapshot` | `rds:DeleteDBSnapshot` | |
| `create_db_subnet_group` | `rds:CreateDBSubnetGroup` | `rds:AddTagsToResource` |
| `delete_db_subnet_group` | `rds:DeleteDBSubnetGroup` | |
| `create_security_group` | `ec2:CreateSecurityGroup` | `ec2:CreateTags` (`TagSpecifications` 를 줄 때) |
| `authorize_security_group_ingress` | `ec2:AuthorizeSecurityGroupIngress` | `ec2:CreateTags` |
| `revoke_security_group_ingress` | `ec2:RevokeSecurityGroupIngress` | |
| `delete_security_group` | `ec2:DeleteSecurityGroup` | |
| `describe_security_groups` | `ec2:DescribeSecurityGroups` | |
| `describe_vpcs` | `ec2:DescribeVpcs` | |
| `describe_subnets` | `ec2:DescribeSubnets` | |
| `create_secret` | `secretsmanager:CreateSecret` | `secretsmanager:TagResource` (`Tags` 를 줄 때), `secretsmanager:PutResourcePolicy`·`ReplicateSecretToRegions` 는 표에 함께 적혀 있으나 우리는 정책·복제를 쓰지 않는다 |
| `put_secret_value` | `secretsmanager:PutSecretValue` | |
| `get_secret_value` | `secretsmanager:GetSecretValue` | |
| `describe_secret` | `secretsmanager:DescribeSecret` | |
| `delete_secret` | `secretsmanager:DeleteSecret` | |

**템플릿 버전은 6 그대로다 - 아직 공개하지 않았다 (소유자가 `publish_template.py --yes` 를 하기 전까지 v6 안에서 바꾼다).** **템플릿 v6 에서 실제로 준 권한** (`deploy_wizard_role.yaml`, 테스트 `test_template_db_actions_match_aws_notes_table` 가 위 표와 맞는지 확인한다). 위 표의 "같이 필요한 동작" 중 템플릿에 **넣은 것**: `rds:AddTagsToResource`, `rds:CreateDBSnapshot`, `ec2:CreateTags`, `secretsmanager:TagResource`. **넣지 않은 것**: `iam:PassRole`(RDS 에 역할을 넘기지 않는다), `rds:CreateTenantDatabase`·`DeleteTenantDatabase`(멀티테넌트용으로 보여 뺐다 - 일반 인스턴스에도 필요한지는 **미확인**, 실제 AWS 에서 AccessDenied 가 나면 그때 넣는다), `secretsmanager:PutResourcePolicy`·`ReplicateSecretToRegions`(안 쓴다). 쓰지 않아 뺀 것: `rds:ModifyDBInstance`, `rds:DescribeDBSubnetGroups`·`ListTagsForResource`, `ec2:RevokeSecurityGroupIngress`·`DeleteTags`, `secretsmanager:GetRandomPassword` (코드가 부르지 않는다).

| 문장(Sid) | 동작 | 범위 |
|-----------|------|------|
| `RdsCreateNew` | `rds:CreateDBInstance` `RestoreDBInstanceFromDBSnapshot` `CreateDBSubnetGroup` | **새로 만드는 것만, 이름 접두어** `db:dw-db-*` `subgrp:dw-db-sng-*` **+ 태그** `aws:RequestTag/managed-by` |
| `RdsCreateReferenced` | `rds:CreateDBInstance` `RestoreDBInstanceFromDBSnapshot` | **참조만 하는 리소스, 이름 접두어만 (태그 조건 없음)** `subgrp:dw-db-sng-*` `snapshot:dw-stop-*` `snapshot:dw-final-*` + 기본 `pg:default.*` `og:default:*`. `aws:RequestTag` 는 같은 호출이 참조만 하는 리소스에도 적용돼 거기에 걸면 거절되므로 나눴다. 새 DB·서브넷 그룹을 만드는 자원은 여기 없다 |
| `RdsManageDb` | `rds:DeleteDBInstance` `CreateDBSnapshot`(원본 DB) | `db:dw-db-*` **+ 태그** `aws:ResourceTag/managed-by` (**`db` 리소스의 `aws:ResourceTag` 지원은 미검증 - Task 0/13 에서 확인. 거절되면 DB 가 지워지지 않아 요금이 계속 나가므로 삭제를 가장 먼저 확인한다**). 원본 DB 를 여는 문장은 이것뿐이다 |
| `RdsManageNamed` | `rds:CreateDBSnapshot` `DeleteDBSnapshot` `DeleteDBSubnetGroup` | **이름 접두어만, `db` 자원 없음** `subgrp:dw-db-sng-*` `snapshot:dw-stop-*` `snapshot:dw-final-*`. 태그 조건을 못 거는 이유: DB 삭제 때 AWS 가 만드는 최종 스냅샷(`dw-final-*`)에는 그 순간 우리 태그가 없다. `db` 를 빼서 `RdsManageDb` 의 태그 조건이 무의미해지지 않는다 |
| `RdsTagOnCreate` | `rds:AddTagsToResource` | **이름 접두어만** `db:dw-db-*` `subgrp:dw-db-sng-*` `snapshot:dw-stop-*` `snapshot:dw-final-*`. 만들 때 `Tags` 를 주면 쓰이는 동작이라 그 순간에는 우리 태그가 없어 조건을 걸 수 없다 (이 때문에 이름만 맞는 `dw-db-*` DB 에는 태그를 달 수 있다 - 삭제·스냅샷은 여전히 태그가 있어야 한다) |
| `RdsServiceLinkedRole` | `iam:CreateServiceLinkedRole` | `arn:aws:iam::*:role/aws-service-role/rds.amazonaws.com/AWSServiceRoleForRDS` **+** `iam:AWSServiceName=rds.amazonaws.com`. 새 계정의 첫 RDS 인스턴스를 만들 때 AWS 가 서비스 연결 역할을 만든다. **동작·조건 키 이름은 RDS 사용 설명서의 서비스 연결 역할 정책 예시 기억에 따른 것으로 이 세션에서 문서를 직접 보지 못했다 - 미확인, 실제 실행에서 확인** |
| `RdsRead` | `rds:DescribeDBInstances` `DescribeDBSnapshots` | `*` (목록 조회, 읽기 전용) |
| `Ec2SecurityGroupCreate` | `ec2:CreateSecurityGroup` | `security-group/*` **+ 태그** `aws:RequestTag/managed-by` (새 보안그룹은 우리 태그가 있어야 한다) |
| `Ec2SecurityGroupCreateInVpc` | `ec2:CreateSecurityGroup` | `vpc/*`, **조건 없음** - 같은 호출이 VPC 도 리소스로 검사하는데 VPC 에는 요청 태그가 없다 (AWS 예제도 이렇게 나눈다) |
| `Ec2SecurityGroupTagOnCreate` | `ec2:CreateTags` | `security-group/*` **+** `ec2:CreateAction=CreateSecurityGroup` (만들면서 붙이는 태그만) |
| `EcsServiceLinkedRoles` (v8) | `iam:CreateServiceLinkedRole` | `AWSServiceRoleForECS`·`AWSServiceRoleForElasticLoadBalancing`·`AWSServiceRoleForApplicationAutoScaling_ECSService` **+** `iam:AWSServiceName` 셋. 새 계정에는 이 역할이 없어 `create_express_gateway_service` 가 "Unable to assume the service linked role" 로 실패한다 (2026-12-15 두 번째 계정에서 실제 확인). 마법사가 서비스를 만들기 전에 `create_service_linked_role` 로 없는 것만 만들고, 이미 있으면 AWS 가 `InvalidInput`("has been taken")으로 거절해 넘어간다. 조건 키는 RDS 줄과 같은 형식이며 **v8 위임 역할로 실행해 본 것은 아직 아니다** (개발 계정 관리자로 같은 세 역할을 만들어 보는 것은 확인) |
| `Ec2SecurityGroupManage` | `ec2:AuthorizeSecurityGroupIngress` `RevokeSecurityGroupIngress`(v7) `DeleteSecurityGroup` | `security-group/*` **+ 태그** `aws:ResourceTag/managed-by` |
| `Ec2Read` | `ec2:DescribeSecurityGroups` `DescribeVpcs` `DescribeSubnets` | `*` (목록 조회, 읽기 전용) |
| `SecretsCreate` | `secretsmanager:CreateSecret` `TagResource` | `secret:deploy-wizard/*` **+ 태그** `aws:RequestTag/managed-by` |
| `SecretsManage` | `secretsmanager:PutSecretValue` `GetSecretValue` `DescribeSecret` `DeleteSecret` | `secret:deploy-wizard/*` (이름 접두어) |
| 실행 역할 `DeployWizardReadOwnSecrets` | `secretsmanager:GetSecretValue` 하나 | `arn:aws:secretsmanager:*:<계정>:secret:deploy-wizard/*` 만 |

- 실행 역할 선택 근거: `features/express/services.py` 가 `create_express_gateway_service` 에 `executionRoleArn`(= `DeployWizardEcsTaskExecutionRole`, 템플릿의 `DeployWizardEcsExecutionRole`)을 넘기고, ECS 가 컨테이너 시작 때 `secrets` 를 풀어 넣는 일은 작업 **실행 역할**이 한다(ECS 안내서 *Required IAM permissions for Amazon ECS secrets*). 인프라 역할(`...InfrastructureRole`)은 ALB·보안그룹 같은 Express 인프라용이라 비밀 권한을 주지 않았다. 관리형 정책 `AmazonECSTaskExecutionRolePolicy` 에 `GetSecretValue` 가 들어 있다고 가정하지 않고 접두어 범위로 직접 줬다. 개발(자기 계정) 실행 역할은 `scripts/setup_roles.py` 가 같은 정책을 붙인다 (`put_role_policy`, 여러 번 해도 같다).
- 그룹 정책 평가 주의 (실제 AWS 확인 전): `RdsCreateReferenced` 의 리소스에 `pg:default.*`·`og:default:*` 를 넣은 것은 파라미터·옵션 그룹을 고르지 않을 때 기본 그룹이 함께 검사되기 때문이다. 실제 DB 를 만들어 보고 AccessDenied 문구에 다른 리소스가 나오면 그것을 더한다.

- 리소스 수준 한정: Secrets Manager 동작은 모두 `Secret` 리소스를 받고 `aws:ResourceTag/${TagKey}`·`aws:RequestTag/${TagKey}` 조건 키를 지원한다 (확인). `rds:CreateDBInstance` 는 `aws:RequestTag/${TagKey}` 를 지원하고 `rds:DeleteDBInstance` 의 리소스 유형은 `db` 하나다 (확인). **그 밖의 RDS·EC2 동작의 리소스 유형·태그 조건 키 지원은 부분 확인** (Service Authorization Reference 서비스 참조 JSON, 2026-12-07: `CreateDBInstance`·`RestoreDBInstanceFromDBSnapshot`·`CreateDBSnapshot`·`CreateDBSubnetGroup` 은 `aws:RequestTag/${TagKey}` 지원, `DeleteDBSnapshot`·`DeleteDBSubnetGroup`·`Describe*` 는 조건 키 없음 → 이름 접두어로 좁힌다. `DeleteDBInstance` 는 위 참조 JSON 에서는 조건 키가 없다고 읽었으나 템플릿은 `db` 에 `aws:ResourceTag/managed-by` 를 걸었다 - **`aws:ResourceTag` 가 `db` 에 통하는지 미검증, Task 0/13 에서 확인 (거절되면 DB 가 요금을 내며 남으니 삭제를 먼저 확인)**. EC2 는 `CreateSecurityGroup` 의 `aws:RequestTag`, `AuthorizeSecurityGroupIngress`·`DeleteSecurityGroup` 의 `aws:ResourceTag`, `CreateTags` 의 `ec2:CreateAction` 을 문서 지식으로 썼고 이 세션에서 표를 직접 보지는 못했다 - **실제 AWS 확인 전**).
- **미확인 (소유자 확인 필요)**:
  - **`kms:Decrypt` 가 실행 역할에 필요한가** - 비밀이 기본 키(`aws/secretsmanager`)로 암호화돼 있으면 필요 없다고 알려져 있다(우리는 고객 관리 키를 쓰지 않는다). **미검증** - Task 13 실제 확인에서 `secrets` 주입이 AccessDenied(KMS)로 막히면 그때 넣는다.
  - (v6 에서 처리: 실행 역할에 우리 접두어 비밀 읽기를 직접 줬다. 실제 주입은 Task 13 에서 확인) 작업 실행 역할(`DeployWizardEcsTaskExecutionRole`)이 `secrets` 를 주입받으려면 `secretsmanager:GetSecretValue` 가 필요하다고 알려져 있으나(ECS 안내서 *Required IAM permissions for Amazon ECS secrets*), 이 세션에서 안내서를 읽지 않았다. 관리형 정책 `AmazonECSTaskExecutionRolePolicy` 에 이미 들어 있는지도 **미확인**.
  - Express Mode 가 우리 `networkConfiguration` 의 보안그룹·서브넷을 쓰려고 호출자 권한으로 부르는 EC2 동작이 더 있는지 **미확인** (v4 에서 `ecs:RegisterTaskDefinition` 등을 이렇게 찾았다 - `CreateExpressGatewayService` 행 다시 확인).
  - `rds:CreateTenantDatabase`·`rds:DeleteTenantDatabase` 는 표에 "같이 필요"로 적혀 있지만 멀티테넌트 DB 용으로 보인다. 템플릿 v6 에는 넣지 않았다 - 일반 인스턴스에도 필요한지 **미확인** (Task 13 실제 확인에서 AccessDenied 가 나면 넣는다).
  - 에러 코드 이름(`DBInstanceAlreadyExists`, `InvalidDBInstanceState`, `DBSnapshotAlreadyExists`, `ResourceNotFoundException` 등)은 이 세션에서 확인하지 않았다 - 코드에서 쓰기 전에 서비스 모델의 `errors` 로 확인한다.

### M7에서 확인할 것 (R1 실제 확인 2026-12-07 - 개발 계정 `deploy-wizard` 프로파일, ap-northeast-2, d_id 9001 스파이크, 프로젝트 함수로 실행)

- [x] (확인 2026-12-07) `CopyTagsToSnapshot=True` 인 DB 를 `SkipFinalSnapshot=False`·`FinalDBSnapshotIdentifier` 로 지울 때 최종 스냅샷(`dw-final-*`)이 `managed-by: deploy-wizard` 태그를 물려받는다 (`list_tags_for_resource` 로 확인, 태그 API `rds:snapshot` 필터에도 나옴). 멈춤 스냅샷은 `create_db_snapshot(Tags=)` 의 태그가 그대로 붙는다. 이 확인은 **복원한 DB**(복원 호출의 `CopyTagsToSnapshot=True`·`Tags`)로 했다 - 복원한 DB 도 태그(`managed-by`)와 `CopyTagsToSnapshot=True`·`PubliclyAccessible=False`·`StorageEncrypted=True` 가 그대로였다
- [x] (확인 2026-12-07) 태그 API 가 `rds:db`·`rds:snapshot`·`rds:subgrp`·`secretsmanager:secret`·`ec2:security-group` 다섯 필터 모두 오류 없이 우리 태그 자원을 돌려준다. 주의 둘: (1) `rds:snapshot` 은 자동 스냅샷(`rds:dw-db-9001-<시각>`, `CopyTagsToSnapshot` 으로 우리 태그가 붙음)도 돌려준다 - `services_express_resource_of` 가 `rds:` 접두 이름을 뺀다(확인됨). 그 자동 스냅샷은 DB 를 지운 뒤에도 몇 분 남았다가 사라졌다. (2) `ec2:security-group` 은 **Express 가 만든 보안그룹 2개**(서비스 보안그룹 `default-<서비스>-vpc-...`, ALB 보안그룹 `ecs-express-gateway-alb-sg-...`)도 `managed-by` 태그와 함께 돌려준다 (서비스 `tags` 가 전파됨 - M1 "자동 생성 보안그룹에 태그 전파" 항목은 보안그룹에 한해 **예**, ALB 자체는 미확인). 이름이 `dw-db-sg-<번호>` 가 아니라 `cleanup.py` 는 건너뛰고, `session_end.py` 는 서비스가 떠 있는 동안 이 둘을 "확인 필요 ... 마법사가 지우지 않아요"로 보여 준다(소음). 서비스를 지우면 둘 다 함께 사라진다
- [x] (확인 2026-12-07) **Express 는 작업 보안그룹을 describe 응답으로 돌려준다** - 서비스가 `ACTIVE`·배포 `SUCCESSFUL` 이 된 뒤 `describe_express_gateway_service` 의 `activeConfigurations[0].networkConfiguration` = `{"securityGroups": ["sg-…" 1개], "subnets": ["subnet-…" 4개]}` (기본 VPC 의 서브넷 4개). `services_express_task_security_groups` 가 그 1개를 읽었고, `services_database_allow_from` 으로 DB 보안그룹에 `tcp 5432` ← 그 그룹 규칙을 넣은 뒤 `describe_security_groups` 에 규칙(`UserIdGroupPairs`)이 보였다. **결정: `DB_NETWORK_STRATEGY='read_service_sg'` 유지.** 생성 **직후**(배포 전)에도 이미 채워져 있는지는 보지 않았다 (코드의 재시도 6회가 그 경우를 맡는다). 복원하면 DB 보안그룹 id 가 새로 바뀌므로(`sg-…` 다른 값 확인) 허용 규칙을 다시 걸어야 하고, 같은 호출로 다시 걸어 규칙이 보였다
- [ ] (시험하지 않음) 우리 보안그룹을 `networkConfiguration`에 넘기면 ALB 헬스체크가 통과하는가 - `read_service_sg` 가 읽혀서 `custom_sg` 는 시험하지 않았다
- [x] (확인 2026-12-07) 같은 식별자(`dw-db-9001`)로 스냅샷에서 복원하면 엔드포인트 호스트가 **같다** (`host_same=True`). 그래서 `url` 비밀의 접속 주소도 그대로였다 (복원 뒤 비밀의 `url` 호스트가 엔드포인트와 일치, 키는 `username`·`password`·`url`)
- [x] (확인 2026-12-07) 걸린 시간 (`db.t4g.micro`, 20GB, 서울): DB 만들기→`available` **443초**(약 7분 23초), 멈춤 스냅샷 `available` **163초**, 스냅샷 뒤 DB 삭제(`SkipFinalSnapshot=True`)→사라짐 **92초**, 복원→`available` **423초**(약 7분), 복원한 DB 를 최종 스냅샷을 남기고 삭제 **278초**. Express 서비스 생성→배포 `SUCCESSFUL` **272초**(nginx, 256/512). 코드의 한도(만들기 30분·스냅샷 60분·삭제 30분)는 넉넉하다
- [ ] (부분 확인 2026-12-07 - **실패: 컨테이너가 못 떴다, 단 형식은 받아들여졌다**) `primaryContainer.secrets`의 `valueFrom` 형식 `<secret_arn>:<json-key>::`: `update_express_gateway_service` 가 `secrets=[{"name":"DATABASE_URL","valueFrom":"<arn>:url::"}]` 를 **받아들였고** `describe` 의 `activeConfigurations[].primaryContainer.secrets` 에 그대로(끝이 `:url::`) 돌아왔다. 그러나 작업이 시작하지 못해 서킷 브레이커가 약 5분 만에 `ROLLBACK_SUCCESSFUL`(`Service deployment rolled back because the circuit breaker threshold was exceeded.`)로 되돌렸다(서비스는 이전 이미지로 HTTP 200). 중단된 작업의 이유(원문, 계정·비밀 ARN 은 마스킹됨): `ResourceInitializationError: unable to pull secrets or registry auth: execution resource retrieval failed: unable to retrieve secret from asm: ... GetSecretValue, https response error StatusCode: 400 ... api error AccessDeniedException: User: arn:aws:sts::<계정>:assumed-role/ecsTaskExecutionRole/<세션> is not authorized to perform: secretsmanager:GetSecretValue on resource: <비밀 ARN> because no identity-based policy allows the secretsmanager:GetSecretValue action`. **원인은 형식이 아니라 개발 계정 실행 역할 `ecsTaskExecutionRole` 에 비밀 읽기 권한이 없는 것** (관리형 정책 `AmazonECSTaskExecutionRolePolicy` 만 붙어 있고 `DeployWizardReadOwnSecrets` 인라인 정책이 없음 - `scripts/setup_roles.py` 를 다시 실행하지 않았다, 소유자 몫). 관리형 정책에 `GetSecretValue` 가 들어 있지 않다는 것도 이로써 확인. 그래서 **JSON 키(`:url::`) 추출이 실제로 값을 주는지, KMS 권한이 필요한지는 미확인** - 소유자가 `python scripts/setup_roles.py` 를 다시 실행한 뒤 Task 13 에서 확인한다. 안 되면 대안: 비밀 전체 JSON 을 환경변수 하나로 주입(`valueFrom` = 전체 ARN)하고 앱이 파싱, 또는 `url` 만 든 별도 비밀
- [x] (확인 2026-12-07) 서비스 연결 역할: 개발 계정에 `AWSServiceRoleForRDS` 가 이미 있다 (`iam:GetRole`, 만든 날 2026-05-29). 그래서 이번 `create_db_instance` 는 역할을 만들 필요가 없었다 - **새 계정의 첫 RDS 에서 `iam:CreateServiceLinkedRole`(`RdsServiceLinkedRole` 문장)이 필요한지는 이 확인으로 검증되지 않는다**
- [ ] (시험하지 않음) `rds:DeleteDBInstance` 의 `aws:ResourceTag` 조건(`RdsManageDb`)이 `db` 에 통하는가 - 개발 프로파일은 위임 역할(템플릿)을 쓰지 않아 이 확인에서는 조건이 걸리지 않았다. 삭제 자체(최종 스냅샷 있/없이)는 개발 프로파일로 모두 성공했다. 위임 역할로의 확인은 Task 13 에서

## 함정 (기획서 06장)

| 함정 | 대응 | 코드 |
|------|------|------|
| arm64 이미지 → `exec format error` | 항상 `--platform linux/amd64` | `builds/services.py` |
| ECR 토큰 12시간 만료 | 푸시할 때마다 새로 받는다 | `services_build_login` |
| 첫 배포까지 대부분 권한 오류 | 에러의 `not authorized to perform` 뒤 동작 이름이 빠진 권한 | `explains` 규칙 |
| 실습하고 그냥 둔 리소스 | `python scripts/cleanup.py --yes` | `managed-by` 태그 기준 |

## IAM 역할 (M6 — 교차 계정, 진행 중)

`scripts/setup_roles.py`의 두 역할(실행 역할, 인프라 역할)은 개발자 자신의 계정에 만드는 것이었다. M6는 **사용자 계정**에 역할 세 개를 만든다 — 템플릿: `features/accounts/cloudformation/deploy_wizard_role.yaml` (⚠ 미검증, 아래 체크리스트 참고).

| 역할 | 신뢰 주체 | 용도 |
|------|-----------|------|
| `DeployWizardCrossAccountRole` | 우리 AWS 계정(`arn:...:root`) + `sts:ExternalId` 조건 | 우리 서버가 `sts:AssumeRole`로 빌리는 역할. ECS Express 생성/관리, ECR 생성/푸시, CloudWatch Logs 읽기, 두 실행 역할에 대한 `iam:PassRole` |
| `DeployWizardEcsTaskExecutionRole` | `ecs-tasks.amazonaws.com` | `setup_roles.py`의 `ecsTaskExecutionRole`과 동일 정책, 사용자 계정에 |
| `DeployWizardEcsInfrastructureRole` | `ecs.amazonaws.com` | `setup_roles.py`의 `ecsInfrastructureRoleForExpressServices`와 동일 정책, 사용자 계정에 |

이름에 접두어를 붙인 이유 (2026-10-06): 실제 계정을 조회해 보니 `ecsTaskExecutionRole`이 이미 있었다. 흔한 이름이라 그대로 쓰면 스택 생성이 이름 충돌로 실패한다. 코드 상수는 `features/accounts/services.py`의 `CFN_*_ROLE_NAME` — 템플릿과 어긋나면 테스트가 깨진다. **Express Mode가 인프라 역할 이름을 가리는지는 미검증** (가이드의 이름은 예시로 보고 바꿨다).

스택을 만들 때 콘솔에서 "IAM 리소스 생성 승인" 체크가 필요하다 — `validate_template` 결과 `CAPABILITY_NAMED_IAM` (2026-10-06 실제 호출로 확인, 템플릿 문법도 통과).

흐름: 사용자가 우리 화면에서 템플릿 다운로드 → 자기 콘솔에서 스택 생성(파라미터: `TrustedAwsAccountId`, `ExternalId` — 둘 다 화면이 만들어 보여준 값) → 출력된 `RoleArn`을 화면에 붙여넣음 → 우리 서버가 `sts:AssumeRole` 검증.

원클릭 CloudFormation 퀵 생성 링크는 2026-11-29부터 지원한다 (아래 "퀵 생성 링크와 템플릿 공개"). `AWS_TEMPLATE_URL` 이 없으면 예전처럼 다운로드 후 콘솔에 수동 업로드만 보여준다.

### 템플릿 변경 이력 — 이미 만든 스택은 업데이트해야 반영된다

| 날짜 | 변경 | 없으면 생기는 일 |
|------|------|------------------|
| 2026-10-06 | 역할 이름 `DeployWizardEcs*` | (새 스택부터 적용) |
| 2026-10-06 | `s3:ListAllMyBuckets`, `s3:ListBucket`(`cf-templates-*`), `s3:DeleteObject`(`cf-templates-*/*-deploy_wizard_role.yaml`) | [템플릿 파일 삭제]가 403 |
| 2026-10-06 | `ecr:DeleteRepository` | 연결된 계정의 배포 [삭제]가 ECR 단계에서 AccessDenied — 이미지가 남아 저장 요금이 계속 나간다 |
| 2026-10-06 | 버전 표시: 위임 역할에 태그 `template-version: '2'` + 자기 역할에 대한 `iam:GetRole` | 화면이 버전을 못 읽어 0으로 보고 "스택 업데이트 필요"를 띄운다 |
| 2026-12-06 | v3: `ecs:CreateCluster`(`cluster/default`만), `tag:GetResources` | 계정에 default 클러스터가 없으면 연결된 계정 배포가 `deploying`에서 AccessDenied(`ecs:CreateCluster`, 실제 확인) / `session_end.py`·`cleanup.py`가 연결된 계정 리소스를 "확인 못 함" |
| 2026-12-06 | v4: `ecs:RegisterTaskDefinition`, `ecs:CreateGateway`, `ecs:AssociateGatewayWithCluster` - Express Mode 가 호출한 쪽 권한으로 부르는 동작 ([Service Authorization Reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonelasticcontainerservice.html) 의 `CreateExpressGatewayService`·`UpdateExpressGatewayService` 행) | 연결된 계정 배포가 `deploying`에서 AccessDenied(`ecs:RegisterTaskDefinition`, 실제 확인) |
| 2026-12-06 | v5: `cloudwatch:DescribeAlarms`, `ecs:DescribeServices` (Sid `RecoveryRead`, 읽기 전용) - 자동 복구가 Express 배포 경보(`RollbackAlarm`)가 꺼지기를 기다리는 데 쓴다 | 경보 상태를 못 읽어(AccessDenied → `None`) 자동 복구가 경보를 기다리지 않고 예전처럼 진행된다. `ecs:DescribeServices` 가 없으면 `services_express_list_managed` 의 INACTIVE 거르기도 연결된 계정에서 조용히 "남겨 둠"으로 떨어진다 (v5 부터 동작) |
| 2026-12-07 | v6: DB 기능 - 위임 역할에 RDS(`RdsCreateNew`·`RdsCreateReferenced`·`RdsManageDb`·`RdsManageNamed`·`RdsTagOnCreate`·`RdsServiceLinkedRole`·`RdsRead`)·EC2 보안그룹(`Ec2*`)·Secrets Manager(`Secrets*`) 권한, 실행 역할에 우리 비밀 읽기(`DeployWizardReadOwnSecrets`). 위 "템플릿 v6 에서 실제로 준 권한" 표 참고 (실제 AWS 미검증) | v5 스택의 연결 계정에서 DB 를 만들려는 배포가 `provisioning_db` 단계에서 "이 계정은 DB 권한이 없는 옛 템플릿(v5)이에요. [스택 업데이트] 후 다시 시도하세요"로 멈춘다 (DB 없는 배포는 그대로 된다). 스택 업데이트 뒤에도 실행 역할에 비밀 읽기가 없으면 컨테이너가 시작하지 못한다 |
| 2026-12-09 | v7: `Ec2SecurityGroupManage` 에 `ec2:RevokeSecurityGroupIngress` (우리 태그 보안그룹만) - 서비스를 지운 뒤 DB 접속 허용 규칙을 거둔다 (2026-12-09 위임 역할로 실제 확인) | v6 스택에서도 배포·DB 는 그대로 된다. 멈춤·삭제 때 규칙을 못 거둬 배포 로그에 경고가 남고, DB 를 `keep` 으로 남기면 서비스 정리가 끝나지 않을 수 있다 |
| 2026-12-15 | v8: `EcsServiceLinkedRoles` - 위임 역할이 ECS·로드밸런서·오토스케일링 서비스 연결 역할을 만들 수 있다 (새 계정 첫 배포용) | v7 이하 스택은 [스택 업데이트] 전에는 역할을 만들지 못한다. 새 계정에서 첫 배포가 "ECS service linked role exists" 오류로 실패하면 관리자 권한으로 `aws iam create-service-linked-role` 를 세 서비스에 대해 한 번 실행한다 (오류 해설 규칙이 안내) |

**소유자 몫 (v6, AWS 쓰기라 소유자가 확인한 뒤에만):** 연결된 계정마다 [스택 업데이트] → 퀵 생성 링크를 쓰는 서버라면 `python scripts/publish_template.py --yes` 로 `templates/deploy_wizard_role-v6.yaml` 을 공개하고 `.env` 의 `AWS_TEMPLATE_URL` 을 새 주소로 바꾼다. 개발(자기 계정) 실행 역할에는 `python scripts/setup_roles.py` 를 한 번 다시 실행한다 (비밀 읽기 정책 추가, 여러 번 해도 같다). 이 작업은 에이전트가 하지 않았다.

**템플릿의 권한을 바꾸면 반드시 함께:** 템플릿의 `template-version` 태그 값과 `features/accounts/services.py`의 `TEMPLATE_VERSION`을 같이 올린다(어긋나면 테스트가 깨진다). 그러면 기존 연결의 화면에 "스택 업데이트 필요"와 [스택 업데이트] 버튼이 자동으로 뜬다. 사용자 계정의 역할은 사용자만 바꿀 수 있어서 우리가 대신 업데이트할 수 없다. **퀵 생성 링크를 쓰는 서버라면 한 가지 더:** 공개되는 객체 이름이 `templates/deploy_wizard_role-v<TEMPLATE_VERSION>.yaml` 이므로, 버전을 올린 뒤에는 `python scripts/publish_template.py --yes` 를 다시 실행하고 `.env` 의 `AWS_TEMPLATE_URL` 을 새 주소로 바꿔야 한다. 안 하면 새로 연결하는 계정이 옛 템플릿으로 스택을 만들어 곧바로 "스택 업데이트 필요"가 뜬다.

2026-10-06 실제 확인: 소유자 계정의 `deploy-wizard` 스택을 변경 세트로 업데이트 → `DeployWizardTrustRole`만 `Modify`(교체 없음), `UPDATE_COMPLETE`. 그 뒤 위임 역할로 `iam:GetRole` 태그 읽기(버전 2), `s3:ListAllMyBuckets`·`s3:ListBucket`·`s3:DeleteObject`(템플릿 파일 1개 삭제) 모두 성공.

콘솔에서 템플릿 파일을 올리면 AWS가 `cf-templates-<해시>-<리전>` 버킷을 만들고 `<시각><난수>-deploy_wizard_role.yaml`로 저장한다 (2026-10-06 실제 확인, 버전 관리 꺼짐). 설계 제약 8(태그 붙은 것만 정리)의 예외: 이 파일은 태그가 없지만 파일 이름으로 우리 것임을 가린다. 버킷과 다른 파일은 지우지 않는다.

### 멈춤 / 다시 켜기 (2026-10-06, 실제 AWS 미검증)

- 멈춤 = `delete_express_gateway_service`만. ECR 이미지·기록은 남긴다. 다시 켜기 = 저장된 `image_uri`로 `create_express_gateway_service` (같은 `serviceName`).
- [x] 서비스 삭제 직후(DRAINING) 같은 이름으로 다시 만들 수 있는가 — **못 만든다** (`InvalidParameterException: Unable to Start a service that is still Draining`, 2026-11-15). 멈춤 뒤 다시 켜기까지 약 10분 걸렸다. `services_express_create` 가 이 메시지면 `deploy_timeout`(1200초) 안에서 다시 시도한다. 서비스 삭제 뒤 ALB(`ecs-express-gateway-alb-*`)는 약 8분 뒤 저절로 사라진다
- [x] 다시 켠 뒤 주소가 전과 같은가 — **다르다** (2026-11-15 실제 확인: 서비스를 다시 만들면 주소가 새로 생긴다)
- [ ] 마지막 서비스를 내리면 ALB 요금이 실제로 멈추는가 (위 "M1에서 확인할 것"의 ALB 회수 시간과 같은 질문)
- [ ] 삭제 후 남는 것이 있는가 — CloudWatch 로그 그룹, 보안그룹. `python scripts/cleanup.py`로 확인

### M6에서 확인할 것 (CFN 템플릿 관련, 전부 미검증)

- [ ] `ecs:*ExpressGatewayService`가 `aws:RequestTag`/`aws:ResourceTag` 조건을 실제로 지원하는가
- [ ] ECR 액션(`ecr:PutImage` 등)을 `arn:aws:ecr:*:*:repository/deploy-wizard/*`로 좁힐 수 있는가 (지금 템플릿은 `Resource: "*"`)
- [ ] Express Mode가 만드는 CloudWatch 로그 그룹 이름 규칙 (지금 `logs:*`도 `Resource: "*"`) - 2026-12-06 에 `/aws/ecs/default/dw-<이름>-<16진 4자>` 를 실제로 봤다 (위 "배포 실패 때 앱 로그 꼬리 읽기"). 규칙으로 확정하지는 않았다
- [ ] 위임받은 세션(`get_assumed_session`)으로 `create_express_gateway_service` 호출 시, **대상 계정에** 새로 만든 두 실행 역할 ARN이 실제로 통하는가 — 코드는 2026-10-06부터 연결된 계정이면 `.env` 값이 아니라 그 계정의 역할 ARN을 넘긴다 (`services_aws_account_role_arns`). 그전에는 개발 계정 역할을 그대로 넘겨서 무조건 실패했을 것
- [x] 사용자 계정에 `ecsTaskExecutionRole`이 **이미 있으면** 스택 생성이 이름 충돌로 실패한다 → 템플릿 역할 이름을 `DeployWizardEcs*`로 바꿔 해결 (2026-10-06)
- [ ] 루트 자격증명은 `sts:AssumeRole`을 못 한다 — 우리 쪽(위임하는 쪽)은 IAM 사용자여야 한다
- [ ] `sts:AssumeRole`의 기본 세션 수명(1시간)이 배포 하나(클론~배포 완료)를 끝내기에 충분한가 — 대형 레포/느린 빌드일 때

### 역할 등록 관문 - 틀린 ExternalId 시험 (2026-11-29, 켬 모드만, 실제 AWS 미검증)

켬 모드(`AUTH_ENABLED=true`)에서 역할을 등록·재확인할 때 `get_assumed_session` 을 **틀린 난수 ExternalId** 로 한 번 더 부른다 (`services_aws_account_role_gate`). 새 AWS 호출은 없다 - 이미 쓰는 `sts:AssumeRole` 과 `sts:GetCallerIdentity`(서버 계정 id 비교)뿐이고 `ExternalId` 는 AssumeRole 의 표준 파라미터다.
- 이 시험이 성공하면 역할의 신뢰 정책이 `sts:ExternalId` 를 요구하지 않는다는 뜻이다(AWS 는 필요 없는 ExternalId 를 무시한다) - 서버 자격증명으로 assume 되는 임의의 역할이 사용자 배포에 쓰이는 것을 막으려고 거절한다.
- 코드는 `AccessDenied`/`AccessDeniedException` 만 "ExternalId 를 본다"의 증거로 본다. 다른 오류(스로틀·네트워크)는 확인 실패로 닫는다(503, 상태 변경 없음). 첫 assume 의 확정 아닌 오류도 같다 - 붙인 역할을 저장하지 않는다.
- [ ] 실제 AWS 에서 ExternalId 조건이 있는 역할에 틀린 ExternalId 로 assume 하면 `ClientError` 코드가 `AccessDenied` 인가 — 문서상 그렇지만 이 계정에서 한 번도 확인하지 않았다. 다른 코드가 오면 정상 역할이 503 으로 막힌다(안전한 쪽)

### 퀵 생성 링크와 템플릿 공개 (2026-11-29, 실제 AWS 미검증)

링크 형식 (AWS 문서 "Use quick-create links to create CloudFormation stacks"로 확인):
`https://{region}.console.aws.amazon.com/cloudformation/home?region={region}#/stacks/create/review?templateURL={S3 주소, URL 인코딩}&stackName={이름}&param_{파라미터 이름}={값}`
- `templateURL` 은 S3 주소여야 한다. 공개 읽기가 필요한지·콘솔이 어떻게 가져오는지는 문서에 적혀 있지 않다 - 아래 스크립트는 공개 읽기로 만든다 (**실제 링크가 열리는지는 미확인**).
- IAM 승인(`CAPABILITY_NAMED_IAM`)을 링크로 미리 체크하는 파라미터는 없다 - 사용자가 직접 체크한다.
- `NoEcho` 파라미터는 링크가 **무시한다** - 템플릿의 `TrustedAwsAccountId`·`ExternalId` 는 `NoEcho` 가 아니다 (테스트 `test_template_parameters_are_not_noecho_and_role_name_matches` 가 지킨다). 파라미터 이름은 대소문자를 구분한다.
- `stackName` 은 영숫자·하이픈, 영문자로 시작, 128자 이하 (`deploy-wizard`). 같은 이름의 스택이 이미 있을 때의 동작은 문서에 없다 - 기존 "이미 있으면 업데이트" 안내가 받는다.
- 스택 리전(사용자 선택)과 템플릿 S3 버킷 리전(서버 리전)이 다를 때 콘솔이 템플릿을 가져오는지는 미확인.
- 위임 역할 이름 상수 `CFN_CROSS_ROLE_NAME`(`features/accounts/services.py`) = 템플릿의 `DeployWizardTrustRole` `RoleName` (테스트가 지킨다). `POST /aws/{a_id}/connect` 가 이 이름과 계정 번호로 ARN 을 만든다.

`scripts/publish_template.py`(기본은 계획만, `--yes` 가 실제 실행)가 쓰는 S3 호출 - 설치된 botocore(1.43.126) 서비스 모델의 입력 모양으로 확인했다 (네트워크 호출은 하지 않았다):

| 호출 | 쓰는 파라미터 |
|------|---------------|
| `head_bucket` | `Bucket`, `ExpectedBucketOwner` (없으면 404, 남의 것이면 403) |
| `create_bucket` | `Bucket`, `CreateBucketConfiguration={"LocationConstraint": <리전>}` (`us-east-1` 은 생략). `BucketAlreadyOwnedByYou` 는 무시 |
| `put_bucket_tagging` | `Bucket`, `Tagging={"TagSet":[{"Key","Value"}]}` - `managed-by=deploy-wizard` (태그 전체를 덮어쓴다) |
| `put_public_access_block` | `Bucket`, `PublicAccessBlockConfiguration` - `BlockPublicAcls`·`IgnorePublicAcls` 는 `True`, `BlockPublicPolicy`·`RestrictPublicBuckets` 만 `False` |
| `put_bucket_policy` | `Bucket`, `Policy`(JSON 문자열) - `Principal:"*"` 에 `s3:GetObject` 를 `arn:aws:s3:::<버킷>/templates/*` 에만 허용 |
| `put_object` | `Bucket`, `Key=templates/deploy_wizard_role-v<TEMPLATE_VERSION>.yaml`, `Body`, `ContentType` |

- 버킷 이름 `deploy-wizard-templates-<서버 계정 번호>` (리전 = `AWS_REGION`). 정책을 붙이려면 `put_public_access_block` 이 `put_bucket_policy` 보다 먼저여야 한다. 모든 호출은 같은 값을 덮어쓰므로 여러 번 실행해도 같다 (버킷이 있으면 만들지 않는다).
- 객체 목록(`s3:ListBucket`)과 쓰기는 열지 않는다. 템플릿에는 비밀이 없다 (ExternalId 는 링크가 따로 싣는다).
- **정리 스크립트와의 관계**: `scripts/cleanup.py` 는 태그 API 로 `ecs:service`·`ecr:repository` 만 찾고, `scripts/session_end.py` 는 거기에 사용자 계정의 `cf-templates-*` 안 템플릿 사본만 더한다 - 이 버킷(S3)은 둘 다 **건드리지 않는다**. 용량이 수 KB 라 요금이 사실상 없어 "남겨 두는 것"으로 둔다. 지우려면 직접: 객체 `templates/*` 삭제 -> 버킷 삭제 (소유자 확인 후).
- [ ] 실제 AWS 에서 스크립트를 한 번 실행해 보고, 링크를 열어 템플릿이 읽히는지(공개 읽기로 충분한지) 확인 - 소유자가 `--yes` 를 승인한 뒤

### 운영 복구 (2026-11-10, 실제 AWS 미검증)

자동 복구(`features/incidents/recovery.py`)가 쓰는 AWS **쓰기**는 위 "API" 표의 `update_express_gateway_service` 하나뿐이다 (`services_express_update`). 그 밖에는 읽기만 한다: 배포 경보 상태(`ecs.describe_services` + `cloudwatch.describe_alarms`, 위 "Express 배포 경보 읽기")와 이번 배포 완료 대기(`services_express_wait(..., since=)` - `describe_express_gateway_service`·`list_service_deployments`·`describe_service_deployments`). 삭제·사양 변경·크기 조절·경보/배포 설정 변경·로그/이벤트 수집 없음.

- **배포 경보 (2026-12-06 실제 확인, `docs/worklog/2026-12-06.md` "M9")**: Express Mode 는 서비스마다 오류율 경보 `RollbackAlarm` 을 배포 설정에 걸어 둔다(rollback=true, CANARY 5 %, bake 3분). 나쁜 버전이 5xx 를 내는 동안 경보가 `ALARM` 이라 그때 보낸 갱신(우리 되돌리기·재시작)은 ECS 가 bake 중에 취소한다 - 배포 상태 `ROLLBACK_SUCCESSFUL`, 사유 `Service deployment rolled back because of one or more active alarms.`, 서비스는 나쁜 이미지 그대로. Express API 에는 경보·배포 설정 인자가 없다. 트래픽이 없으면 경보가 꺼진다(`notBreaching`) - 마법사의 1분 헬스체크만으로도 `ALARM` 이 유지된다.
- **그래서 복구 순서** (`Recovery_Service.services_recovery_act`): 이 배포의 헬스체크를 멈춤(`Health_Service.services_health_pause`) -> 경보를 `RECOVERY_ALARM_POLL_SECONDS`(30초)마다 읽으며 `RECOVERY_ALARM_WAIT_SECONDS`(900초, 잠든 횟수로 셈)까지 기다림 -> 끝까지 `ALARM` 이면 갱신을 보내지 않고 멈춤(`ALARM_BLOCKED_DETAIL`, `needs_action`). `OK` 거나 모르면(`None`, 템플릿 v4 이하 계정 포함) 예전처럼 진행 -> 기다리는 사이 바뀌었을 수 있어 직전 확인(`services_recovery_check_final`)을 한 번 더 -> 보내기 직전 UTC 시각을 `since` 로 잡고 갱신 -> `services_express_wait(..., since=)` 로 **이번 배포**만 기다림 -> 헬스체크 다시 켬(어떻게 끝나도 `finally`) -> 검증. **경보가 늦게 켜진다 (2026-12-06 R1 실제 확인)**: 경보는 오류보다 몇 분 늦게 켜진다(03:01 부터 500, 경보 `ALARM` 은 03:05:42). 보낼 때 `OK` 였어도 bake(3분) 중에 켜져 AWS 가 취소한다. 그래서 **경보 사유로 취소됐을 때만** 헬스체크를 멈춘 채 경보를 다시 기다렸다 `RECOVERY_ALARM_RETRIES`(1)번 더 보낸다. 다른 사유의 취소는 다시 보내지 않는다. **한계 (R4, 2026-12-06)**: 경보가 `OK` 로 읽혀 보낸 재시도도, 마법사가 검사를 멈춘 사이에 공개 주소로 들어온 요청 몇 건(로드밸런서 지표로 확인, 인터넷 탐색 요청으로 보임)이 500 을 받아 1분 만에 다시 `ALARM` 이 돼 취소된 적이 있다. 요청이 적으면 5xx 한 건이 오류율 100 % 라서다. 마법사가 막을 수단이 없어 두 번 취소되면 `needs_action` 으로 둔다.
- 대기가 `ROLLBACK_SUCCESSFUL` 로 끝나면(AWS 가 이번 배포를 취소하고 이전 배포로 돌아감) 조치는 `failed`, 사유는 AWS 사유에 `alarm` 이 있으면 `ALARM_ROLLED_BACK_DETAIL`("AWS 가 Express Mode 배포 경보 때문에 … 취소했습니다. 서비스는 복구 전 이미지 그대로입니다"), 아니면(회로 차단기 등) `AWS_ROLLED_BACK_DETAIL` + 마스킹한 AWS 사유. 인시던트 근거·`incident_needs_action` 알림도 마지막 동작이 취소됐으면 이 사유를 쓴다. 재시작이 취소돼도 되돌리기는 이어서 한다. 이미지가 그대로라 배포 기록이 맞으므로 되돌리기여도 "기록 미반영" 표식을 남기지 않는다. `ROLLBACK_FAILED` 는 서비스가 어느 이미지인지 알 수 없어 예전처럼 다룬다(되돌리기면 표식을 남긴다).
- **알려진 빈틈 (범위 밖)**: 나쁜 버전이 5xx 를 내는 동안 사용자가 고친 커밋을 보통 재배포해도 같은 경보에 걸려 취소될 수 있다. 파이프라인은 헬스체크를 멈추지 않는다.

- **재시작** = 지금 `image_uri` 그대로 `update` 호출. 같은 이미지여도 새 서비스 배포가 생긴다 (2026-12-06 실제 확인 - 같은 커밋 825e20d 재배포 01:52:56 → 배포 01:52:58 생성, 02:00:57 `SUCCESSFUL`). 그 배포가 건강하지 않던 작업을 실제로 정상으로 되살리는지는 **미검증**이다. 안 되살리면 검증(정상 3연속)에 실패해 곧바로 되돌리기로 넘어간다.
- **되돌리기** = 직전 정상 릴리스(`deploy_releases.state='previous'`, `healthy_since`가 있고 `image_uri`가 있는 것)의 이미지로 `update` 호출. 그 이미지가 ECR에 **아직 있어야** 한다. `scripts/session_end.py`(`services_deploy_session_end`)와 배포 삭제는 저장소를 지우므로, 그때 그 배포의 `previous` 릴리스를 `old`로 바꿔 되돌리기 대상에서 뺀다 (`current` 행은 다시 켤 때 같은 태그로 다시 빌드되니 둔다). 없는 이미지로 `update`를 부르면 Express `update`는 이미지 문자열을 **그대로 받아들이고** 실패는 작업 시작 시점(서킷 브레이커·`services_express_wait` 시간 초과)에야 드러날 가능성이 크다 — **미검증**. 그 경우 시도는 `failed`, 인시던트는 `needs_action`이 된다.
- 인자는 파이프라인 재배포와 같다: `port`, `health_check_path`, 환경변수(`environment`)를 매번 같이 보낸다 (`primaryContainer`를 통째로 바꾸기 때문).
- 자동 재시작·되돌리기는 **지금 저장된 환경변수 값**을 보낸다. 저장만 하고 아직 배포하지 않은 환경변수 수정이 재시작과 함께 반영될 수 있다 (감수한 위험).
- 되돌리기는 릴리스마다 저장하지 않는 **지금의 포트·`health_check_path`**를 그대로 쓴다. 그 사이 포트를 바꿨다면 이전 이미지가 맞지 않아 검증이 실패하고 `needs_action`이 된다.
- [x] 같은 이미지 `update`가 새 배포를 일으키는가 - **그렇다** (2026-12-06 실제 확인: 같은 커밋 825e20d→825e20d 재배포 01:52:56, 새 배포 01:52:58 생성, 02:00:57 `SUCCESSFUL`). 건강하지 않던 작업이 그 배포로 정상이 되는지는 아직 보지 못했다
- [x] 이미지만 바꾼 `update`가 `ROLLBACK_*` 배포 상태를 거치지 않고 끝나는가 - 배포 경보가 `ALARM` 이면 **아니다** (`ROLLBACK_SUCCESSFUL`, 2026-12-06 실제 확인). 경보가 꺼진 상태의 되돌리기 성공은 아직 실제로 보지 못했다

### 원격 빌더 호출 (2026-12-20, 서명만 확인 · 실제 AWS 미검증)

`BUILDER=remote` 일 때 `features/builds/remote.py`·`remote_job.py` 가 쓰는 AWS 호출 전부다. 설치된 botocore(1.43.126) 서비스 모델의 입력 모양으로 **2026-12-20 에 확인했다** (`get_service_model(...).operation_model(...).input_shape.members` - 파라미터 이름과 중첩 구조만 봤고 네트워크 호출은 하지 않았다). 설계: [`superpowers/specs/2026-12-17-remote-builder-design.md`](./superpowers/specs/2026-12-17-remote-builder-design.md).

EC2 - **서버 자신의 세션**으로 부른다 (사용자 계정 세션이 아니다). 서버 역할 권한은 `deploy/server-stack.yaml` 의 `Builder*` 문장:

| 호출 | 쓰는 파라미터 | 코드 |
|------|---------------|------|
| `run_instances` | `LaunchTemplate={"LaunchTemplateId": <BUILDER_LAUNCH_TEMPLATE_ID>, "Version": "$Latest"}`, `MinCount=1`, `MaxCount=1`, `ClientToken=<작업 번호>`, `UserData=<문자열>`, `TagSpecifications=[{"ResourceType": "instance", "Tags": [managed-by, dw-role=builder, dw-deploy=<d_id>]}]` | `builder_ensure_started` |
| `terminate_instances` | `InstanceIds=[...]` (끝난 작업 한 대, 또는 정리가 찾은 여러 대) | `builder_terminate`, `services_builder_sweep` |
| `describe_instances` | `Filters=[{"Name": "tag:managed-by", "Values": [...]}, {"Name": "tag:dw-role", "Values": ["builder"]}, {"Name": "instance-state-name", "Values": [...]}]` + `NextToken` (쪽 나뉜 목록을 끝까지) - 자리 세기(`pending`·`running`)와 정리(`pending`·`running`·`stopping`·`stopped`). `InstanceIds=[<id>]` - 한 대의 상태(죽었는지) 확인 | `builder_running_count`, `services_builder_sweep`, `builder_instance_state` |

- `UserData` 는 문자열 그대로 넘긴다 (botocore 가 base64 로 바꾼다). 서명 주소 두 개(에이전트·`step-1`)만 들어 있고 ECR 로그인 토큰 같은 비밀은 없다.
- `ClientToken` = 작업 번호 (같은 요청을 다시 보내도 인스턴스가 둘 생기지 않는다). `Version` 은 `$Latest` 문자열이다 (스택 업데이트가 새 버전을 만들면 따라간다).
- 시작 템플릿에는 `IamInstanceProfile` 이 없다 - 빌드 인스턴스에는 AWS 자격이 없다. 태그는 템플릿이 아니라 위 `run_instances` 가 붙인다.
- 서버가 자리(`BUILDER_MAX_RUNNING`)를 세는 `describe_instances` 와 `run_instances` 는 같은 락 안에서 부른다.

STS - 서버 세션이 작업 역할을 받는다:

| 호출 | 쓰는 파라미터 |
|------|---------------|
| `assume_role` | `RoleArn=<BUILDER_JOB_ROLE_ARN>`, `RoleSessionName=deploy-wizard-<8자>`, `DurationSeconds=3600`. **`ExternalId` 를 보내지 않는다** (서버 자신의 역할이라 신뢰 정책에 ExternalId 조건이 없다). `get_assumed_session(role_arn, None, base_session)` 그대로 (`Aws_Account_Service.services_aws_account_builder_job_session`) |

S3 - **작업 역할 세션**으로 부른다 (버킷 `BUILDER_BUCKET`, 키는 모두 `jobs/<작업 번호>/` 아래). 클라이언트는 `Config(signature_version="s3v4")`:

| 호출 | 쓰는 파라미터 |
|------|---------------|
| `get_object` | `Bucket`, `Key`, `Range="bytes=<오프셋>-"` (로그를 이어 읽을 때만). 없는 키는 `NoSuchKey`/404, 오프셋이 끝이면 `InvalidRange` (빈 값으로 취급) |
| `put_object` | `Bucket`, `Key`, `Body` (에이전트 소스·빌드 폴더 tar.gz·단계 객체) |
| `delete_object` | `Bucket`, `Key` |
| `list_objects_v2` | `Bucket`, `Prefix=jobs/<작업 번호>/`, `ContinuationToken` (정리 때, `IsTruncated`/`NextContinuationToken` 로 끝까지) |
| `delete_objects` | `Bucket`, `Delete={"Objects": [{"Key"}...], "Quiet": True}` (1000개씩) |
| `generate_presigned_url` | `"get_object"` 또는 `"put_object"`, `Params={"Bucket", "Key"}`, `ExpiresIn=3600` (네트워크 호출 없음 - 로컬 서명) |

- 작업 역할 권한(`BuilderJobRole`): `jobs/*` 의 `s3:GetObject`·`PutObject`·`DeleteObject` + 버킷의 `s3:ListBucket`. **`ListBucket` 에는 `s3:prefix` 조건이 없다** - 있으면 없는 키를 GET 할 때 404 가 아니라 403 이 온다. 서버는 403 을 "없음"으로 취급하지 않는다 (`store_get`). 서버 역할에는 S3 권한이 없다.
- **왜 작업 역할을 쓰나**: 서버 인스턴스 프로파일 자격으로 서명한 주소는 그 자격이 갱신될 때 같이 죽는다 (최악 약 5분 뒤). 작업 전체는 최대 90분이라 한 번 서명한 주소로는 끝까지 못 간다. 그래서 단계를 낼 때마다 작업 역할을 새로 assume 해(1시간짜리 세션) 서명한다. 이름이 `DeployWizard*` 라 서버 역할의 기존 `AssumeUserRoles` 문장(`role/DeployWizard*`)이 assume 을 이미 허용한다 - **이 이름 패턴에 기대고 있으니 역할 이름을 바꿀 때 서버 역할 정책도 같이 본다.**
- 작업 전체 상한은 `BUILDER_MAX_MINUTES`(기본 90, 설정 검증 없음). 인스턴스 안의 `sleep <분>m; shutdown -h now` 타이머와 서버의 시간 초과 확인이 같이 지킨다. **서명 주소 3600초보다 길어도 안전한 이유**: 주소와 작업 역할 세션(`DurationSeconds=3600`)은 단계를 낼 때마다 새로 만들어 3600초를 새로 받고, 한 단계는 제한시간(최대 1800초)+여유(120초, 첫 단계는 +600초) 안에 끝나므로 그 단계의 주소는 단계가 도는 동안 항상 살아 있다. 서버는 단계 시간을 (작업 상한까지 남은 시간 - 여유)로 줄이고, 60초도 못 쓰면 새 단계를 내지 않고 인스턴스를 끈다(`builder_clamp_timeout`). 한도를 넘긴 뒤 인스턴스가 사라진 걸 알면 "멈췄어요"가 아니라 "작업 시간 한도"로 알린다. 최악 비용은 t3.medium 90분 약 $0.06 이다.

botocore 로 확인한 모양 (2026-12-20): `RunInstances` 입력에 `LaunchTemplate`(`LaunchTemplateId`·`LaunchTemplateName`·`Version`)·`MinCount`·`MaxCount`·`UserData`·`ClientToken`·`TagSpecifications`(`ResourceType`·`Tags`) 있음. `TerminateInstances` 입력 = `InstanceIds`(+`DryRun`·`Force`·`SkipOsShutdown`). `DescribeInstances` 입력 = `Filters`(`Name`·`Values`)·`InstanceIds`·`NextToken`·`MaxResults`. `AssumeRole` = `RoleArn`·`RoleSessionName`·`DurationSeconds`·`ExternalId`(선택) 등. S3 `GetObject` = `Bucket`·`Key`·`Range`, `PutObject` = `Bucket`·`Key`·`Body`, `DeleteObject` = `Bucket`·`Key`, `DeleteObjects` = `Bucket`·`Delete`(`Objects`·`Quiet`), `ListObjectsV2` = `Bucket`·`Prefix`·`ContinuationToken` (응답에 `Contents`·`IsTruncated`·`NextContinuationToken`).

**아직 확인 안 된 것 (실제 시험 = 계획 Task 7, 요금 발생 - 소유자 "예" 뒤에):**
- [ ] 스택 업데이트(`CAPABILITY_NAMED_IAM`)가 이 템플릿으로 되는지, 서버 인스턴스가 교체되지 않는지 (변경 세트 먼저)
- [ ] `docker build --progress plain` 이 AL2023 의 docker 에서 되는지 (BuildKit 여부, 로그 모양)
- [ ] `systemctl start docker` 뒤에 `DOCKER-USER` 체인이 있는지 (`iptables -I DOCKER-USER ... 169.254.169.254 -j DROP`), `iptables-nft` 설치 포함
- [ ] UserData 의 `sleep 90m` 모양 (`nohup bash -c 'sleep 90m; shutdown -h now'`) 이 셸에서 그대로 도는지
- [ ] `RunInstances` 조건 키: 인스턴스 문장의 `aws:RequestTag/managed-by`·`aws:RequestTag/dw-role`·`ec2:LaunchTemplate` (`ArnEquals`, 시작 템플릿 ARN 하나로 고정 - 처음엔 `ec2:IsLaunchTemplateResource` 였는데 UserData 를 덮어쓰면 거짓일 수 있어 바꿨다. 이 키가 인스턴스 리소스에서 값을 받는지 확인), 나머지 리소스 문장(볼륨·네트워크 인터페이스·서브넷·이미지·이 보안 그룹)이 조건 없이 충분한지, `CreateTags` 의 `ec2:CreateAction=RunInstances`, `TerminateInstances` 의 두 태그 조건
- [ ] EBS 루트 볼륨 `Encrypted: true` 를 계정 기본 키(`aws/ebs`)로 쓰는데, 계정 기본 키를 바꿔 둔 계정이면 `RunInstances` 에 KMS 권한이 더 필요할 수 있다
- [ ] `RunInstances` 가 `snapshot/*` 리소스 ARN 을 요구하는지 (AMI 의 스냅샷 - 서버 역할 문장에 없다)
- [ ] 서버 인스턴스 프로파일에서 작업 역할을 assume 하면 세션이 정말 1시간(3600초)인지, 서명 주소가 그만큼 사는지
- [ ] 이 역할로 없는 키를 GET 하면 403 이 아니라 404 인지 (서버·에이전트가 의존한다)
- [ ] 켜지는 데 걸리는 시간 (1~3분은 추정)과 실제 비용
- [ ] AL2023 의 `python3`(3.9)에서 에이전트(`features/builds/agent/agent.py`)가 도는지
- [ ] 악의적 레포(메타데이터·환경변수·도커 소켓 접근 시도)가 막히는지, 남은 인스턴스 0 (시작 정리·`session_end.py`·`cleanup.py`)

### 원격 빌더 실제 시험 결과 (2026-12-20, 개발 계정, 시험 전용 스택 `deploy-wizard-builder-probe`)

서버 스택이 내려가 있어 `deploy/builder-probe-stack.yaml`(서버 역할 대신 `ProbeServerRole`, 권한 문장은 서버 스택에서 복사 - `tests/test_builder_probe_stack.py` 가 같은지 본다)로 시험하고 스택은 지웠다. `python scripts/builder_probe.py --yes`. 서버 스택 위의 시험은 같은 날 아래 "서버 스택 위 시험"에서 했다.

통과한 것 (실제 AWS):
- `RunInstances` 조건 키 통과: `ec2:LaunchTemplate` ArnEquals + `aws:RequestTag/*`, 보안 그룹·서브넷·볼륨·이미지 문장 모두 AccessDenied 없이 인스턴스가 켜졌다 (`ec2:IsLaunchTemplateResource` 를 `ec2:LaunchTemplate` 으로 바꾼 판단이 맞았다).
- `docker build --progress plain` 이 AL2023(`docker 25.0.18`, `dnf install docker iptables-nft`)에서 된다 (BuildKit 출력 `#N 0.2 줄` 형식). 로그 스트림·`inspect`(USER·ENTRYPOINT·CMD)·ECR 푸시(시험 저장소) 정상. 비밀번호 값이 로그에 없다.
- 시간: 켜기 요청부터 빌드 끝까지 86초(작은 alpine 빌드), 푸시 8초. 시작 템플릿 한 번 켜는 데 `dnf install` 이 약 70초.
- 악의적 Dockerfile: `169.254.169.254` 의 메타데이터 GET·IMDSv2 토큰 PUT 모두 막힘, `RUN env` 에 서버 비밀·서명 주소 없음, `/var/run/docker.sock`·호스트 `/var/lib/cloud` 가 빌드 컨테이너에 안 보인다.
- 서버 역할(시험 역할)로 빌더가 아닌 인스턴스 `TerminateInstances`(DryRun) → `UnauthorizedOperation` (관리자 대조군은 `DryRunOperation`).
- 끝난 뒤 인스턴스가 스스로 `terminated`, `services_builder_sweep` 0줄, `jobs/` 객체 0개 (정상·악의적·강제 종료 시나리오 모두).

시험이 찾아 고친 버그 두 개:
1. **서명 주소가 전역 주소(`s3.amazonaws.com`)로 만들어져** S3 가 `AuthorizationQueryParametersError: the region 'ap-northeast-2' is wrong; expecting 'us-east-1'`(400)을 돌려주고, 인스턴스가 에이전트를 못 받아 꺼졌다. S3 클라이언트에 `region_name`·`endpoint_url=https://s3.<리전>.amazonaws.com`·가상 호스트 주소 방식을 준다 (`remote_job.py` `store_client`, 시험 `test_presign_uses_regional_endpoint`).
2. **빌드 중 인스턴스를 강제로 끄면 사용자 빌드 실패(`명령 실패 (exit 1) :docker build`)로 보였다** - 꺼지는 인스턴스에서 에이전트가 죽어 가는 docker 의 실패를 올리고 죽는다. 빌더 문제가 아니라 사용자 Dockerfile 탓으로 읽혀 자가수정으로 들어갈 뻔했다. 빌드·설정 읽기 단계의 실패 결과에 인스턴스가 `shutting-down` 등이면 `Builder_Unavailable`("빌드 인스턴스가 빌드 도중 꺼졌어요") (`builder_run_step`; 올리기 단계는 끝나면 스스로 끄는 설계라 제외).

서버 스택 위 시험 (같은 날, `deploy/server-stack.yaml` 의 ASCII·백업 버킷 이름만 바꾼 사본으로 스택 `deploy-wizard-server-test` 를 만들고 SSM 으로 서버 인스턴스에서 `builder_probe.py --on-server` 실행, 끝나 스택 삭제): 인스턴스 프로파일 자격이 서버 세션일 때 정상 빌드(83초)·악의적 폴더·강제 종료·빌더가 아닌 인스턴스(서버 자신) 끄기 거부(`UnauthorizedOperation`)·**버려진 작업(단계를 안 내면 `BUILDER_MAX_MINUTES`=2 에 맞춰 인스턴스가 스스로 꺼짐, 켠 지 154초)** 모두 통과 (25 통과 / 실패 0 / 기록 3). 원 템플릿 `deploy/server-stack.yaml` 은 이전 서버의 `Retain` 백업 버킷과 이름이 겹쳐 그대로는 새로 만들 수 없다 (`deploy-wizard-backup-<계정>-<리전>` 이 이미 있다) - 서버를 정식으로 다시 올릴 때 알아 둘 것. ECR 푸시는 서버 역할에 ECR 권한이 없어 이 시험에서 건너뛰었다 (PC 시험에서는 통과).

확인하지 못한 것:
- 서명 주소가 실제로 3600초 가는지(1시간 대기), 90분 타이머 값 그대로(2분으로 줄여 타이머 동작은 확인), 90분짜리 작업.
- `DOCKER-USER` 차단이 홉 제한 1(`HttpPutResponseHopLimit`)과 별개로 효과가 있는지 - 둘 다 켜져 있어 어느 쪽이 막았는지는 모른다.
- 동시 빌드(`BUILDER_MAX_RUNNING`), 큰 빌드 폴더, 실제 레포 빌드, Node/Python 외 빌드. 서버 시작 때 정리(`sweep`)와 서버 프로세스(`BUILDER=remote` 로 시작한 API) 위의 실제 배포 한 바퀴.
- 시험 인스턴스 요금은 확인하지 않았다 (t3.medium 약 6분 × 4 + t3.nano 1분 미만, 센트 단위 추정).

## 비용

### 가격 출처와 기준 (2026-11-16)

코드는 실행할 때 AWS **공개 가격 파일**(인증 없음)을 읽는다: `https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{AmazonECS|AWSELB}/current/{region}/index.json` (`features/pricing/services.py`, 서버 파일 캐시 24시간 `PRICING_CACHE_HOURS`). Fargate x86 vCPU·GB, ALB 시간당(`LoadBalancerUsage`)·LCU 행을 고른다. 아래 값은 **2026-11-16에 서울 리전(ap-northeast-2)에서 본 값**일 뿐 코드에 박혀 있지 않다 (바뀔 수 있음):

| 항목 | 단가 (USD) |
|------|-----------|
| Fargate x86 vCPU | 0.04656 / 시간 |
| Fargate x86 메모리 | 0.00511 / GB·시간 |
| ALB 고정 | 0.0225 / 시간 |
| ALB LCU | 0.008 / LCU·시간 (추정에는 넣지 않는다) |

RDS(2026-12-07, 서울 `ap-northeast-2` 실제 가격 파일로 확인): `database=true` 일 때만 `.../AmazonRDS/current/{region}/index.json` 을 읽는다 (`features/pricing/services.py` 의 `services_pricing_rds_*`, 캐시 `pricing-rds-<리전>.json`). 파일은 약 21MB 라 내려받기 상한을 256MB 로 따로 두었다. 확인한 행: 인스턴스 = 상품군 `Database Instance` + `databaseEngine=PostgreSQL` + `deploymentOption=Single-AZ` + `instanceType` (`*InstanceUsage:db.t4g.micro`), $0.025 / Hrs. 저장소 = 상품군 `Database Storage` + usagetype `*RDS:GP3-Storage` + PostgreSQL + Single-AZ, $0.131 / GB-Mo (코드가 `create_db_instance` 에 `StorageType` 을 주지 않고 서비스 모델의 기본값이 `gp3` 라서 gp3). 스냅샷 = 상품군 `Storage Snapshot` (`Database Storage` 가 아니다) + usagetype `*RDS:ChargedBackupUsage` (`RDSCustom:` 접두사 행은 제외) + 엔진 `Any`, $0.095 / GB-Mo. 못 찾으면 해당 줄은 `가격 미확인` 이 된다 (0 으로 두지 않는다). Secrets Manager 비밀 월 $0.40 은 AWS 공개 요금표의 값을 상수로 넣은 것이며 이 저장소에서 확인한 근거는 없다 (미확인).

기본 사양(0.25 vCPU / 0.5 GB) 시간당 약 $0.0367 (Fargate 0.0142 + ALB 0.0225), 한 달(730시간) 약 $26.79. 계산식과 빠지는 요금은 [`architecture.md`](./architecture.md) "비용 확인". 이 값들은 추정치이고 실제 청구서와 대조한 적 없다.

### 실제로 본 것 (2026-11-15, 실제 AWS)

- 서비스를 멈춘(삭제한) 직후 같은 이름으로 다시 만들면 `Unable to Start a service that is still Draining`으로 실패한다. 다시 켜기까지 약 10분 걸렸다 (코드가 이 메시지면 `deploy_timeout` 안에서 다시 시도한다).
- 서비스를 지우면 ALB(`ecs-express-gateway-alb-*`, `managed-by` 태그 있음)는 약 8분 뒤 저절로 사라진다.
- 서비스를 다시 만들면 주소(`endpoint`)가 새로 바뀐다.

### 일반

ALB는 떠 있는 동안 계속 과금된다 (같은 VPC에서 25개 서비스까지 1개를 공유). 작업을 끝낼 때 "오늘 만든 리소스 다 지웠나"를 확인한다. AWS Budgets 예산 알림을 가장 먼저 걸어 둔다.

### 실제로 본 것 - 퀵 생성 (2026-11-29, 서버 계정 014936669480 서울)
- `publish_template.py --yes` 로 버킷 `deploy-wizard-templates-<계정>`·`templates/deploy_wizard_role-v2.yaml` 을 실제로 만들었다. 익명 GET: 템플릿 200, 버킷 목록 403, 다른 키 403.
- 퀵 생성 링크(`#/stacks/create/review?templateURL=…&param_…`)가 실제로 열리고 스택이 만들어졌다. 이어서 계정 번호만으로 `POST /aws/{a_id}/connect` 자동 확인이 `verified` 가 됐다 (7번 폴링 뒤).
- **한글이 ? 로 깨진다**: CloudFormation 이 템플릿 `Description`·파라미터 `Description` 의 한글을 `?` 로 읽는다. `cloudformation.get_template_summary(TemplateURL=…)` 로 재현했고, S3 `ContentType` 에 `charset=utf-8` 을 줘도 같았다. 그래서 **콘솔에 보이는 설명(Description, 파라미터, 출력)은 ASCII 영어로** 두고(`tests/test_aws_quickcreate.py::test_template_user_visible_text_is_ascii`), 한글은 `#` 주석에만 쓴다. 이미 만든 스택의 설명은 다음 업데이트 때 바뀐다.
- 미확인: 같은 이름의 스택이 이미 있을 때 퀵 생성 링크가 정확히 어떤 영어 문구를 내는지(시험 B), 다른 AWS 계정에서의 흐름(시험 C).

- **ECR 이미지 확인 (2026-12-06 O4)**: 멈춘 배포를 다시 켜거나 배포 단계부터 이어갈 때, 올려 둔 이미지가 ECR 에서 사라졌으면(수명 주기 규칙·손으로 삭제) 서비스만 만들면 작업이 이미지를 못 받아 `SCALE_UP` 에서 시간 초과(1200초)까지 멈춘다. 그래서 먼저 `ecr.batch_get_image(repositoryName=str, imageIds=[{"imageTag": str}])` 로 확인한다(위임 역할에 `ecr:BatchGetImage` 가 이미 있어 템플릿 변경 없음): `images` 가 있으면 있음, `failures[].failureCode == "ImageNotFound"` 또는 `RepositoryNotFoundException` 이면 없음 → 레포부터 다시 만든다. 권한·네트워크 오류는 "알 수 없음"으로 보고 예전처럼 진행한다. `Build_Service.services_build_registry_has_image`.

## M7 RDS SSL 접속 (2026-12-08)

- RDS for PostgreSQL 15 이상은 `rds.force_ssl` 기본값이 1 이다 - SSL 없는 접속을 거부한다 ([AWS 문서](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/PostgreSQL.Concepts.General.SSL.html)). 우리는 `EngineVersion`·파라미터 그룹을 지정하지 않으므로 해당된다.
- 인증서 묶음: `https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem` (2026-12-08 빌드에서 받음, 인증서 114개).
- Docker 주의: `ADD --chmod=644 <url>` 은 새로 만드는 상위 폴더에도 644 를 적용해 root 아닌 사용자가 읽지 못한다 - 최상위 폴더에 둔다.
- 로컬(SSL 전용 `postgres:17`)로 확인: 설정 없이 node-pg·postgres.js 는 `no pg_hba.conf entry` 로 실패, 설정을 넣으면 다섯 클라이언트 모두 SSL 성공, 다른 CA 를 주면 모두 거부. **실제 RDS 로는 아직 확인 전.**

## M7 합격 시험에서 확인한 것 (2026-12-08~09, 개발 계정·위임 역할 템플릿 v6)

- `primaryContainer.secrets[].valueFrom` 의 `<secret_arn>:url::` 형식은 작업 시작에서 읽힌다.
- 위임 역할로 `CreateDBSnapshot`·`DeleteDBInstance`(태그 조건)·복원·`DeleteDBSnapshot` 이 된다.
- `create_express_gateway_service` 는 `healthCheckPath=""` 를 받아 주지만 뒤에서 `CreateTargetGroup` 이 계속 `ValidationException` 이라 작업이 하나도 안 뜬다(서비스 이벤트도 없음). 이렇게 깨진 서비스는 지운 뒤에도 `DRAINING` 에 몇 시간 머물렀다(빈 리스너 ARN 으로 `DescribeListeners` 반복) - 원인 연결은 추정.
- 다른 보안그룹 규칙이 Express 작업 보안그룹을 참조하면 서비스 삭제가 `DependencyViolation` 으로 끝나지 않는다. 참조를 없애면 몇 분 안에 `INACTIVE`.
- 정상 서비스는 삭제 뒤 약 4~8분에 `INACTIVE`.
- 위임 인프라 역할에서 `ecs:UpdateService`·`DescribeServices`, `cloudwatch:DescribeAlarms`, `ec2:GetSecurityGroupsForVpc` 등의 AccessDenied 가 보이지만 배포는 된다 (영향 미조사).


## 스택 콜백 - 커스텀 리소스 (2026-12-20 문서 확인, 2026-12-21 실제 AWS 확인: 조직 멤버 계정, 템플릿 v9)
- 응답 규칙(출처: CloudFormation "Custom resource request and response reference"): 모든 요청 종류(Create·Update·Delete)에 대해 `ResponseURL`(미리 서명된 S3 주소)로 JSON `Status`(`SUCCESS`|`FAILED`)·`RequestId`·`StackId`·`LogicalResourceId`·`PhysicalResourceId` 를 보내야 하고, 안 보내면 제한 시간까지 기다린다. 그래서 알림이 실패해도 항상 `SUCCESS` 를 보낸다.
- `cfn-response` 모듈(`cfnresponse.send(event, context, cfnresponse.SUCCESS, {})`)은 함수 코드를 **`Code.ZipFile` 로 인라인**으로 쓸 때만 쓸 수 있다 (S3 에 둔 코드에는 없다). 템플릿은 `Runtime: python3.12` + `ZipFile` 이다.
- Lambda 가 자기 계정 번호를 아는 방법: `context.invoked_function_arn.split(':')[4]`. 실행 역할은 `AWSLambdaBasicExecutionRole`(관리형)만 붙인다.
- 아직 확인 안 된 것: 실제 스택에서 알림 → 번호 보관 → 번호 없는 연결 확인까지의 한 바퀴, 서버가 닿지 않을 때 스택이 정상 완료되는지, 스택 삭제가 걸리지 않는지.

### 실제 확인 결과 (2026-12-21)
- 스택 `CREATE_COMPLETE` 뒤 인라인 Lambda 가 `CallbackUrl` 로 POST -> 서버 204 -> 번호 없이 블록 `verified`. 콜백 리소스·함수·역할 모두 `CREATE_COMPLETE`.
- 스택 삭제 `DELETE_COMPLETE` 35~46 초 (삭제 때는 함수가 호출하지 않고 SUCCESS 만 보낸다), 남은 역할·함수 없음.
- 서버와 터널이 꺼진 채로 만든 스택도 60 초에 `CREATE_COMPLETE` (콜백 실패가 스택을 막지 않는다).
- 시험 환경: 서버는 로컬, 외부 주소는 ssh 터널(localhost.run) 앞 중계기가 `POST /api/accounts/aws/callback` 한 경로만 통과. 공개 서버 도메인에서의 확인은 아님.
