import re
import hashlib

from shared.settings import settings
from shared.llm import LLM_Client, LLM_Unavailable
from shared.masking import mask_text

from features.explains.scheme import Explain_Result, Explain_Catalog_Item

# 에러 해설 - 규칙 필터 먼저, 모르는 것만 LLM에 묻는다 (기획서 07장 비용 구조)
# 같은 에러는 반드시 다시 만난다. 만날 때마다 아래 표에 추가한다 (기획서 06장 작업 규칙)
# 규칙에 없는 에러는 에러 시그니처로 캐시한다 - 같은 문구가 다시 나오면 LLM을 다시 부르지 않는다

SYSTEM_EXPLAIN="""너는 배포 도구의 에러 해설 담당이다. 배포가 실패한 단계와 로그를 보고 한국어로 설명한다.
- 독자는 배포를 처음 해 보는 개발자다. 용어는 풀어서 쓴다.
- 로그에 근거가 있는 원인만 말한다. 근거가 없으면 모른다고 쓴다.
- 조치는 사용자가 직접 할 수 있는 것만, 구체적인 순서로 쓴다.
- 비밀 값으로 보이는 문자열은 옮겨 적지 않는다."""

# (패턴, 요약, 원인, 조치)
EXPLAIN_RULES=[
    # 함께 배포의 화면 빌드 - 문구는 파이프라인이 만든다. npm 규칙보다 먼저 봐야 해서 맨 앞에 둔다 (M8)
    (re.compile(r"화면 빌드에 실패했어요"),
     "화면(프론트) 빌드가 실패했습니다.",
     "함께 배포는 화면을 먼저 빌드합니다. 화면 폴더의 의존성 설치나 build 스크립트가 실패했습니다. 화면 코드는 자동으로 고치지 않습니다.",
     ["배포 로그에서 첫 번째 오류 줄을 확인합니다.", "내 컴퓨터의 화면 폴더에서 npm install && npm run build 가 되는지 확인합니다.",
      "코드를 고쳐 올린 뒤 [다시 배포]를 누르면 새 커밋을 받아 다시 빌드합니다."]),

    (re.compile(r"exec format error", re.I),
     "이미지의 CPU 아키텍처가 맞지 않습니다.",
     "arm64(M1/M2 맥 등)에서 만든 이미지를 amd64 서버에서 실행하려 했습니다. 실행 파일 형식이 달라 컨테이너가 시작하자마자 죽습니다.",
     ["docker build 에 --platform linux/amd64 를 붙여 다시 빌드합니다.", "베이스 이미지가 amd64를 지원하는지 확인합니다."]),

    (re.compile(r"no basic auth credentials|authorization token has expired|denied: Your authorization token", re.I),
     "ECR 로그인이 만료되었거나 되어 있지 않습니다.",
     "ECR 로그인 토큰은 12시간이면 만료됩니다. 어제 되던 푸시가 오늘 안 되는 가장 흔한 이유입니다.",
     ["다시 배포하면 토큰을 새로 받습니다.", "계속 실패하면 AWS 자격증명(프로파일)이 유효한지 확인합니다."]),

    # 연결한 계정의 위임 역할로 전환이 거부됨 - 스택이 지워졌거나 신뢰 계정·ExternalId 가 달라진 경우. 일반 권한 부족 규칙보다 먼저 봐야 한다 (IAM 에 권한을 더하라는 엉뚱한 안내를 막는다. 연결 회수 시험, 2026-12-21)
    (re.compile(r"sts:AssumeRole on resource: arn:aws:iam::\d{12}:role/DeployWizard", re.I),
     "연결한 AWS 계정의 역할을 더 이상 쓸 수 없습니다.",
     "그 계정의 CloudFormation 스택(deploy-wizard)이 지워졌거나, 스택의 신뢰 계정(TrustedAwsAccountId)이나 ExternalId 가 바뀌어 마법사가 역할로 전환하지 못합니다. IAM 권한을 더해 주는 문제가 아닙니다.",
     ["AWS 계정 화면에서 그 블록의 [다시 확인]을 눌러 상태를 봅니다.", "연결한 계정의 CloudFormation 에서 deploy-wizard 스택이 있는지 확인합니다. 지워졌다면 [＋ 블록 추가]의 퀵 생성으로 다시 만들고 연결합니다.", "스택이 있다면 TrustedAwsAccountId 가 화면에 보인 서버 계정 번호와 같은지, ExternalId 가 그 블록 화면의 값과 같은지 확인합니다."]),

    (re.compile(r"AccessDenied|is not authorized to perform|UnauthorizedOperation", re.I),
     "AWS 권한이 부족합니다.",
     "지금 쓰는 자격증명에 이 작업을 할 권한이 없습니다. 에러 메시지의 'not authorized to perform' 뒤에 나오는 동작 이름이 빠진 권한입니다.",
     ["에러에 나온 동작(예: ecs:CreateExpressGatewayService)을 IAM 정책에 추가합니다.", "처음에는 넓게 열고, 배포가 된 뒤에 좁히는 편이 빠릅니다."]),

    # 새 AWS 계정은 ECS 서비스 연결 역할이 아직 없다 - 아래 일반 규칙(전파 지연·PassRole)보다 먼저 봐야 한다 (두 번째 계정 첫 배포, 2026-12-15)
    (re.compile(r"ECS service linked role exists", re.I),
     "이 AWS 계정에 ECS 서비스 연결 역할이 아직 없습니다.",
     "AWS 계정에서 ECS를 처음 쓰면 서비스 연결 역할(AWSServiceRoleForECS)이 먼저 있어야 합니다. 새로 만든 계정에는 아직 없을 수 있습니다. 마법사가 배포 직전에 만들어 주지만, 권한이 없는 옛 템플릿이면 만들지 못합니다. 방금 만든 직후라면 반영에 1분쯤 걸리니 한 번 더 배포해 보세요.",
     ["연결한 AWS 계정에서 관리자 권한으로 한 번만 실행합니다: aws iam create-service-linked-role --aws-service-name ecs.amazonaws.com",
      "같은 방식으로 elasticloadbalancing.amazonaws.com 과 ecs.application-autoscaling.amazonaws.com 도 만들어 둡니다 (이미 있으면 '이미 있음' 오류가 나며 그대로 두면 됩니다).",
      "콘솔에서 만들려면 IAM → 역할 → 역할 생성 → AWS 서비스 → Elastic Container Service 를 고릅니다. 끝나면 다시 배포합니다."]),

    (re.compile(r"Unable to assume the service linked role|cannot be assumed|iam:PassRole", re.I),
     "ECS가 역할을 넘겨받지 못했습니다.",
     "방금 만든 IAM 역할은 전파되는 데 1분쯤 걸립니다. 또는 내 자격증명에 iam:PassRole 권한이 없습니다.",
     ["1분 뒤에 다시 배포합니다.", "계속 실패하면 iam:PassRole 권한과 역할의 신뢰 정책(ecs.amazonaws.com, ecs-tasks.amazonaws.com)을 확인합니다."]),

    (re.compile(r"reauthenticate (?:using|with) 'aws login'|running 'aws login' again|signin:CreateOAuth2Token|refreshing a login session profile", re.I),
     "aws login 세션이 만료되었거나 없습니다.",
     "aws login 으로 받은 임시 자격증명은 최대 12시간까지만 자동으로 갱신됩니다. 그 시간이 지났거나, 이 프로파일로 아직 로그인한 적이 없거나, 콘솔 비밀번호가 바뀌었습니다.",
     ["서버를 직접 운영한다면 서버 터미널에서 aws login 을 다시 실행합니다 (.env에 AWS_PROFILE 이 있으면 aws login --profile <이름>).", "내 AWS 계정을 연결해 배포하는 중이라면 /accounts 화면에서 연결 상태를 확인합니다.", "서버 운영자가 아니라면 잠시 뒤 다시 배포하고, 계속 같으면 운영자에게 알립니다."]),

    (re.compile(r"pip install \"?botocore\[crt\]", re.I),
     "aws login 프로파일을 읽는 데 필요한 패키지가 없습니다.",
     "aws login 자격증명은 서명에 awscrt 패키지를 씁니다. 가상환경에 이 패키지가 설치되어 있지 않습니다.",
     ["서버를 직접 운영한다면 서버에서 pip install -r requirements.txt 를 다시 실행합니다.", "서버 운영자가 아니라면 운영자에게 이 문구를 알립니다."]),

    (re.compile(r"Unable to locate credentials|NoCredentialsError|ExpiredToken|InvalidClientTokenId|The config profile \(.*?\) could not be found", re.I),
     "AWS 자격증명을 찾지 못했거나 만료되었습니다.",
     "서버에 AWS 자격증명이 설정되어 있지 않거나, 임시 자격증명의 수명이 끝났습니다.",
     ["내 AWS 계정을 연결해 배포하는 중이라면 /accounts 화면에서 연결 상태를 확인하고 다시 배포합니다.", "서버를 직접 운영한다면 aws login 으로 로그인하고 .env의 AWS_PROFILE 이름이 맞는지 확인합니다."]),

    (re.compile(r"AWS 계정 연결이 완료되지 않았습니다|is not authorized to assume role|AccessDenied.*AssumeRole", re.I),
     "연결된 AWS 계정에 배포할 수 없습니다.",
     "역할 ARN이 아직 등록되지 않았거나, 사용자가 CloudFormation 스택을 지워 연결이 끊어졌습니다 (기획서 03장 - 언제든 회수 가능).",
     ["/accounts 화면에서 연결 상태를 확인합니다.", "스택을 다시 만들고 역할 ARN을 다시 붙여넣습니다."]),

    (re.compile(r"GitHub 연결이 끊어졌습니다|Bad credentials|GitHub App.*suspended", re.I),
     "연결된 GitHub 설치에 접근할 수 없습니다.",
     "사용자가 GitHub App을 제거했거나 설치를 일시 중지했습니다 (기획서 03장 - 언제든 회수 가능). 또는 GitHub App 설정(개인키·App ID)이 서버에 잘못 등록돼 있습니다.",
     ["/accounts 화면에서 GitHub 연결 상태를 확인합니다.", "github.com/settings/installations 에서 앱이 설치돼 있는지 확인합니다.", "다시 연결이 필요하면 [GitHub 연결]로 재설치합니다."]),

    (re.compile(r"default VPC|no subnets? (?:found|available)", re.I),
     "기본 VPC 또는 서브넷을 찾지 못했습니다.",
     "Express Mode는 기본 VPC의 퍼블릭 서브넷에 로드밸런서를 만듭니다. 계정에 기본 VPC가 없으면 실패합니다.",
     ["VPC 콘솔에서 '기본 VPC 생성'을 실행합니다.", "다른 리전을 쓰고 있다면 .env의 AWS_REGION 을 확인합니다."]),

    (re.compile(r"Cannot connect to the Docker daemon|docker daemon is not running|error during connect"
                r"|failed to connect to the docker API|dockerDesktopLinuxEngine|//\./pipe/docker", re.I),
     "Docker가 실행 중이 아닙니다.",
     "이미지를 빌드하는 서버에서 Docker 엔진이 돌고 있어야 합니다. 지금은 꺼져 있거나 아직 켜지는 중입니다.",
     ["잠시 뒤 다시 배포합니다. 계속 같으면 서버 운영자에게 알립니다.",
      "서버를 직접 운영한다면 Docker 를 실행하고 완전히 켜질 때까지 기다립니다 (Docker Desktop 은 고래 아이콘이 멈춘 뒤, 리눅스 서버는 systemctl status docker)."]),

    (re.compile(r"Repository not found|Authentication failed|could not read Username", re.I),
     "레포를 가져오지 못했습니다.",
     "주소가 틀렸거나, private 레포인데 GitHub 연결이 없거나, 연결한 GitHub 앱에 이 레포가 허용되어 있지 않습니다.",
     ["주소를 브라우저에 붙여 넣어 열리는지 확인합니다.",
      "private 레포면 계정 연결에서 GitHub를 연결하고, 배포할 때 그 연결 블록을 고릅니다.",
      "GitHub 앱을 '선택한 레포만'으로 설치했다면 github.com/settings/installations 에서 이 레포를 추가하거나 All repositories 로 바꿉니다."]),

    (re.compile(r"Remote branch .* not found", re.I),
     "브랜치를 찾지 못했습니다.",
     "입력한 브랜치가 레포에 없습니다.",
     ["브랜치 이름의 철자와 대소문자를 확인합니다."]),

    (re.compile(r"ERROR: (?:Could not find a version|No matching distribution)", re.I),
     "파이썬 패키지 설치에 실패했습니다.",
     "requirements.txt에 적힌 버전이 이 파이썬 버전용으로 배포되지 않았습니다. 주로 파이썬 버전과 패키지 버전이 안 맞을 때 납니다.",
     ["로그에서 실패한 패키지 이름을 확인합니다.", "로컬에서 쓰는 파이썬 버전을 .python-version 파일에 적어 둡니다."]),

    (re.compile(r"npm ERR!|npm error", re.I),
     "npm 설치 또는 빌드에 실패했습니다.",
     "의존성 설치나 build 스크립트가 0이 아닌 코드로 끝났습니다. 로그의 첫 번째 npm error 줄이 실제 원인입니다.",
     ["로컬에서 npm ci && npm run build 가 되는지 확인합니다.", "package-lock.json이 package.json과 맞는지 확인합니다."]),

    # 헬스체크 규칙보다 앞에 둔다 - 변수 때문에 앱이 죽으면 헬스체크도 같이 실패하는데, 원인이 더 구체적인 쪽을 보여 준다
    (re.compile(r"KeyError: ['\"][A-Z][A-Z0-9_]{2,}['\"]|(?i:Missing required environment variable)|\b[A-Z][A-Z0-9_]{2,}\s+is not defined"),
     "필요한 환경변수가 설정되지 않았습니다.",
     "앱이 시작하면서 값이 있어야 하는 환경변수를 읽으려 했는데 비어 있어서 시작하자마자 죽었습니다. 그래서 헬스체크도 함께 실패할 수 있습니다.",
     ["환경변수 화면에서 에러에 나온 변수의 값을 입력합니다.", "값을 입력한 뒤 이어서 배포하거나 다시 배포합니다."]),

    (re.compile(r"health ?check|unhealthy|Target\.FailedHealthChecks", re.I),
     "헬스체크에 실패했습니다.",
     "컨테이너는 떴지만 로드밸런서가 보낸 확인 요청에 200으로 답하지 못했습니다. 포트가 다르거나, 127.0.0.1에만 바인딩했거나, 시작할 때 DB 연결에 실패해 앱이 죽었을 수 있습니다.",
     ["서버가 0.0.0.0 에 바인딩하는지 확인합니다.", "앱이 듣는 포트와 배포에 쓴 포트가 같은지 확인합니다.", "시작할 때 필요한 환경변수·DB가 있는지 CloudWatch 로그에서 확인합니다."]),

    # 앱이 켜지자마자 죽어 되돌릴 버전도 없이 실패 (2026-12-06 장애 시험 D2·D4) - 환경변수·헬스체크 규칙 뒤, 시간 초과 규칙 앞
    # 헬스체크 실패도 circuit breaker 로 끝날 수 있어 헬스체크 규칙이 먼저 본다
    (re.compile(r"No rollback candidate|Essential container in task exited|circuit breaker", re.I),
     "앱이 켜지자마자 종료되어 배포하지 못했습니다.",
     "컨테이너가 시작한 직후 오류로 끝났습니다. 배포 로그의 '앱 로그' 마지막 오류 줄이 실제 원인입니다 (예외, 모듈·파일 없음, 필수 환경변수 없음 등).",
     ["배포 로그에서 '앱 로그'의 마지막 오류 줄을 확인합니다.", "내 컴퓨터에서 같은 시작 명령으로 실행해 같은 오류가 나는지 확인합니다.", "고친 뒤 [다시 배포]를 누릅니다."]),

    (re.compile(r"시간 초과|timed? ?out", re.I),
     "시간 안에 끝나지 않았습니다.",
     "정해 둔 대기 시간을 넘겼습니다. 빌드가 원래 오래 걸리는 언어이거나, 네트워크가 느리거나, 배포가 진행되지 못하고 멈춰 있습니다.",
     ["다시 배포해 봅니다.", "빌드가 원래 오래 걸린다면 .env의 BUILD_TIMEOUT 값을 늘립니다."]),
]


