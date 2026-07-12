<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'

const router = useRouter()
const username = ref('')
const password = ref('')
const confirmPassword = ref('')
const role = ref('user')
const displayName = ref('')
const isLoading = ref(false)
const errorMsg = ref('')

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api'

const roles = [
  { value: 'user', label: '普通用户', desc: '查询公开数据' },
  { value: 'analyst', label: '分析师', desc: '数据分析与报告' },
  { value: 'trader', label: '交易员', desc: '交易操作' },
]

const handleRegister = async () => {
  errorMsg.value = ''

  if (!username.value || !password.value) {
    errorMsg.value = '请填写用户名和密码'
    return
  }

  if (password.value !== confirmPassword.value) {
    errorMsg.value = '两次密码不一致'
    return
  }

  if (password.value.length < 6) {
    errorMsg.value = '密码至少6位'
    return
  }

  isLoading.value = true

  try {
    const response = await fetch(`${API_BASE}/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        username: username.value,
        password: password.value,
        role: role.value,
        display_name: displayName.value || username.value,
      }),
    })

    const data = await response.json()

    if (!response.ok) {
      errorMsg.value = data.detail || '注册失败'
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
</script>

<template>
  <div class="register-page">
    <div class="register-card">
      <!-- Logo -->
      <div class="logo-section">
        <div class="logo-icon">
          <svg width="48" height="48" viewBox="0 0 48 48" fill="none">
            <circle cx="20" cy="20" r="14" stroke="#1a1a1a" stroke-width="3" fill="none"/>
            <line x1="30" y1="30" x2="42" y2="42" stroke="#1a1a1a" stroke-width="3" stroke-linecap="round"/>
            <path d="M14 20 L18 24 L26 16" stroke="#1a1a1a" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
          </svg>
        </div>
        <h1>创建账号</h1>
        <p>注册后即可使用金融智能检索分析系统</p>
      </div>

      <!-- 注册表单 -->
      <form @submit.prevent="handleRegister" class="register-form">
        <div class="input-group">
          <label>用户名</label>
          <input v-model="username" type="text" placeholder="请输入用户名" :disabled="isLoading" />
        </div>

        <div class="input-group">
          <label>显示名称（可选）</label>
          <input v-model="displayName" type="text" placeholder="用于显示的名称" :disabled="isLoading" />
        </div>

        <div class="input-group">
          <label>密码</label>
          <input v-model="password" type="password" placeholder="至少6位" :disabled="isLoading" />
        </div>

        <div class="input-group">
          <label>确认密码</label>
          <input v-model="confirmPassword" type="password" placeholder="再次输入密码" :disabled="isLoading" />
        </div>

        <div class="input-group">
          <label>选择角色</label>
          <div class="role-options">
            <label
              v-for="r in roles"
              :key="r.value"
              :class="['role-option', { active: role === r.value }]"
            >
              <input type="radio" :value="r.value" v-model="role" />
              <div class="role-info">
                <span class="role-name">{{ r.label }}</span>
                <span class="role-desc">{{ r.desc }}</span>
              </div>
            </label>
          </div>
        </div>

        <div v-if="errorMsg" class="error-msg">{{ errorMsg }}</div>

        <button type="submit" class="register-btn" :disabled="isLoading">
          {{ isLoading ? '注册中...' : '注 册' }}
        </button>
      </form>

      <div class="login-link">
        已有账号？<router-link to="/login">去登录</router-link>
      </div>
    </div>
  </div>
</template>

<style scoped>
.register-page {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  background: #f8f9fa;
}

.register-card {
  width: 420px;
  padding: 40px;
  background: white;
  border-radius: 16px;
  box-shadow: 0 4px 24px rgba(0, 0, 0, 0.06);
}

.logo-section {
  display: flex;
  flex-direction: column;
  align-items: center;
  margin-bottom: 32px;
}

.logo-icon {
  margin-bottom: 16px;
}

.logo-section h1 {
  margin: 0 0 8px 0;
  font-size: 22px;
  font-weight: 600;
  color: #1a1a1a;
}

.logo-section p {
  margin: 0;
  font-size: 13px;
  color: #999;
}

.register-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.input-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.input-group label {
  font-size: 13px;
  font-weight: 500;
  color: #666;
}

.input-group input {
  padding: 12px 14px;
  border: 1px solid #e0e0e0;
  border-radius: 8px;
  font-size: 14px;
  background: #fafafa;
  transition: all 0.2s;
}

.input-group input:focus {
  outline: none;
  border-color: #4a90d9;
  background: white;
}

.role-options {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.role-option {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid #e0e0e0;
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.2s;
}

.role-option:hover {
  border-color: #ccc;
}

.role-option.active {
  border-color: #4a90d9;
  background: #f0f7ff;
}

.role-option input[type="radio"] {
  accent-color: #4a90d9;
}

.role-info {
  display: flex;
  flex-direction: column;
}

.role-name {
  font-size: 14px;
  font-weight: 500;
  color: #333;
}

.role-desc {
  font-size: 12px;
  color: #999;
}

.error-msg {
  padding: 10px 12px;
  background: #fff5f5;
  color: #e53e3e;
  border-radius: 6px;
  font-size: 13px;
}

.register-btn {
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

.register-btn:hover:not(:disabled) {
  background: #333;
}

.register-btn:disabled {
  background: #ccc;
  cursor: not-allowed;
}

.login-link {
  margin-top: 24px;
  text-align: center;
  font-size: 13px;
  color: #999;
}

.login-link a {
  color: #4a90d9;
  text-decoration: none;
}

.login-link a:hover {
  text-decoration: underline;
}
</style>
