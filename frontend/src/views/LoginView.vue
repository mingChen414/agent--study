<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'

const router = useRouter()
const username = ref('')
const password = ref('')
const isLoading = ref(false)
const errorMsg = ref('')

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api'

const handleLogin = async () => {
  if (!username.value || !password.value) {
    errorMsg.value = '请输入用户名和密码'
    return
  }
  isLoading.value = true
  errorMsg.value = ''
  try {
    const response = await fetch(`${API_BASE}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: username.value, password: password.value }),
    })
    const data = await response.json()
    if (!response.ok) {
      errorMsg.value = data.detail || '登录失败'
      return
    }
    localStorage.setItem('token', data.token)
    localStorage.setItem('user', JSON.stringify(data.user))
    router.push('/')
  } catch (error) {
    errorMsg.value = '网络错误，请稍后重试'
  } finally {
    isLoading.value = false
  }
}

const fillAccount = (user: string, pass: string) => {
  username.value = user
  password.value = pass
}
</script>

<template>
  <div class="login-page">
    <div class="login-card">
      <!-- Logo + 标题 -->
      <div class="logo-section">
        <div class="logo-icon">
          <svg width="48" height="48" viewBox="0 0 48 48" fill="none">
            <circle cx="20" cy="20" r="14" stroke="#1a1a1a" stroke-width="3" fill="none"/>
            <line x1="30" y1="30" x2="42" y2="42" stroke="#1a1a1a" stroke-width="3" stroke-linecap="round"/>
            <path d="M14 20 L18 24 L26 16" stroke="#1a1a1a" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
          </svg>
        </div>
        <h1>金融智能检索分析系统</h1>
      </div>

      <!-- 登录表单 -->
      <form @submit.prevent="handleLogin" class="login-form">
        <div class="input-group">
          <input v-model="username" type="text" placeholder="用户名" :disabled="isLoading" />
        </div>
        <div class="input-group">
          <input v-model="password" type="password" placeholder="密码" :disabled="isLoading" @keydown.enter="handleLogin" />
        </div>
        <div v-if="errorMsg" class="error-msg">{{ errorMsg }}</div>
        <button type="submit" class="login-btn" :disabled="isLoading">
          {{ isLoading ? '登录中...' : '登 录' }}
        </button>
      </form>

      <!-- 快速体验 -->
      <div class="demo-section">
        <p>快速体验</p>
        <div class="demo-btns">
          <button @click="fillAccount('admin', 'admin123')">管理员</button>
          <button @click="fillAccount('analyst1', 'analyst123')">分析师</button>
          <button @click="fillAccount('user1', 'user123')">普通用户</button>
        </div>
      </div>

      <div class="register-link">
        还没有账号？<router-link to="/register">立即注册</router-link>
      </div>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  background: #f8f9fa;
}

.login-card {
  width: 400px;
  padding: 48px 40px;
  background: white;
  border-radius: 16px;
  box-shadow: 0 4px 24px rgba(0, 0, 0, 0.06);
}

.logo-section {
  display: flex;
  flex-direction: column;
  align-items: center;
  margin-bottom: 40px;
}

.logo-icon {
  margin-bottom: 16px;
}

.logo-section h1 {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  color: #1a1a1a;
  letter-spacing: 1px;
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.input-group input {
  width: 100%;
  padding: 14px 16px;
  border: 1px solid #e0e0e0;
  border-radius: 8px;
  font-size: 14px;
  background: #fafafa;
  transition: all 0.2s;
}

.input-group input:focus {
  outline: none;
  border-color: #1a1a1a;
  background: white;
}

.input-group input::placeholder {
  color: #bbb;
}

.error-msg {
  padding: 10px 12px;
  background: #fff5f5;
  color: #e53e3e;
  border-radius: 6px;
  font-size: 13px;
}

.login-btn {
  padding: 14px;
  background: #1a1a1a;
  color: white;
  border: none;
  border-radius: 8px;
  font-size: 15px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.2s;
  margin-top: 8px;
}

.login-btn:hover:not(:disabled) {
  background: #333;
}

.login-btn:disabled {
  background: #ccc;
  cursor: not-allowed;
}

.demo-section {
  margin-top: 32px;
  padding-top: 24px;
  border-top: 1px solid #f0f0f0;
  text-align: center;
}

.demo-section p {
  margin: 0 0 12px 0;
  font-size: 12px;
  color: #bbb;
}

.demo-btns {
  display: flex;
  gap: 8px;
}

.demo-btns button {
  flex: 1;
  padding: 10px;
  background: #f5f5f5;
  border: 1px solid #eee;
  border-radius: 6px;
  cursor: pointer;
  font-size: 13px;
  color: #666;
  transition: all 0.2s;
}

.demo-btns button:hover {
  background: #1a1a1a;
  color: white;
  border-color: #1a1a1a;
}

.register-link {
  margin-top: 20px;
  text-align: center;
  font-size: 13px;
  color: #999;
}

.register-link a {
  color: #4a90d9;
  text-decoration: none;
}

.register-link a:hover {
  text-decoration: underline;
}
</style>