# DB 준비(provisioning_db) 단계 전용 규칙 - 이 단계의 오류 문구는 Database_Service 가 한국어로 만든다. 마지막 규칙은 어떤 문구든 받는다 (LLM 을 부르지 않는다)
EXPLAIN_RULES_DB=[
    (re.compile(r"DB를 만들 권한|옛 템플릿|AccessDenied|is not authorized to perform|UnauthorizedOperation", re.I),
     "DB를 만들 권한이 없습니다.",
     "연결된 AWS 계정에 마법사가 받은 권한에는 DB(RDS)·보안그룹·비밀(Secrets Manager)을 만드는 권한이 아직 없습니다. 마법사에 DB 기능이 생기기 전에 연결한 계정이면 권한이 예전 그대로입니다.",
     ["계정 화면에서 해당 계정의 [스택 업데이트]를 눌러 권한을 새로 받습니다.", "스택 업데이트가 끝나면 배포 화면에서 [다시 배포]를 누릅니다 (DB 준비 단계부터 이어서 합니다)."]),

    (re.compile(r"한도|QuotaExceeded|LimitExceeded", re.I),
     "AWS 계정의 한도에 걸렸습니다.",
     "이 계정에서 만들 수 있는 DB 개수·저장 공간·보안그룹 수가 가득 찼습니다.",
     ["RDS 콘솔에서 쓰지 않는 DB를 지우거나 EC2 콘솔에서 쓰지 않는 보안그룹을 정리합니다.", "그래도 모자라면 AWS 에 한도 상향(Service Quotas)을 요청합니다.", "정리한 뒤 [다시 배포]를 누릅니다."]),

    (re.compile(r"기본 VPC|서브넷|default VPC|no subnets?", re.I),
     "DB를 놓을 네트워크가 없습니다.",
     "DB는 기본 VPC 안에 서로 다른 가용 영역의 서브넷 2개 이상이 있어야 만들 수 있습니다. 이 계정·리전에는 기본 VPC가 없거나 서브넷이 모자랍니다.",
     ["VPC 콘솔에서 '기본 VPC 생성'을 실행합니다 (이미 있으면 서브넷이 두 가용 영역에 있는지 확인합니다).", "다른 리전을 쓰고 있다면 .env의 AWS_REGION 을 확인합니다.", "고친 뒤 [다시 배포]를 누릅니다."]),

    (re.compile(r"(?s).*"),
     "DB를 준비하지 못했습니다.",
     "DB를 만들거나 기다리는 중에 오류가 났습니다. 만든 자원은 지우지 않았습니다. 위 오류 문구에 AWS가 알려 준 내용이 있습니다.",
     ["오류 문구를 확인합니다.", "AWS 콘솔의 RDS 이벤트에서 DB 상태를 확인합니다.", "원인을 고친 뒤 [다시 배포]를 누르면 만들던 DB를 이어서 씁니다."]),
]


