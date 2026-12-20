from pydantic_settings import BaseSettings
from pydantic import Field
from pathlib import Path

# 제공자별 기본 모델 - gemini 는 공식 문서(aistudio.google.com/docs/models·pricing, 2026-11-29)에서 Stable 이고 무료 등급이 있는 가장 싼 flash-lite. 바뀌면 docs/llm-notes.md 와 함께 고친다
LLM_DEFAULT_MODELS={"anthropic": "claude-opus-5", "gemini": "gemini-3.5-flash-lite"}


# LLM_MODEL 이 다른 제공자의 모델 이름이면 (예: gemini 가 주인데 LLM_MODEL=claude-…) 쓰지 않는다
def _llm_model_of_other_provider(model:str, provider:str) -> bool:
    lowered=model.lower()
    if provider == "gemini":
        return lowered.startswith("claude")

    return lowered.startswith("gemini")


#BaseSettings 환경변수 기반 설정 관리 클래스(DB, AWS, LLM 관련설정)
#alias로 환경변수값이 있는지 확인->해당 값으로 필드 채움
class Settings(BaseSettings):
    db_url:str=Field("sqlite+aiosqlite:///./data/wizard.db", alias="DB_URL")

    # AWS - 키는 받지 않는다. 프로파일 또는 기본 자격증명 체인만 사용
    aws_profile:str|None=Field(None, alias="AWS_PROFILE")
    aws_region:str=Field("ap-northeast-2", alias="AWS_REGION")
    ecs_execution_role_arn:str|None=Field(None, alias="ECS_EXECUTION_ROLE_ARN")
    ecs_infrastructure_role_arn:str|None=Field(None, alias="ECS_INFRASTRUCTURE_ROLE_ARN")
    ecs_cpu:str|None=Field(None, alias="ECS_CPU")
    ecs_memory:str|None=Field(None, alias="ECS_MEMORY")
    # 퀵 생성 링크가 가리킬 CloudFormation 템플릿의 S3 주소 (scripts/publish_template.py 가 출력). 비면 퀵 생성 링크를 만들지 않는다
    aws_template_url:str|None=Field(None, alias="AWS_TEMPLATE_URL")

    # 우리가 만든 리소스 표시용 태그 (수정·삭제는 이 태그가 붙은 것만)
    managed_tag_key:str=Field("managed-by", alias="MANAGED_TAG_KEY")
    managed_tag_value:str=Field("deploy-wizard", alias="MANAGED_TAG_VALUE")

    # LLM
    llm_enabled:bool=Field(True, alias="LLM_ENABLED")
    # 쉼표로 이은 순서 목록 - 앞이 주(primary), 뒤는 자동 대체(fallback). 키가 없는 제공자는 건너뛴다. 값: anthropic | gemini
    llm_provider:str=Field("anthropic,gemini", alias="LLM_PROVIDER")
    # 주 제공자가 쓸 모델 (옛 설정 호환). 비우면 제공자별 기본값
    llm_model:str|None=Field(None, alias="LLM_MODEL")
    llm_model_anthropic:str|None=Field(None, alias="LLM_MODEL_ANTHROPIC")
    llm_model_gemini:str|None=Field(None, alias="LLM_MODEL_GEMINI")
    # API 키 - .env 에 둬도 되고 환경변수에 둬도 된다 (같은 이름이 둘 다 있으면 pydantic-settings 규칙대로 환경변수가 먼저).
    # 값이 있으면 SDK 에 직접 넘기고, 없으면 SDK 가 자기 환경 탐색(ANTHROPIC_API_KEY·프로파일 / GOOGLE_API_KEY·GEMINI_API_KEY)을 한다. 로그·응답에 내보내지 않는다
    anthropic_api_key:str|None=Field(None, alias="ANTHROPIC_API_KEY")
    gemini_api_key:str|None=Field(None, alias="GEMINI_API_KEY")

    # 빌드
    # 이미지를 만드는 곳 - local 은 이 서버의 Docker (features/builds/builder.py)
    builder:str=Field("local", alias="BUILDER")
    # 원격 빌더 (BUILDER=remote 일 때만) - 작업 파일을 주고받는 S3 버킷, 빌더 인스턴스 시작 템플릿 id, 서명 주소를 만드는 역할 ARN. 스택 출력값으로 채운다
    builder_bucket:str=Field("", alias="BUILDER_BUCKET")
    builder_launch_template_id:str=Field("", alias="BUILDER_LAUNCH_TEMPLATE_ID")
    builder_job_role_arn:str=Field("", alias="BUILDER_JOB_ROLE_ARN")
    # 원격 빌더 - 동시에 켜 둘 빌더 수, 작업 전체 상한(분), 결과를 기다리며 확인하는 간격(초), 올릴 빌드 폴더 상한(MB)
    builder_max_running:int=Field(2, alias="BUILDER_MAX_RUNNING")
    builder_max_minutes:int=Field(90, alias="BUILDER_MAX_MINUTES")
    builder_poll_seconds:float=Field(3.0, alias="BUILDER_POLL_SECONDS")
    builder_context_max_mb:int=Field(300, alias="BUILDER_CONTEXT_MAX_MB")
    work_dir:str=Field("./data/work", alias="WORK_DIR")
    cache_dir:str=Field("./data/cache", alias="CACHE_DIR")
    docker_auth_dir:str=Field("./data/docker-auth", alias="DOCKER_AUTH_DIR")
    # 갤러리 화면(스크린샷) 저장 폴더, 자동 캡처 켜기(기본 꺼짐 - 서버에 이미지를 받은 뒤 켠다), 캡처 컨테이너 이미지
    gallery_dir:str=Field("./data/gallery", alias="GALLERY_DIR")
    screenshot_enabled:bool=Field(False, alias="SCREENSHOT_ENABLED")
    screenshot_image:str=Field("dw-screenshot:1", alias="SCREENSHOT_IMAGE")
    build_timeout_official:int=Field(900, alias="BUILD_TIMEOUT_OFFICIAL")
    build_timeout_experimental:int=Field(1800, alias="BUILD_TIMEOUT_EXPERIMENTAL")
    fix_limit_official:int=Field(2, alias="FIX_LIMIT_OFFICIAL")
    fix_limit_experimental:int=Field(1, alias="FIX_LIMIT_EXPERIMENTAL")

    # 배포 대기
    deploy_timeout:int=Field(1200, alias="DEPLOY_TIMEOUT")
    deploy_poll_seconds:int=Field(10, alias="DEPLOY_POLL_SECONDS")

    cors_origins:str=Field("http://localhost:5173,http://127.0.0.1:5173", alias="CORS_ORIGINS")

    # M6 - shared/secrets.py 암호화 키 (Fernet)
    secret_key:str|None=Field(None, alias="SECRET_KEY")
    # 로그인 - 키 회전용 옛 SECRET_KEY 목록(쉼표). 새 키는 SECRET_KEY, 옛 키는 여기에 둔다
    secret_keys_old:str|None=Field(None, alias="SECRET_KEYS_OLD")
    # 로그인 - 블라인드 인덱스(HMAC) 키. SECRET_KEY 와 따로 둔다
    blind_index_key:str|None=Field(None, alias="BLIND_INDEX_KEY")

    # 로그인 - AUTH_ENABLED=false(기본)이면 지금처럼 인증 없이 동작한다
    auth_enabled:bool=Field(False, alias="AUTH_ENABLED")
    # 로그인 - 액세스 토큰(JWT HS256) 서명 키. SECRET_KEY 와 따로 둔다
    auth_jwt_key:str|None=Field(None, alias="AUTH_JWT_KEY")
    auth_access_seconds:int=Field(900, alias="AUTH_ACCESS_SECONDS")
    auth_refresh_days:int=Field(30, alias="AUTH_REFRESH_DAYS")
    auth_pat_default_days:int=Field(30, alias="AUTH_PAT_DEFAULT_DAYS")
    auth_pat_max_days:int=Field(90, alias="AUTH_PAT_MAX_DAYS")
    # 로그인 - 로그인을 허용할 이메일 목록(쉼표)
    auth_allowed_emails:str=Field("", alias="AUTH_ALLOWED_EMAILS")
    # 로그인 - 리프레시 쿠키에 Secure 속성을 붙일지 (HTTPS 에서 true)
    auth_cookie_secure:bool=Field(False, alias="AUTH_COOKIE_SECURE")
    # 로그인 - Google 클라이언트 ID (웹·안드로이드)
    google_client_id_web:str|None=Field(None, alias="GOOGLE_CLIENT_ID_WEB")
    google_client_id_android:str|None=Field(None, alias="GOOGLE_CLIENT_ID_ANDROID")
    google_jwks_cache_seconds:int=Field(3600, alias="GOOGLE_JWKS_CACHE_SECONDS")
    # 로그인 - 모르는 kid 때문에 JWKS 를 다시 받는 최소 간격 (초)
    google_jwks_refetch_cooldown_seconds:int=Field(60, alias="GOOGLE_JWKS_REFETCH_COOLDOWN_SECONDS")

    # M6 - GitHub App (github.com/settings/apps/new 에서 한 번 수동 등록)
    github_app_id:str|None=Field(None, alias="GITHUB_APP_ID")
    github_app_slug:str|None=Field(None, alias="GITHUB_APP_SLUG")
    github_app_private_key_path:str|None=Field(None, alias="GITHUB_APP_PRIVATE_KEY_PATH")
    github_webhook_secret:str|None=Field(None, alias="GITHUB_WEBHOOK_SECRET")
    # 로그인 켬 모드의 GitHub 설치 접근 확인 - GitHub App 설정의 Client ID·Client secret (사용자 인증, docs/github-notes.md G9·G10)
    github_app_client_id:str|None=Field(None, alias="GITHUB_APP_CLIENT_ID")
    github_app_client_secret:str|None=Field(None, alias="GITHUB_APP_CLIENT_SECRET")
    # 선택 - Callback URL 전체 주소. 있으면 authorize·교환 모두 이 값을 보내고, 없으면 redirect_uri 를 빼서 첫 Callback URL 이 쓰인다 (G3b·G8)
    github_app_oauth_redirect_uri:str|None=Field(None, alias="GITHUB_APP_OAUTH_REDIRECT_URI")

    # M6 - watches 폴링 주기 (초). 웹훅을 놓쳤을 때의 백업
    watch_poll_seconds:int=Field(3600, alias="WATCH_POLL_SECONDS")
    # M6 - 짧은 시간에 연속 푸시되면 마지막 것만 배포 (기획서 03장)
    watch_debounce_seconds:int=Field(30, alias="WATCH_DEBOUNCE_SECONDS")

    # D1 - 헬스 모니터 (running 배포의 endpoint + health_check_path 만 부른다)
    health_monitor_enabled:bool=Field(True, alias="HEALTH_MONITOR_ENABLED")
    health_interval_seconds:int=Field(60, alias="HEALTH_INTERVAL_SECONDS")
    # 연속 실패가 이 횟수에 닿으면 인시던트를 연다
    health_failure_threshold:int=Field(3, alias="HEALTH_FAILURE_THRESHOLD")
    health_timeout_seconds:int=Field(10, alias="HEALTH_TIMEOUT_SECONDS")
    health_retention_days:int=Field(7, alias="HEALTH_RETENTION_DAYS")

    # 월 사용량 요약 - 매월 지난달 가동 시간과 추정 금액을 알림으로 보낸다 (알림 종류 usage_report 는 사용자가 켜야 간다). 이 주기마다 확인하고, 같은 달 요약은 한 번만 나간다
    usage_report_enabled:bool=Field(True, alias="USAGE_REPORT_ENABLED")
    usage_report_interval_seconds:int=Field(3600, alias="USAGE_REPORT_INTERVAL_SECONDS")

    # D1 - 자동 복구 한도 (Hard rule 3: 재시작·직전 정상 이미지로 되돌리기 둘뿐)
    recovery_max_attempts_per_incident:int=Field(2, alias="RECOVERY_MAX_ATTEMPTS_PER_INCIDENT")
    recovery_daily_limit:int=Field(6, alias="RECOVERY_DAILY_LIMIT")
    # 복구 동작 뒤 헬스를 다시 보기까지 기다리는 시간
    recovery_wait_seconds:int=Field(120, alias="RECOVERY_WAIT_SECONDS")
    # 이 시간 동안 정상이 이어지면 해결로 본다
    recovery_verify_seconds:int=Field(300, alias="RECOVERY_VERIFY_SECONDS")
    # 검증 창 안에서 이만큼 연속으로 정상이면 해결로 본다
    recovery_verify_ok_count:int=Field(3, alias="RECOVERY_VERIFY_OK_COUNT")
    # Express Mode 배포 경보가 켜져 있으면 꺼지길 이 시간까지 기다렸다 복구 배포를 보낸다 (켜진 채 보내면 AWS 가 취소한다)
    recovery_alarm_wait_seconds:int=Field(900, alias="RECOVERY_ALARM_WAIT_SECONDS")
    # 배포 경보 상태를 다시 읽는 간격
    recovery_alarm_poll_seconds:int=Field(30, alias="RECOVERY_ALARM_POLL_SECONDS")
    # 경보는 오류보다 몇 분 늦게 켜진다 - 복구 배포를 보낸 뒤 경보로 취소되면 꺼지길 기다렸다 다시 보내는 횟수
    recovery_alarm_retries:int=Field(1, alias="RECOVERY_ALARM_RETRIES")
    # 새 배포 직후 이 시간 안의 문제는 나쁜 릴리스를 의심한다
    new_release_window_seconds:int=Field(900, alias="NEW_RELEASE_WINDOW_SECONDS")

    # D1 - 알림 메일(SMTP). MAIL_HOST 또는 MAIL_TO 가 없으면 메일은 꺼진다
    mail_host:str|None=Field(None, alias="MAIL_HOST")
    mail_port:int=Field(587, alias="MAIL_PORT")
    mail_user:str|None=Field(None, alias="MAIL_USER")
    mail_password:str|None=Field(None, alias="MAIL_PASSWORD")
    mail_from:str|None=Field(None, alias="MAIL_FROM")
    mail_to:str|None=Field(None, alias="MAIL_TO")
    # 답장 주소 - 받은 사람이 [답장]을 눌러도 나한테 오지 않게 없는 주소를 둔다. 빈 값이면 답장 주소를 넣지 않는다
    mail_reply_to:str=Field("noreply@example.invalid", alias="MAIL_REPLY_TO")
    # SMTP 접속·전송 제한 시간(초) - 느린 메일 서버가 알림 흐름을 오래 붙잡지 않게
    mail_timeout_seconds:int=Field(10, alias="MAIL_TIMEOUT_SECONDS")

    # D1 - 앱 푸시(Expo)와 알림에 넣을 앱 링크
    expo_push_url:str=Field("https://exp.host/--/api/v2/push/send", alias="EXPO_PUSH_URL")
    expo_push_timeout_seconds:int=Field(10, alias="EXPO_PUSH_TIMEOUT_SECONDS")
    app_link_base:str=Field("deploywizard://", alias="APP_LINK_BASE")

    # M11 갤러리 - 서로 다른 신고자가 이 수가 되면 의견(또는 목록)이 임시로 숨겨진다
    gallery_auto_hide_reports:int=Field(3, alias="GALLERY_AUTO_HIDE_REPORTS")
    # M11 갤러리 - 사용자 한 명이 하루에 쓸 수 있는 의견 수
    gallery_feedback_daily_max:int=Field(20, alias="GALLERY_FEEDBACK_DAILY_MAX")
    # 공개 읽기의 IP 제한에서 클라이언트 주소를 읽을 요청 헤더 이름 (예: X-Forwarded-For). 비면 직접 연결 주소만 쓴다 - 서버를 공개할 때 켠다
    trusted_proxy_header:str=Field("", alias="TRUSTED_PROXY_HEADER")
    # 스택이 만들어질 때 사용자 계정의 함수가 계정 번호를 알려 줄 우리 서버 주소 (https, 예: https://<도메인>/api/accounts/aws/callback). 비면 기능 꺼짐 - 번호를 직접 넣는다
    aws_callback_url:str=Field("", alias="AWS_CALLBACK_URL")

    # MCP - 로컬 MCP 서버(features/mcp)가 부르는 REST 주소와 토큰. 토큰은 2단계(로그인)부터 쓴다
    wizard_api_url:str=Field("http://localhost:8081", alias="WIZARD_API_URL")
    wizard_api_token:str|None=Field(None, alias="WIZARD_API_TOKEN")
    # MCP - 살아 있는 배포가 이 수를 넘으면 deploy 미리보기에서 거절 (요금 폭주 방지)
    mcp_max_live_deploys:int=Field(3, alias="MCP_MAX_LIVE_DEPLOYS")
    # MCP - 행동 도구 확인 토큰 유효 시간(초)
    mcp_confirm_ttl_seconds:int=Field(300, alias="MCP_CONFIRM_TTL_SECONDS")

    # 가격 - AWS 공개 가격 파일 캐시 시간(시간)
    pricing_cache_hours:int=Field(24, alias="PRICING_CACHE_HOURS")
    # 가격 - 자동 증설 최대 작업 수 상한 (요금이 크게 늘지 않도록)
    max_tasks_cap:int=Field(4, alias="MAX_TASKS_CAP")

    class Config:
        env_file=".env"
        case_sensitive=True
        extra="allow"
        populate_by_name=True

    #동적 프로퍼티
    #@property -> 메소드를 속성으로 접근가능
    @property
    def managed_tags(self) -> list[dict]:
        return [{"key": self.managed_tag_key, "value": self.managed_tag_value}]

    # LLM 제공자 순서 목록 - 모르는 이름·중복은 버리고, 비면 anthropic 하나
    @property
    def llm_provider_list(self) -> list[str]:
        names=[]
        for raw in (self.llm_provider or "").split(","):
            name=raw.strip().lower()
            if name in LLM_DEFAULT_MODELS and name not in names:
                names.append(name)

        return names or ["anthropic"]

    # 제공자가 쓸 모델 - 제공자별 설정 > (주 제공자일 때만) LLM_MODEL > 기본값
    def llm_model_for(self, provider:str) -> str:
        specific=self.llm_model_anthropic if provider == "anthropic" else self.llm_model_gemini
        if specific and specific.strip():
            return specific.strip()

        legacy=(self.llm_model or "").strip()
        if legacy and self.llm_provider_list[0] == provider and not _llm_model_of_other_provider(legacy, provider):
            return legacy

        return LLM_DEFAULT_MODELS.get(provider, LLM_DEFAULT_MODELS["anthropic"])

    @property
    def work_path(self) -> Path:
        return Path(self.work_dir).resolve()

    @property
    def gallery_path(self) -> Path:
        return Path(self.gallery_dir).resolve()

    @property
    def cache_path(self) -> Path:
        return Path(self.cache_dir).resolve()

    @property
    def docker_auth_path(self) -> Path:
        return Path(self.docker_auth_dir).resolve()

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    # 로그인 허용 이메일 모음 (소문자)
    @property
    def auth_allowed_email_set(self) -> set[str]:
        return {email.strip().lower() for email in self.auth_allowed_emails.split(",") if email.strip()}

    # GitHub 사용자 인증(Client ID·secret)이 둘 다 설정됐는지
    @property
    def github_oauth_ready(self) -> bool:
        return bool(self.github_app_client_id and self.github_app_client_secret)

    # GitHub App 개인키 파일 내용 - JWT 서명에 쓴다
    @property
    def github_app_private_key(self) -> str:
        return Path(self.github_app_private_key_path).read_text(encoding="utf-8")


#전역 설정
settings=Settings()
