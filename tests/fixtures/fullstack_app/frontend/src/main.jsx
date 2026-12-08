import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { addItem, listItems } from './api.js'

function App() {
  const [items, setItems] = useState([])
  const [name, setName] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    listItems().then(setItems).catch((e) => setError(e.message))
  }, [])

  // 추가한 뒤 목록을 다시 읽는다
  async function submit(event) {
    event.preventDefault()
    if (!name.trim()) return
    try {
      await addItem(name.trim())
      setName('')
      setItems(await listItems())
      setError('')
    } catch (e) {
      setError(e.message)
    }
  }

  return (
    <main>
      <h1>함께 배포 시험 앱</h1>
      <form onSubmit={submit}>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="항목 이름" />
        <button type="submit">추가</button>
      </form>
      {error && <p>{error}</p>}
      <ul>
        {items.map((item) => <li key={item.id}>{item.name}</li>)}
      </ul>
    </main>
  )
}

createRoot(document.getElementById('root')).render(<App />)
