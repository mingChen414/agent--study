# 金融 Agent 检索分析系统

## 快速开始

### 1. 安装前端依赖

```bash
cd frontend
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
.\venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```

终端2 - 前端：
```bash
cd frontend
npm run dev
```

### 3. 访问

- 前端界面：http://localhost:5173
- 后端 API：http://localhost:8000
- API 文档：http://localhost:8000/docs

## 项目结构

```
agent--study/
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

## SQL Agent 开发数据

银行业 NL2SQL 数据已规范化到 `data/bank_nl2sql/`，包含 13 家匿名机构、21 个指标、132,678 条指标值，以及 120/40/40 划分的训练、验证和测试问答。

构建并验证本地只读开发数据库：

```bash
python scripts/load_sql_agent_dev_db.py
python scripts/verify_bank_nl2sql_dataset.py
```

生成的 `backend/data/sql_agent_dev.db` 不提交 Git；源问答答案不会导入查询数据库。

详细数据说明见 `data/bank_nl2sql/README.md`，产品范围与安全要求见 `SQL_AGENT_PRD.md`。

## 打包桌面版

```bash
cd frontend
npm run electron:build
```

输出目录：`dist-electron/`
