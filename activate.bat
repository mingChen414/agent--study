@echo off
set "PROJECT_ROOT=%~dp0"
echo 正在激活 finance-agent 环境...
if not exist "%PROJECT_ROOT%venv\Scripts\activate.bat" (
    echo 未找到虚拟环境，请先在项目根目录创建 venv。
    exit /b 1
)
call "%PROJECT_ROOT%venv\Scripts\activate.bat"
echo 环境已激活！
echo.
echo 可用命令：
echo   python main.py     - 运行主程序
echo   pip list          - 查看已安装包
echo   deactivate        - 退出环境
