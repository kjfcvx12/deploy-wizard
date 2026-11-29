// GitHub 설치 콜백이 화면 주소에 붙여 돌려보내는 결과 (?connected=…) - 서버 features/accounts/services.py 의 GH_CALLBACK_* 와 맞춘다
export const GITHUB_CALLBACK_OK = 'github'
export const GITHUB_CALLBACK_ERROR = 'github_error'
export const GITHUB_CALLBACK_TAKEN = 'github_taken'
export const GITHUB_CALLBACK_UNVERIFIED = 'github_unverified'
export const GITHUB_CALLBACK_REQUESTED = 'github_requested'

// AWS 계정 상태 글 - 계정 화면의 배지와 번호 조회 안내가 같이 쓴다
export const AWS_STATUS_LABEL = { pending: '역할 등록 대기', verified: '연결됨', invalid: '확인 실패' }

// 연결이 안 됐을 때 보일 안내 (연결 성공은 서버에 다시 물어 확인한 결과를 보인다)
export const GITHUB_CALLBACK_ERROR_TEXT = {
  [GITHUB_CALLBACK_ERROR]: 'GitHub 연결에 실패했습니다. 다시 시도해 주세요',
  [GITHUB_CALLBACK_TAKEN]: '이 GitHub 설치는 이미 다른 사용자가 연결했습니다',
  [GITHUB_CALLBACK_UNVERIFIED]: 'GitHub 계정으로 이 설치에 접근할 수 있는지 확인하지 못했습니다. GitHub 연결을 다시 시작해 주세요',
  [GITHUB_CALLBACK_REQUESTED]: '조직 관리자의 승인을 기다리고 있습니다. 승인된 뒤 다시 연결해 주세요',
}