# 앱 자체의 원인을 가리키는 규칙이 시작하는 자리 - 필요한 환경변수 규칙부터 (그 앞은 AWS·Docker·Git·패키지 설치 오류)
APP_RULES_START=next(i for i, rule in enumerate(EXPLAIN_RULES) if rule[1] == "필요한 환경변수가 설정되지 않았습니다.")


class Explain_Service:

    # 규칙표를 목록으로 - 화면·문서가 같은 원본을 읽는다. 패턴은 내보내지 않고, id 는 요약의 해시라 규칙 순서가 바뀌어도 같다
    @staticmethod
    def services_explain_catalog() -> list[Explain_Catalog_Item]:
        items=[]

        for _pattern, summary, cause, actions in [*EXPLAIN_RULES, *EXPLAIN_RULES_DB]:
            item_id=hashlib.sha1(summary.encode("utf-8")).hexdigest()[:10]
            items.append(Explain_Catalog_Item(id=item_id, summary=summary, cause=cause, actions=list(actions)))

        return items

    # 에러 해설 - 규칙에 걸리면 LLM을 부르지 않는다. 규칙에도 없으면 시그니처 캐시를 본다
    @staticmethod
    async def services_explain_error(step:str, error_msg:str, log_tail:str="") -> Explain_Result:
        text=mask_text(f"{error_msg}\n{log_tail}")

        # DB 준비 단계는 전용 규칙 - 오류 문구는 우리가 만든 것이라 로그 꼬리 없이 문구만 본다
        if step == "provisioning_db":
            by_db_rule=Explain_Service.services_explain_by_rule(mask_text(error_msg), EXPLAIN_RULES_DB)
            if by_db_rule:
                return by_db_rule

        # 배포 단계의 로그 꼬리는 앱이 직접 쓴 글이다 - 앱이 낸 AccessDenied 등이 AWS 권한·자격 규칙에 걸리지 않게,
        # 앱 원인 규칙(환경변수부터)보다 앞선 규칙은 오류 문구만 보고 나머지는 로그 꼬리까지 본다
        if step == "deploying":
            by_rule=Explain_Service.services_explain_by_rule(mask_text(error_msg), EXPLAIN_RULES[:APP_RULES_START])
            by_rule=by_rule or Explain_Service.services_explain_by_rule(text, EXPLAIN_RULES[APP_RULES_START:])
        else:
            by_rule=Explain_Service.services_explain_by_rule(text)

        if by_rule:
            return by_rule

        signature=Explain_Service.services_explain_signature(step, error_msg)
        cached=Explain_Service.services_explain_cache_get(signature)
        if cached:
            return cached

        try:
            result=await LLM_Client.llm_parse(
                SYSTEM_EXPLAIN,
                f"실패한 단계: {step}\n\n## 에러\n{mask_text(error_msg)}\n\n## 로그 (마지막 부분)\n{text[-6000:]}",
                Explain_Result,
            )
            result.source="llm"
            Explain_Service.services_explain_cache_set(signature, result)
            return result

        except LLM_Unavailable:
            return Explain_Result(
                summary=f"{step} 단계에서 실패했습니다.",
                cause="알려진 에러 목록에 없는 실패입니다. 아래 로그의 마지막 부분에 원인이 있습니다.",
                actions=["로그의 마지막 에러 줄을 확인합니다.", "LLM을 켜면(LLM_ENABLED=true) 원인을 풀어서 설명해 줍니다."],
                source="none",
            )


    # 규칙 기반 해설
    @staticmethod
    def services_explain_by_rule(text:str, rules:list|None=None) -> Explain_Result|None:
        for pattern, summary, cause, actions in (EXPLAIN_RULES if rules is None else rules):
            if pattern.search(text):
                return Explain_Result(summary=summary, cause=cause, actions=actions, source="rule")
        return None


    # 에러 시그니처 - 같은 에러는 문구가 거의 그대로 반복된다. 로그 꼬리는 변하는 부분이라 뺀다
    @staticmethod
    def services_explain_signature(step:str, error_msg:str) -> str:
        normalized=" ".join(mask_text(error_msg).lower().split())[:500]
        return hashlib.sha256(f"{step}|{normalized}".encode("utf-8")).hexdigest()[:32]


    # 캐시 조회
    @staticmethod
    def services_explain_cache_get(signature:str) -> Explain_Result|None:
        path=settings.cache_path / f"explain_{signature}.json"

        if not path.is_file():
            return None

        try:
            result=Explain_Result.model_validate_json(path.read_text(encoding="utf-8"))
            result.cached=True
            return result
        except Exception:
            return None


    # 캐시 저장 - LLM이 만든 해설만 저장한다 (규칙은 이미 공짜, LLM 없을 때의 기본 안내는 다시 물어야 한다)
    @staticmethod
    def services_explain_cache_set(signature:str, result:Explain_Result) -> None:
        settings.cache_path.mkdir(parents=True, exist_ok=True)
        path=settings.cache_path / f"explain_{signature}.json"
        path.write_text(result.model_dump_json(), encoding="utf-8")
