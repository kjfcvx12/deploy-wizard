import { dbCostLines } from './databaseLogic.js'

// DB 비용 줄 - 가격을 모르는 줄은 "가격 미확인", 멈춰 있는 동안만 나가는 줄은 따로 표시한다. DB 줄이 없으면 그리지 않는다
export default function DbCostLines({ estimate }) {
  const lines = dbCostLines(estimate)
  if (lines.rows.length === 0) return null
  return (
    <div className="db-cost">
      <table className="cost-table" aria-label="데이터베이스 비용">
        <thead>
          <tr><th scope="col">DB 구성 요소</th><th scope="col" className="num">요금</th></tr>
        </thead>
        <tbody>
          {lines.rows.map((row, i) => (
            <tr key={`${row.name}-${i}`}>
              <td>{row.name}{row.note && <span className="muted small cost-note">{row.note}</span>}</td>
              <td className="num">{row.price}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {lines.partialText && <p className="notice warn">{lines.partialText}</p>}
      {lines.stoppedText && <p className="muted small cost-hint">{lines.stoppedText}</p>}
    </div>
  )
}
