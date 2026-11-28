import MeGuard, { MeBackLink } from './MeGuard.jsx'
import TokensCard from './TokensCard.jsx'

// 내 정보 > 개인 토큰 (MCP) (/me/tokens) - 카드는 그대로, 위에 되돌아가기 링크
export default function MeTokensPage() {
  return (
    <MeGuard path="/me/tokens">
      <MeBackLink />
      <TokensCard />
    </MeGuard>
  )
}
