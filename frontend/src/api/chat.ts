/**
 * 聊天 API
 */

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api'

/**
 * 获取请求头（包含 Token）
 */
function getHeaders(): HeadersInit {
  const token = localStorage.getItem('token')
  const headers: HeadersInit = {
    'Content-Type': 'application/json',
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }
  return headers
}

/**
 * 获取用户的所有对话
 */
export async function getConversations(): Promise<any[]> {
  const response = await fetch(`${API_BASE}/conversations`, {
    headers: getHeaders(),
  })

  if (response.status === 401) {
    localStorage.removeItem('token')
    localStorage.removeItem('user')
    window.location.href = '/login'
    throw new Error('登录已过期')
  }

  const data = await response.json()
  return data.conversations
}

/**
 * 创建新对话
 */
export async function createConversation(): Promise<number> {
  const response = await fetch(`${API_BASE}/conversations`, {
    method: 'POST',
    headers: getHeaders(),
  })

  const data = await response.json()
  return data.id
}

/**
 * 获取对话的所有消息
 */
export async function getConversationMessages(convId: number): Promise<any[]> {
  const response = await fetch(`${API_BASE}/conversations/${convId}/messages`, {
    headers: getHeaders(),
  })

  const data = await response.json()
  return data.messages
}

/**
 * 删除对话
 */
export async function deleteConversation(convId: number): Promise<void> {
  await fetch(`${API_BASE}/conversations/${convId}`, {
    method: 'DELETE',
    headers: getHeaders(),
  })
}

/**
 * 取消当前任务
 */
export async function cancelTask(convId: number): Promise<void> {
  await fetch(`${API_BASE}/chat/cancel`, {
    method: 'POST',
    headers: getHeaders(),
    body: JSON.stringify({ conversation_id: convId }),
  })
}

/**
 * 发送消息（流式）
 */
export async function sendMessageStream(
  message: string,
  conversationId: number | null,
  onToken: (token: string) => void,
  onConversationId?: (id: number) => void
): Promise<void> {
  const response = await fetch(`${API_BASE}/chat/stream`, {
    method: 'POST',
    headers: getHeaders(),
    body: JSON.stringify({
      message,
      conversation_id: conversationId,
    }),
  })

  if (response.status === 401) {
    localStorage.removeItem('token')
    localStorage.removeItem('user')
    window.location.href = '/login'
    throw new Error('登录已过期')
  }

  if (!response.ok) {
    throw new Error('发送消息失败')
  }

  const reader = response.body?.getReader()
  if (!reader) {
    throw new Error('无法读取响应流')
  }

  const decoder = new TextDecoder()

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    const chunk = decoder.decode(value)
    const lines = chunk.split('\n')

    for (const line of lines) {
      if (line.startsWith('data: ')) {
        try {
          const data = JSON.parse(line.slice(6))
          if (data.type === 'token') {
            onToken(data.content)
          } else if (data.type === 'conversation_id') {
            onConversationId?.(parseInt(data.content))
          } else if (data.type === 'done') {
            return
          }
        } catch (e) {
          // 忽略解析错误
        }
      }
    }
  }
}
