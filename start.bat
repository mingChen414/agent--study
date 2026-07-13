@echo off
chcp 65001 >nul
set "PROJECT_ROOT=%~dp0"

echo ========================================
echo   金融 Agent 检索分析系统 - 启动脚本
echo ========================================
echo.

REM 启动后端
echo [1/2] 启动后端 API 服务...
start "后端API" /D "%PROJECT_ROOT%" cmd /k ""%PROJECT_ROOT%venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload"

REM 等待后端启动
timeout /t 3 /nobreak >nul

REM 启动前端
echo [2/2] 启动前端开发服务器...
start "前端" /D "%PROJECT_ROOT%frontend" cmd /k "npm run dev"

echo.
echo ========================================
echo   服务启动中...
echo   后端: http://localhost:8000
echo   前端: http://localhost:5173
echo ========================================
echo.
pause
