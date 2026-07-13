<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()
const stockCode = route.params.code as string

const stock = ref<any>(null)
const loading = ref(true)

onMounted(async () => {
  try {
    const response = await fetch(`/api/stock/${stockCode}`)
    if (response.ok) {
      stock.value = await response.json()
    }
  } catch (error) {
    console.error('获取股票数据失败:', error)
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div class="stock-container">
    <header class="stock-header">
      <button @click="router.back()" class="back-button">← 返回</button>
      <h1>{{ stock?.name || '加载中...' }} ({{ stockCode }})</h1>
    </header>

    <div v-if="loading" class="loading">加载中...</div>

    <div v-else-if="stock" class="stock-info">
      <div class="price-card">
        <div class="current-price">
          <span class="label">现价</span>
          <span class="value">{{ stock.price }} 元</span>
        </div>
        <div class="change" :class="{ positive: stock.change > 0, negative: stock.change < 0 }">
          <span class="value">{{ stock.change > 0 ? '+' : '' }}{{ stock.change }}</span>
          <span class="percent">({{ stock.change_percent }})</span>
        </div>
      </div>
    </div>

    <div v-else class="error">未找到股票数据</div>
  </div>
</template>

<style scoped>
.stock-container {
  height: 100vh;
  background: #f5f5f5;
}

.stock-header {
  display: flex;
  align-items: center;
  gap: 16px;
  background: linear-gradient(135deg, #1a73e8, #0d47a1);
  color: white;
  padding: 16px 24px;
}

.stock-header h1 {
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

.loading, .error {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 200px;
  color: #666;
}

.stock-info {
  padding: 24px;
}

.price-card {
  background: white;
  border-radius: 12px;
  padding: 24px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
}

.current-price {
  display: flex;
  flex-direction: column;
  margin-bottom: 8px;
}

.current-price .label {
  font-size: 14px;
  color: #666;
}

.current-price .value {
  font-size: 32px;
  font-weight: bold;
  color: #333;
}

.change {
  font-size: 18px;
}

.change.positive {
  color: #e53935;
}

.change.negative {
  color: #43a047;
}
</style>
