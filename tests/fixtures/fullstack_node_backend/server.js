const express = require('express')

// 함께 배포(M8) 시험용 Node 백엔드 - 화면은 fullstack_app/frontend 를 같이 쓴다. 항목은 메모리에만 둔다
const app = express()
const items = []
app.use(express.json())

// 상태 확인
app.get('/', (req, res) => res.json({ service: 'fullstack-test-node', status: 'ok' }))

// 항목 목록
app.get('/items', (req, res) => res.json(items))

// 항목 추가
app.post('/items', (req, res) => {
  const item = { id: items.length + 1, name: String(req.body?.name ?? '') }
  items.push(item)
  res.status(201).json(item)
})

// 서버가 갑자기 죽는 상황 - 자동 재시작을 확인할 때 쓴다
app.get('/crash', () => process.exit(1))

const server = app.listen(Number(process.env.PORT) || 3000, '0.0.0.0')

// 컨테이너를 멈출 때는 받던 요청을 마저 처리하고 끝낸다
process.on('SIGTERM', () => {
  console.log('종료 신호를 받았어요')
  server.close(() => process.exit(0))
})
