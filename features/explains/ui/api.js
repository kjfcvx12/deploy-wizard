import { request } from '@shared/ui/api.js'

// features/explains/router.py 와 1:1
export const explainCatalog = async () => request('/api/explains/catalog')

// 한데 묶어 쓰는 쪽을 위한 객체
export const explainApi = { catalog: explainCatalog }
