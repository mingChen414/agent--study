<script setup lang="ts">
import { useRouter } from 'vue-router'

const router = useRouter()
</script>

<template>
  <div class="history-container">
    <header class="history-header">
      <button @click="router.back()" class="back-button">← 返回</button>
      <h1>历史记录</h1>
    </header>

    <div class="content">
      <div class="empty-state">
        <div class="icon">📝</div>
        <h2>暂无历史记录</h2>
        <p>开始对话后，历史记录会显示在这里</p>
        <button @click="router.push('/')" class="start-button">开始对话</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.history-container {
  height: 100vh;
  background: #f5f5f5;
}

.history-header {
  display: flex;
  align-items: center;
  gap: 16px;
  background: linear-gradient(135deg, #1a73e8, #0d47a1);
  color: white;
  padding: 16px 24px;
}

.history-header h1 {
  margin: 0;
  font-size: 20px;
}

.back-button {
  background: rgba(255, 255, 255, 0.2);
  border: none;
  color: white;
  padding: 8px 16px;
  border-radius: 8px;
  cursor: pointer;
}

.content {
  display: flex;
  align-items: center;
  justify-content: center;
  height: calc(100% - 64px);
}

.empty-state {
  text-align: center;
  color: #666;
}

.empty-state .icon {
  font-size: 64px;
  margin-bottom: 16px;
}

.empty-state h2 {
  margin: 0 0 8px 0;
  color: #333;
}

.empty-state p {
  margin: 0 0 24px 0;
}

.start-button {
  padding: 12px 24px;
  background: #1a73e8;
  color: white;
  border: none;
  border-radius: 8px;
  cursor: pointer;
  font-size: 14px;
}

.start-button:hover {
  background: #1557b0;
}
</style>
