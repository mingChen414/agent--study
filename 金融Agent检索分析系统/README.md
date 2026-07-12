# 金融 Agent 检索分析系统

基于 picoagents 框架的金融领域 AI Agent 学习项目。

## 环境搭建

### 1. 激活虚拟环境

```bash
# Windows
D:\pi agent\金融Agent检索分析系统\venv\Scripts\activate.bat

# 或者双击 activate.bat
```

### 2. 设置 API Key

```bash
# Windows
set OPENAI_API_KEY=你的API_KEY

# Linux/Mac
export OPENAI_API_KEY=你的API_KEY
```

### 3. 运行测试

```bash
python main.py
```

## 项目结构

```
金融Agent检索分析系统/
├── venv/                    # Python 虚拟环境
├── src/                     # 源代码（待创建）
├── main.py                  # 入口文件（测试用）
├── requirements.txt         # 依赖清单
├── PRD.md                   # 产品需求文档
├── FRONTEND_DESIGN.md       # 前端设计文档
└── README.md                # 本文档
```

## 已安装的依赖

| 包名 | 版本 | 用途 |
|------|------|------|
| picoagents | 0.4.0 | Agent 框架 |
| openai | 1.107.1 | LLM API |
| fastapi | 0.139.0 | Web 框架 |
| pandas | 3.0.3 | 数据处理 |
| matplotlib | 3.11.0 | 图表生成 |
| tavily-python | 0.7.26 | 搜索 API |
| httpx | 0.28.1 | HTTP 客户端 |

## 下一步

1. 阅读 PRD.md 了解项目需求
2. 阅读 FRONTEND_DESIGN.md 了解前端设计
3. 开始第一阶段：基础搭建
