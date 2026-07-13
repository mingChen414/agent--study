<script setup lang="ts">
import { ref, nextTick, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import {
  sendMessageStream,
  getConversations,
  createConversation,
  getConversationMessages,
  deleteConversation as apiDeleteConversation,
  cancelTask
} from '../api/chat'

const router = useRouter()

interface Message {
  role: 'user' | 'assistant'
  content: string
  timestamp: string
}

interface Conversation {
  id: number
  title: string
  created_at: string
}

interface UserInfo {
  id: number
  username: string
  role: string
  display_name?: string
}

const inputMessage = ref('')
const messages = ref<Message[]>([])
const isLoading = ref(false)
const messagesContainer = ref<HTMLElement | null>(null)
const user = ref<UserInfo | null>(null)

// 对话管理
const conversations = ref<Conversation[]>([])
const currentConversationId = ref<number | null>(null)

const roleLabels: Record<string, string> = {
  user: '用户',
  analyst: '分析师',
  trader: '交易员',
  admin: '管理员',
}

onMounted(async () => {
  const userStr = localStorage.getItem('user')
  if (userStr) {
    user.value = JSON.parse(userStr)
  }
  // 加载对话列表
  await loadConversations()
})

// 加载对话列表
const loadConversations = async () => {
  try {
    conversations.value = await getConversations()
  } catch (e) {
    console.error('加载对话列表失败:', e)
  }
}

// 创建新对话
const createNewConversation = () => {
  currentConversationId.value = null
  messages.value = []
}

// 切换对话
const switchConversation = async (id: number) => {
  currentConversationId.value = id
  try {
    const msgs = await getConversationMessages(id)
    messages.value = msgs.map(m => ({
      role: m.role,
      content: m.content,
      timestamp: m.created_at,
    }))
  } catch (e) {
    console.error('加载消息失败:', e)
  }
}

// 删除对话
const handleDeleteConversation = async (id: number) => {
  try {
    await apiDeleteConversation(id)
    if (currentConversationId.value === id) {
      currentConversationId.value = null
      messages.value = []
    }
    await loadConversations()
  } catch (e) {
    console.error('删除对话失败:', e)
  }
}

// 发送消息
const handleSend = async () => {
  // 如果正在加载，点击按钮就是取消
  if (isLoading.value) {
    handleCancel()
    return
  }

  const content = inputMessage.value.trim()
  if (!content) return

  // 添加用户消息到界面
  messages.value.push({
    role: 'user',
    content,
    timestamp: new Date().toISOString(),
  })
  inputMessage.value = ''
  isLoading.value = true

  // 添加助手消息占位
  const assistantMessage: Message = {
    role: 'assistant',
    content: '',
    timestamp: new Date().toISOString(),
  }
  messages.value.push(assistantMessage)
  const msgIndex = messages.value.length - 1

  try {
    await sendMessageStream(
      content,
      currentConversationId.value,
      (token) => {
        messages.value[msgIndex].content += token
        scrollToBottom()
      },
      (convId) => {
        currentConversationId.value = convId
      }
    )
  } catch (error) {
    if (messages.value[msgIndex].content) {
      // 有内容说明是中断，不是错误
    } else {
      messages.value[msgIndex].content = '抱歉，发生了错误。请稍后重试。'
    }
  } finally {
    isLoading.value = false
    scrollToBottom()
    await loadConversations()
  }
}

// 取消任务
const handleCancel = async () => {
  if (currentConversationId.value) {
    await cancelTask(currentConversationId.value)
  }
  isLoading.value = false
}

const scrollToBottom = async () => {
  await nextTick()
  if (messagesContainer.value) {
    messagesContainer.value.scrollTop = messagesContainer.value.scrollHeight
  }
}

const handleLogout = () => {
  localStorage.removeItem('token')
  localStorage.removeItem('user')
  router.push('/login')
}

const formatTime = (dateStr: string) => {
  const date = new Date(dateStr)
  const now = new Date()
  const isToday = date.toDateString() === now.toDateString()
  if (isToday) {
    return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  }
  return date.toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' })
}
</script>

<template>
  <div class="layout">
    <!-- 左侧边栏 -->
    <aside class="sidebar">
      <div class="user-card" v-if="user">
        <div class="avatar">{{ user.username[0].toUpperCase() }}</div>
        <div class="user-info">
          <div class="user-name">{{ user.display_name || user.username }}</div>
          <div class="user-role">{{ roleLabels[user.role] || user.role }}</div>
        </div>
      </div>

      <button class="new-chat-btn" @click="createNewConversation">
        <span>+</span> 新建对话
      </button>

      <div class="history-section">
        <div class="section-title">对话历史</div>
        <div class="history-list">
          <div
            v-for="conv in conversations"
            :key="conv.id"
            :class="['history-item', { active: conv.id === currentConversationId }]"
            @click="switchConversation(conv.id)"
          >
            <div class="history-title">{{ conv.title }}</div>
            <div class="history-meta">
              <span class="history-time">{{ formatTime(conv.created_at) }}</span>
              <button class="delete-btn" @click.stop="handleDeleteConversation(conv.id)">×</button>
            </div>
          </div>
        </div>
      </div>

      <div class="sidebar-footer">
        <button class="logout-btn" @click="handleLogout">退出登录</button>
      </div>
    </aside>

    <!-- 右侧主区域 -->
    <main class="main-content">
      <div class="messages" ref="messagesContainer">
        <div v-if="messages.length === 0" class="empty-state">
          <div class="empty-icon">💬</div>
          <h2>开始对话</h2>
          <p>我可以帮您查询股票信息、进行金融计算、分析市场数据</p>
          <div class="suggestions">
            <button @click="inputMessage = '查询贵州茅台的股价'">查询贵州茅台</button>
            <button @click="inputMessage = '今天A股市场怎么样'">A股市场分析</button>
            <button @click="inputMessage = '搜索新能源汽车新闻'">新能源新闻</button>
          </div>
        </div>

        <div v-else class="message-list">
          <div
            v-for="(msg, index) in messages"
            :key="index"
            :class="['message', msg.role, { loading: isLoading && index === messages.length - 1 && msg.role === 'assistant' && !msg.content }]"
          >
            <div class="message-avatar">
              <span v-if="msg.role === 'user'">U</span>
              <span v-else-if="isLoading && index === messages.length - 1 && !msg.content">★</span>
              <span v-else>AI</span>
            </div>
            <div class="message-content">
              <div class="message-text">{{ msg.content }}</div>
              <div class="message-time" v-if="msg.content">
                {{ new Date(msg.timestamp).toLocaleTimeString() }}
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="input-area">
        <div class="input-wrapper">
          <textarea
            v-model="inputMessage"
            @keydown.enter.exact.prevent="handleSend"
            placeholder="输入您的问题..."
            rows="1"
            :disabled="isLoading"
          ></textarea>
          <button
            @click="handleSend"
            :disabled="!inputMessage.trim() && !isLoading"
            :class="['send-btn', { stopping: isLoading }]"
          >
            <span v-if="!isLoading">↑</span>
            <span v-else class="stop-icon">■</span>
          </button>
        </div>
      </div>
    </main>
  </div>
</template>

<style scoped>
.layout {
  display: flex;
  height: 100vh;
  background: #f8f9fa;
}

.sidebar {
  width: 260px;
  background: white;
  border-right: 1px solid #eee;
  display: flex;
  flex-direction: column;
  color: #333;
}

.user-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 20px;
  border-bottom: 1px solid #f0f0f0;
}

