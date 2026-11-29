// AWS 콘솔(CloudFormation)이 영어로 보여 주는 오류와 한국어 설명 - 안내 창의 "영어 오류가 나오면" 도움말에 쓴다
// 웹 features/accounts/ui/consoleErrors.js 와 목록이 똑같아야 한다 (tests/web/consoleErrors.test.js 가 두 파일을 비교한다)
export const CONSOLE_ERRORS_TITLE = 'AWS 콘솔에 영어 오류가 나오면'
export const CONSOLE_ERRORS_NOTE = '아래 영어는 예시입니다. AWS 콘솔 버전에 따라 문구가 조금 다를 수 있으니 비슷한 말이면 같은 경우로 보세요.'

// examples: 콘솔에 보이는 영어 문구 예시, meaning: 무슨 뜻인지, action: 해야 할 일
export const CONSOLE_ERRORS = [
  {
    id: 'stack-exists',
    examples: ['Stack [deploy-wizard] already exists', 'AlreadyExistsException'],
    meaning: '이 AWS 계정에 deploy-wizard 스택이 이미 있다는 뜻입니다. 만들다 실패해서 ROLLBACK_COMPLETE 로 남은 스택도 같은 오류가 납니다.',
    action: '새로 만들지 말고 기존 스택을 [업데이트]하고 ExternalId 를 지금 보이는 새 값으로 바꾸세요. 롤백된(ROLLBACK_COMPLETE) 스택은 삭제한 뒤 다시 만드세요.',
  },
  {
    id: 'role-exists',
    examples: ['DeployWizardCrossAccountRole already exists in stack ...', "Resource of type 'AWS::IAM::Role' ... already exists"],
    meaning: 'IAM 역할 이름은 계정 전체에서 하나뿐인데, 다른 스택(다른 리전 포함)에 같은 이름의 역할이 남아 있다는 뜻입니다.',
    action: '스택 목록에서 오른쪽 위 리전을 바꿔 가며 그 스택을 찾아 업데이트하거나 삭제하세요.',
  },
  {
    id: 'capabilities',
    examples: ['Requires capabilities : [CAPABILITY_NAMED_IAM]', 'InsufficientCapabilitiesException'],
    meaning: 'IAM 리소스 생성 승인 체크박스를 누르지 않았다는 뜻입니다.',
    action: '화면 맨 아래의 승인 체크박스를 누르고 다시 [전송]하세요.',
  },
  {
    id: 'not-authorized',
    examples: ['is not authorized to perform: iam:CreateRole', 'AccessDenied'],
    meaning: '지금 로그인한 AWS 사용자에게 IAM 역할을 만들 권한이 없다는 뜻입니다.',
    action: '관리자 권한이 있는 사용자(또는 루트)로 다시 로그인해서 처음부터 하세요.',
  },
  {
    id: 'template-fetch',
    examples: ['S3 error: Access Denied', 'TemplateURL must reference a valid S3 object', 'Unable to fetch template'],
    meaning: '콘솔이 템플릿 파일을 불러오지 못했다는 뜻입니다.',
    action: '"직접 하기"에서 템플릿 파일을 내려받아 "템플릿 파일 업로드"로 진행하세요.',
  },
  {
    id: 'stack-failed',
    examples: ['CREATE_FAILED', 'ROLLBACK_COMPLETE', 'ROLLBACK_IN_PROGRESS'],
    meaning: '스택을 만들다 실패해서 되돌려졌다는 뜻입니다.',
    action: '스택의 [이벤트] 탭에서 빨간 줄의 "상태 이유"를 확인하세요. ROLLBACK_COMPLETE 스택은 삭제한 뒤 다시 만드세요.',
  },
]
