@echo off
chcp 65001 >nul

echo ========================================
echo   金融 Agent 检索分析系统 - 启动脚本
echo ========================================
echo.

REM 启动后端
echo [1/2] 启动后端 API 服务...
start "后端API" cmd /k "cd /d D:\pi agent\金融Agent检索分析系统\backend && D:\pi agent\金融Agent检索分析系统\venv\Scripts\python.exe main.py"

REM 等待后端启动
timeout /t 3 /nobreak >nul

REM 启动前端
echo [2/2] 启动前端开发服务器...
start "前端" cmd /k "cd /d D:\pi agent\金融Agent检索分析系统\frontend && npm run dev"

echo.
echo ========================================
echo   服务启动中...
echo   后端: http://localhost:8000
echo   前端: http://localhost:5173
echo ========================================
echo.
pause