.avatar {
  width: 40px;
  height: 40px;
  background: #3b82f6;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 600;
  font-size: 16px;
  color: white;
}

.user-info { flex: 1; }
.user-name { font-size: 14px; font-weight: 500; color: #333; }
.user-role { font-size: 12px; color: #999; margin-top: 2px; }

.new-chat-btn {
  margin: 16px;
  padding: 12px;
  background: #f5f5f5;
  border: 1px solid #e0e0e0;
  border-radius: 8px;
  color: #333;
  cursor: pointer;
  font-size: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  transition: all 0.2s;
}

.new-chat-btn:hover { background: #e8e8e8; }

.history-section {
  flex: 1;
  overflow-y: auto;
  padding: 0 12px;
}

.section-title {
  font-size: 12px;
  color: #999;
  padding: 8px;
  text-transform: uppercase;
}

.history-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.history-item {
  padding: 10px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.2s;
}

.history-item:hover { background: #f5f5f5; }
.history-item.active { background: #e8f0fe; }

.history-title {
  font-size: 13px;
  color: #333;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.history-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 4px;
}

.history-time { font-size: 11px; color: #bbb; }

.delete-btn {
  background: none;
  border: none;
  color: #ccc;
  cursor: pointer;
  font-size: 14px;
  padding: 0 4px;
  opacity: 0;
  transition: opacity 0.2s;
}

.history-item:hover .delete-btn { opacity: 1; }
.delete-btn:hover { color: #e53e3e; }

.sidebar-footer {
  padding: 16px;
  border-top: 1px solid #f0f0f0;
}

.logout-btn {
  width: 100%;
  padding: 10px;
  background: transparent;
  border: 1px solid #e0e0e0;
  border-radius: 8px;
  color: #999;
  cursor: pointer;
  font-size: 13px;
  transition: all 0.2s;
}

.logout-btn:hover { background: #f5f5f5; color: #333; }

.main-content {
  flex: 1;
  display: flex;
  flex-direction: column;
}

.messages {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  text-align: center;
}

.empty-icon { font-size: 48px; margin-bottom: 16px; }
.empty-state h2 { margin: 0 0 8px 0; font-size: 20px; color: #333; }
.empty-state p { margin: 0 0 24px 0; color: #999; font-size: 14px; }

.suggestions { display: flex; gap: 8px; }

.suggestions button {
  padding: 10px 16px;
  background: white;
  border: 1px solid #e0e0e0;
  border-radius: 20px;
  cursor: pointer;
  font-size: 13px;
  color: #666;
  transition: all 0.2s;
}

.suggestions button:hover {
  background: #3b82f6;
  color: white;
  border-color: #3b82f6;
}

.message-list {
  max-width: 700px;
  margin: 0 auto;
}

.message {
  display: flex;
  gap: 12px;
  margin-bottom: 20px;
}

.message.user { flex-direction: row-reverse; }

.message-avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: #e0e0e0;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  font-size: 12px;
  font-weight: 600;
}

.message.assistant .message-avatar {
  background: #10b981;
  color: white;
}

.message.user .message-avatar {
  background: #3b82f6;
  color: white;
}

/* 加载中的星星动画 */
.message.assistant.loading .message-avatar {
  animation: spin-star 1s linear infinite;
}

@keyframes spin-star {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.message-content {
  max-width: 80%;
}

.message.user .message-content {
  max-width: 70%;
}

.message-text {
  line-height: 1.6;
  font-size: 14px;
  white-space: pre-wrap;
}

.message.user .message-text {
  padding: 12px 16px;
  border-radius: 12px;
  background: #3b82f6;
  color: white;
}

.message-time {
  font-size: 11px;
  color: #bbb;
  margin-top: 4px;
}

.message.user .message-time { text-align: right; }

.input-area {
  padding: 16px 24px;
  background: white;
  border-top: 1px solid #eee;
}

.input-wrapper {
  display: flex;
  gap: 12px;
  max-width: 700px;
  margin: 0 auto;
  align-items: flex-end;
}

.input-wrapper textarea {
  flex: 1;
  padding: 14px 16px;
  border: 1px solid #e0e0e0;
  border-radius: 12px;
  resize: none;
  font-size: 14px;
  font-family: inherit;
  outline: none;
  transition: border-color 0.2s;
  max-height: 120px;
}

.input-wrapper textarea:focus { border-color: #3b82f6; }

.send-btn {
  width: 44px;
  height: 44px;
  background: #3b82f6;
  color: white;
  border: none;
  border-radius: 50%;
  cursor: pointer;
  font-size: 18px;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: background 0.2s;
  flex-shrink: 0;
}

.send-btn:hover:not(:disabled) { background: #2563eb; }

.send-btn.stopping {
  background: #ef4444;
}

.send-btn.stopping:hover {
  background: #dc2626;
}

.stop-icon {
  font-size: 14px;
}
.send-btn:disabled { background: #e0e0e0; cursor: not-allowed; }

.spinner {
  width: 16px;
  height: 16px;
  border: 2px solid #fff;
  border-top-color: transparent;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin { to { transform: rotate(360deg); } }
</style>
