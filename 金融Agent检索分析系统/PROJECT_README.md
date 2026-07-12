# 金融 Agent 检索分析系统

## 快速开始

### 1. 安装前端依赖

```bash
cd D:\pi agent\金融Agent检索分析系统\frontend
npm install
```

### 2. 启动项目

**方式一：使用启动脚本（推荐）**
```bash
# 双击 start.bat
```

**方式二：手动启动**

终端1 - 后端：
```bash
cd D:\pi agent\金融Agent检索分析系统\backend
D:\pi agent\金融Agent检索分析系统\venv\Scripts\python.exe main.py
```

终端2 - 前端：
```bash
cd D:\pi agent\金融Agent检索分析系统\frontend
npm run dev
```

### 3. 访问

- 前端界面：http://localhost:5173
- 后端 API：http://localhost:8000
- API 文档：http://localhost:8000/docs

## 项目结构

```
金融Agent检索分析系统/
├── backend/                 # 后端 API
│   └── main.py             # FastAPI 服务
├── frontend/                # 前端 Vue 项目
│   ├── src/
│   │   ├── views/          # 页面组件
│   │   ├── api/            # API 调用
│   │   ├── router/         # 路由配置
│   │   └── stores/         # 状态管理
│   ├── electron/           # 桌面版 Electron
│   └── package.json
├── venv/                    # Python 虚拟环境
├── start.bat                # 启动脚本
└── README.md
```

## 路由说明

| 路由 | 页面 | 说明 |
|------|------|------|
| `/` | ChatView | 聊天主界面 |
| `/stock/:code` | StockView | 股票详情页 |
| `/history` | HistoryView | 历史记录页 |

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/chat` | 发送消息（非流式） |
| POST | `/api/chat/stream` | 发送消息（流式 SSE） |
| GET | `/api/stock/:code` | 获取股票行情 |
| GET | `/api/stock/search?q=xxx` | 搜索股票 |
| GET | `/api/health` | 健康检查 |

## 打包桌面版

```bash
cd D:\pi agent\金融Agent检索分析系统\frontend
npm run electron:build
```

输出目录：`dist-electron/`
