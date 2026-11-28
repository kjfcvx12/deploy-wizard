import MeGuard from './MeGuard.jsx'
import TokensCard from './TokensCard.jsx'

// 내 정보 > 개인 토큰 (MCP) (/me/tokens) - 카드 그대로 (되돌아가기 버튼은 두지 않는다 - 상단 바 이름이나 브라우저 뒤로 가기로)
export default function MeTokensPage() {
  return (
    <MeGuard path="/me/tokens">
      <TokensCard />
    </MeGuard>
  )
}
