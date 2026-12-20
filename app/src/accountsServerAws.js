// 서버의 AWS 계정으로 연결 없이 배포해도 되는 사용자인지(GET /api/accounts/server-aws)에 따른 새 배포 화면의 선택지와 안내 - 웹(features/accounts/ui/serverAws.js)과 같은 규칙
// 허락이 없으면 "연결 안 함"과 AWS 가 없는 블록은 고를 수 없다 (골라도 서버가 거절한다)

export const NEED_AWS_TEXT = '이 서버에서는 내 AWS 계정을 연결해야 배포할 수 있습니다. 계정 화면에서 AWS 계정을 연결한 뒤 돌아오세요.'

export const NEED_AWS_LINK_TEXT = '계정 연결하러 가기'

// 응답에서 허락 여부를 읽는다 - 값이 이상하면 true (아는 것이 없을 때 선택지를 숨기지 않는다. 서버가 어차피 거절한다)
export const serverAwsAllowed = (response) => response?.allowed !== false

// 선택지에 올릴 블록 - 허락이 있으면 AWS 가 확인됐거나 GitHub 가 살아 있는 것, 없으면 AWS 가 확인된 것만
export const pickerBlocks = (blocks, allowed) => (blocks || []).filter((block) => (
  block.aws?.status === 'verified' || (allowed && block.github?.status === 'active')
))

// 블록 한 줄 이름 - 허락이 없으면 AWS 는 항상 확인된 계정이다
export const blockLabel = (block, allowed) => {
  const aws = block.aws?.status === 'verified' ? block.aws.aws_account_id : (allowed ? '개발 계정' : '연결 전')
  const github = block.github?.status === 'active' ? block.github.account_login : '없음 (public만)'
  return `${block.label} — AWS ${aws} · GitHub ${github}`
}

// 배포를 막는 이유 - 허락이 없는데 고른 AWS 계정도 없으면 그 문장, 아니면 빈 문자열
export const deployBlockedText = (allowed, awsAccountId) => (!allowed && !awsAccountId ? NEED_AWS_TEXT : '')
