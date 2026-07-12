"""
ChromaDB 向量数据库模块

存储文档向量，支持语义搜索：
- 研报文档
- 新闻文档
- 财务数据

注意：首次运行需要下载嵌入模型（约500MB），需要网络连接。
如果遇到 SSL 问题，可以使用离线模式或配置代理。
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# 配置 SSL（解决下载模型时的问题）
os.environ["CURL_CA_BUNDLE"] = ""
os.environ["REQUESTS_CA_BUNDLE"] = ""

try:
    import chromadb
    from chromadb.config import Settings
    HAS_CHROMADB = True
except ImportError:
    HAS_CHROMADB = False
    chromadb = None


# 数据库目录
DB_DIR = Path(__file__).parent.parent / "data"
CHROMA_DIR = DB_DIR / "chromadb"


class VectorDatabase:
    """ChromaDB 向量数据库管理类"""

    def __init__(self, persist_directory: Optional[str] = None):
        """
        初始化向量数据库

        Args:
            persist_directory: 持久化目录，默认使用 data/chromadb
        """
        if not HAS_CHROMADB:
            raise ImportError("请安装 chromadb: pip install chromadb")

        self.persist_directory = persist_directory or str(CHROMA_DIR)

        # 确保目录存在
        Path(self.persist_directory).mkdir(parents=True, exist_ok=True)

        # 创建客户端（使用本地嵌入模型，避免下载问题）
        self.client = chromadb.PersistentClient(
            path=self.persist_directory,
            settings=Settings(
                anonymized_telemetry=False,  # 禁用匿名遥测
            )
        )

        # 创建或获取集合
        self._init_collections()

    def _init_collections(self):
        """初始化集合"""
        # 研报文档集合
        self.reports_collection = self.client.get_or_create_collection(
            name="financial_reports",
            metadata={"description": "金融研报文档"}
        )

        # 新闻文档集合
        self.news_collection = self.client.get_or_create_collection(
            name="financial_news",
            metadata={"description": "金融新闻文档"}
        )

        # 财务数据集合
        self.financials_collection = self.client.get_or_create_collection(
            name="financial_data",
            metadata={"description": "财务数据文档"}
        )

    # ==================== 研报操作 ====================

    def add_report(self, report_id: str, content: str, metadata: Dict = None) -> bool:
        """
        添加研报文档

        Args:
            report_id: 文档ID
            content: 文档内容
            metadata: 元数据（标题、来源、日期等）
        """
        try:
            # 清理 metadata 中的值（ChromaDB 要求值是 str/int/float/bool）
            clean_metadata = self._clean_metadata(metadata)
            self.reports_collection.upsert(
                ids=[report_id],
                documents=[content],
                metadatas=[clean_metadata]
            )
            return True
        except Exception as e:
            print(f"添加研报失败: {e}")
            return False

    def search_reports(self, query: str, n_results: int = 5) -> List[Dict]:
        """
        语义搜索研报

        Args:
            query: 搜索查询
            n_results: 返回结果数量
        """
        try:
            results = self.reports_collection.query(
                query_texts=[query],
                n_results=n_results
            )

            # 格式化结果
            formatted = []
            if results and results["documents"]:
                for i, doc in enumerate(results["documents"][0]):
                    formatted.append({
                        "content": doc,
                        "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                        "distance": results["distances"][0][i] if results["distances"] else None,
                    })
            return formatted
        except Exception as e:
            print(f"搜索研报失败: {e}")
            return []

    # ==================== 新闻操作 ====================

    def add_news(self, news_id: str, content: str, metadata: Dict = None) -> bool:
        """添加新闻文档"""
        try:
            clean_metadata = self._clean_metadata(metadata)
            self.news_collection.upsert(
                ids=[news_id],
                documents=[content],
                metadatas=[clean_metadata]
            )
            return True
        except Exception as e:
            print(f"添加新闻失败: {e}")
            return False

    def search_news(self, query: str, n_results: int = 5) -> List[Dict]:
        """语义搜索新闻"""
        try:
            results = self.news_collection.query(
                query_texts=[query],
                n_results=n_results
            )

            formatted = []
            if results and results["documents"]:
                for i, doc in enumerate(results["documents"][0]):
                    formatted.append({
                        "content": doc,
                        "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                        "distance": results["distances"][0][i] if results["distances"] else None,
                    })
            return formatted
        except Exception as e:
            print(f"搜索新闻失败: {e}")
            return []

    # ==================== 财务数据操作 ====================

    def add_financial_data(self, data_id: str, content: str, metadata: Dict = None) -> bool:
        """添加财务数据"""
        try:
            clean_metadata = self._clean_metadata(metadata)
            self.financials_collection.upsert(
                ids=[data_id],
                documents=[content],
                metadatas=[clean_metadata]
            )
            return True
        except Exception as e:
            print(f"添加财务数据失败: {e}")
            return False

    def search_financials(self, query: str, n_results: int = 5) -> List[Dict]:
        """语义搜索财务数据"""
        try:
            results = self.financials_collection.query(
                query_texts=[query],
                n_results=n_results
            )

            formatted = []
            if results and results["documents"]:
                for i, doc in enumerate(results["documents"][0]):
                    formatted.append({
                        "content": doc,
                        "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                        "distance": results["distances"][0][i] if results["distances"] else None,
                    })
            return formatted
        except Exception as e:
            print(f"搜索财务数据失败: {e}")
            return []

    # ==================== 辅助方法 ====================

    def _clean_metadata(self, metadata: Dict = None) -> Dict:
        """清理 metadata，确保值是 ChromaDB 支持的类型"""
        if not metadata:
            return {}

        cleaned = {}
        for key, value in metadata.items():
            # ChromaDB 只支持 str, int, float, bool 类型的值
            if isinstance(value, (str, int, float, bool)):
                cleaned[key] = value
            elif value is None:
                cleaned[key] = ""
            else:
                cleaned[key] = str(value)
        return cleaned

    # ==================== 统计 ====================

    def get_stats(self) -> Dict[str, int]:
        """获取集合统计"""
        return {
            "reports": self.reports_collection.count(),
            "news": self.news_collection.count(),
            "financials": self.financials_collection.count(),
        }


# ==================== 单例模式 ====================

_vectordb_instance = None

def get_vectordb() -> VectorDatabase:
    """获取向量数据库单例"""
    global _vectordb_instance
    if _vectordb_instance is None:
        _vectordb_instance = VectorDatabase()
    return _vectordb_instance


# ==================== 测试 ====================

if __name__ == "__main__":
    print("=" * 50)
    print("测试 ChromaDB 向量数据库")
    print("=" * 50)

    try:
        db = get_vectordb()

        # 添加测试数据
        success = db.add_report(
            "report_001",
            "贵州茅台2024年第三季度财报显示，营收同比增长15%，净利润同比增长18%。",
            {"title": "贵州茅台Q3财报", "source": "东方财富", "date": "2024-10-30"}
        )
        print(f"添加研报: {'成功' if success else '失败'}")

        success = db.add_news(
            "news_001",
            "贵州茅台宣布向广西洪涝灾区捐赠1000万元，体现国企担当。",
            {"title": "贵州茅台捐赠", "source": "新浪财经", "date": "2024-07-08"}
        )
        print(f"添加新闻: {'成功' if success else '失败'}")

        # 语义搜索
        results = db.search_reports("茅台业绩")
        print(f"搜索研报: {len(results)} 条")
        for r in results:
            print(f"  - {r['content'][:50]}...")

        # 统计
        stats = db.get_stats()
        print(f"数据库统计: {stats}")

    except Exception as e:
        print(f"测试失败: {e}")
        print()
        print("提示：首次运行需要下载嵌入模型（约500MB）")
        print("如果网络有问题，可以先跳过向量数据库，使用 SQLite 数据库")
