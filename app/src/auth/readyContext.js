import { createContext, useContext } from 'react'

// 화면이 데이터를 불러와도 되는지 - AuthProvider 가 채운다 (요청 모듈을 가져오지 않는 작은 모듈이라 훅이 써도 순환이 없다)
export const AuthReadyContext = createContext(null)

// 지금 데이터를 불러와도 되는지 - AuthProvider 밖(화면만 그리는 시험)은 늘 true
export function useAuthReady() {
  const value = useContext(AuthReadyContext)
  return value === null ? true : value === true
}
