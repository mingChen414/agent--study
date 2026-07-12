"""
WebUI 命令行界面

提供启动 Web 界面的命令行入口，用于与 Agent、编排器、工作流交互
"""

import argparse
import logging
import os
import sys
import webbrowser
from pathlib import Path
from typing import Any, Optional

import uvicorn

from ._discovery import PicoAgentsScanner
from ._server import create_app

logger: logging.Logger = logging.getLogger(__name__)


def webui(
    entities_dir: Optional[str] = None,
    port: int = 8080,
    host: str = "127.0.0.1",
    auto_open: bool = True,
    reload: bool = False,
    log_level: str = "info",
    app: Optional[Any] = None,
) -> None:
    """启动 PicoAgents WebUI 服务器

    Args:
        entities_dir: 要扫描的目录，包含 Agent、编排器、工作流
                      如果为 None，只提供程序注册的实体
                      CLI 默认为当前目录
        port: 服务器端口
        host: 绑定的主机地址
        auto_open: 是否自动打开浏览器
        reload: 是否启用热重载 (开发用)
        log_level: 日志级别 (debug/info/warning/error)
        app: 可选的预配置 FastAPI 应用
    """
    # 只有提供了目录且没有预配置 app 时才执行发现
    if entities_dir is not None and app is None:
        # 转换为绝对路径
        entities_path = Path(entities_dir).resolve()

        if not entities_path.exists():
            print(f"❌ 目录不存在: {entities_path}")
            sys.exit(1)

        if not entities_path.is_dir():
            print(f"❌ 路径不是目录: {entities_path}")
            sys.exit(1)

        print(f"🔍 扫描 {entities_path} 查找 Agent、编排器和工作流...")

        # 快速发现检查，给用户反馈
        scanner = PicoAgentsScanner(str(entities_path))
        try:
            discovered = scanner.discover_entities()

            if discovered:
                print(f"📋 发现 {len(discovered)} 个实体:")
                for entity in discovered:
                    print(f"   • {entity.id} ({entity.type})")
            else:
                print(f"⚠️  在 {entities_path} 中未找到 Agent、编排器或工作流")
                print("   请确保目录包含有效的 Python 模块，其中定义了:")
                print("   - agent = Agent(...)")
                print("   - orchestrator = RoundRobinOrchestrator(...)")
                print("   - workflow = Workflow(...)")
        except Exception as e:
            print(f"⚠️  发现过程中出错: {e}")
            print("   继续启动，实体可能在运行时被发现")

    print(f"🚀 PicoAgents WebUI 启动在 http://{host}:{port}")

    # 如果没有预配置的 app，创建一个
    if app is None:
        app = create_app(entities_dir=entities_dir)

    if auto_open:
        # 延迟打开浏览器
        def open_browser() -> None:
            import threading
            import time

            def _open() -> None:
                time.sleep(1.5)  # 等待服务器启动
                webbrowser.open(f"http://{host}:{port}")

            threading.Thread(target=_open, daemon=True).start()

        open_browser()

    # 启动服务器
    uvicorn.run(
        app,
        host=host,
        port=port,
        reload=reload,
        log_level=log_level,
        access_log=True,
    )


def main() -> None:
    """CLI 入口函数"""
    parser = argparse.ArgumentParser(
        description="启动 PicoAgents WebUI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  picoagentsui                    # 扫描当前目录
  picoagentsui --dir ./agents     # 扫描指定目录
  picoagentsui --port 8000        # 使用其他端口
  picoagentsui --no-open          # 不自动打开浏览器
  picoagentsui --reload           # 启用热重载 (开发用)
        """,
    )

    parser.add_argument(
        "--dir",
        default=".",
        help="扫描 Agent、编排器和工作流的目录 (默认: 当前目录)",
    )
    parser.add_argument(
        "--port",
        "-p",
        type=int,
        default=8080,
        help="服务器端口 (默认: 8080)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="绑定的主机地址 (默认: 127.0.0.1)",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="不自动打开浏览器",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="启用热重载 (开发用)",
    )
    parser.add_argument(
        "--log-level",
        choices=["debug", "info", "warning", "error"],
        default="info",
        help="日志级别 (默认: info)",
    )

    args = parser.parse_args()

    # 配置日志
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper()),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    try:
        webui(
            entities_dir=args.dir,
            port=args.port,
            host=args.host,
            auto_open=not args.no_open,
            reload=args.reload,
            log_level=args.log_level,
        )
    except KeyboardInterrupt:
        print("\n👋 正在关闭 PicoAgents WebUI")
        sys.exit(0)
    except Exception as e:
        print(f"❌ 启动 WebUI 出错: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
