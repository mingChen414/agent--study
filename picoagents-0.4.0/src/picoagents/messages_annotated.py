"""
核心消息类型：Agent 之间以及 Agent 与 LLM 之间通信的数据结构。

设计思路：
  - 仿照 OpenAI API 的消息格式（system/user/assistant/tool）
  - 所有消息都继承自 BaseMessage，保证统一接口
  - 使用 Pydantic 做数据验证和序列化
  - 所有消息默认不可变（frozen=True），防止意外修改

消息流转：
  UserMessage → Agent → AssistantMessage（可能带 ToolCallRequest）
  → ToolMessage（工具执行结果）→ Agent → AssistantMessage → ...
"""

# ============================================================
# 导入区
# ============================================================

from datetime import datetime  # 时间戳，用于记录消息创建时间
from typing import (
    Any,        # 任意类型，常用于 Dict 的 value 类型
    Dict,       # 字典类型
    List,       # 列表类型
    Literal,    # 【关键】字面量类型，只能取指定值（Python 3.8+）
    Optional,   # 可选类型，等价于 Union[X, None]
    Union,      # 联合类型，表示"可以是 A 也可以是 B"
    TYPE_CHECKING,  # 仅在类型检查时导入，运行时不导入（避免循环引用）
)

from pydantic import BaseModel, Field, model_validator
# BaseModel：Pydantic 数据模型基类，提供验证/序列化/反序列化
# Field：字段元数据，可设置默认值、描述、验证规则等
# model_validator：模型级验证器，在所有字段验证完后运行


# TYPE_CHECKING 技巧：
# Python 运行时 TYPE_CHECKING = False，所以 if 块内的代码不会执行
# 只有 mypy/pyright 等类型检查器会读取这些导入
# 目的：避免循环导入（Usage 可能在 types.py 中也引用了本模块的类）
if TYPE_CHECKING:
    from .types import Usage  # Usage 类型，用于记录 token 消耗


# ============================================================
# BaseMessage：所有消息的基类
# ============================================================

class BaseMessage(BaseModel):
    """所有消息类型的基类，定义了公共字段和方法。

    继承自 Pydantic 的 BaseModel，自动获得：
      - __init__() 自动类型转换和验证
      - .dict() / .json() 序列化
      - .copy() 复制
      - == 比较
    """

    # --- 字段定义 ---

    # content: str = Field(...)
    #   Field(...) 表示必填字段（没有默认值）
    #   Field(default=xxx) 才是有默认值的
    content: str = Field(..., description="消息内容")

    # source: 标识消息来源（哪个 Agent 发的、系统发的、用户发的）
    source: str = Field(
        ..., description="消息来源（Agent 名称、system、user 等）"
    )

    # timestamp: 默认使用 datetime.now() 创建当前时间
    # default_factory=datetime.now  注意：不是 default=datetime.now
    # 因为 default 会只在类定义时调用一次，而 default_factory 每次实例化时调用
    timestamp: datetime = Field(
        default_factory=datetime.now, description="消息创建时间"
    )

    # --- 类配置 ---

    class Config:
        # frozen = True：创建后不可修改（类似 dataclass(frozen=True)）
        # 好处：线程安全、可哈希、防止意外修改
        # 等价于 Pydantic v2 的 model_config = ConfigDict(frozen=True)
        frozen = True

    # --- 方法 ---

    def __str__(self) -> str:
        """用户友好的字符串表示，用于日志输出、调试显示。

        格式：[来源] HH:MM:SS | 内容
        例如：[Researcher] 14:30:05 | 我搜索了最新的论文...
        """
        time_str = self.timestamp.strftime("%H:%M:%S")  # 只显示时:分:秒
        return f"[{self.source}] {time_str} | {self.content}"

    def __repr__(self) -> str:
        """开发者友好的字符串表示，用于调试。

        区别：
          __str__  → print() 时调用，面向用户
          __repr__ → 交互式解释器、调试器中调用，面向开发者

        这里只显示 content 的前50个字符，避免长消息刷屏。
        """
        class_name = self.__class__.__name__  # 获取类名，如 "UserMessage"
        return (
            f"{class_name}(source='{self.source}', "
            f"content='{self.content[:50]}...', "  # [:50] 切片，取前50字符
            f"timestamp='{self.timestamp}')"
        )


# ============================================================
# SystemMessage：系统消息
# ============================================================

class SystemMessage(BaseMessage):
    """系统消息，定义 Agent 的角色和行为指令。

    对应 OpenAI API 中 role="system" 的消息。
    用途：
      - 定义 Agent 的身份（"你是一个数据分析专家"）
      - 设定行为约束（"回答时必须引用来源"）
      - 提供上下文背景
    """

    # Literal["system"]：字面量类型，这个字段只能是 "system" 字符串
    # 好处：类型检查器会报错如果你传了其他值
    # Python 语法：Literal 是 typing 模块提供的，3.8+ 可用
    role: Literal["system"] = Field(default="system", description="消息角色")


# ============================================================
# UserMessage：用户消息
# ============================================================

class UserMessage(BaseMessage):
    """用户消息，来自人类用户或外部系统。

    对应 OpenAI API 中 role="user" 的消息。
    """

    role: Literal["user"] = Field(default="user", description="消息角色")

    # Optional[str] = Field(default=None)
    #   Optional 等价于 Union[str, None]
    #   Field(default=None) 表示可选字段，不传则为 None
    name: Optional[str] = Field(default=None, description="可选的用户名")


# ============================================================
# ToolCallRequest：工具调用请求（独立的数据模型）
# ============================================================

class ToolCallRequest(BaseModel):
    """LLM 发出的工具调用请求。

    当 LLM 决定调用工具时，会生成这个对象。
    注意：这不是 BaseMessage 的子类，因为它不需要 content/timestamp 等字段。
    它是一个纯粹的数据容器。

    流程：
      1. LLM 返回 tool_calls（一个 ToolCallRequest 列表）
      2. Agent 框架解析并执行工具
      3. 执行结果包装成 ToolMessage 返回给 LLM
    """

    # 工具名称，如 "search"、"calculator"
    tool_name: str = Field(..., description="要调用的工具名称")

    # 工具参数，键值对形式
    # Dict[str, Any]：键是字符串，值是任意类型
    # 例如：{"query": "Python教程", "limit": 5}
    parameters: Dict[str, Any] = Field(..., description="工具调用参数")

    # 唯一标识符，用于关联后续的 ToolMessage
    # 格式通常是类似 "call_abc123" 的字符串
    call_id: str = Field(..., description="本次调用的唯一标识符")

    class Config:
        frozen = True  # 同样不可变


# ============================================================
# AssistantMessage：助手（Agent/LLM）消息
# ============================================================

class AssistantMessage(BaseMessage):
    """助手消息，LLM 的回复。

    对应 OpenAI API 中 role="assistant" 的消息。
    可能包含：
      - 纯文本回复
      - 工具调用请求（tool_calls）
      - 结构化输出（structured_content）
      - token 使用统计（usage）
    """

    role: Literal["assistant"] = Field(default="assistant", description="消息角色")

    # 工具调用列表：可能为 None（纯文本回复），也可能有多个调用
    # List[ToolCallRequest]：类型是 ToolCallRequest 的列表
    tool_calls: Optional[List[ToolCallRequest]] = Field(
        default=None, description="助手发起的工具调用"
    )

    # 结构化输出：当使用 output_format 参数时，LLM 会返回符合 schema 的数据
    # 例如：让 LLM 输出 {"score": 0.9, "label": "positive"}
    # BaseModel 是所有 Pydantic 模型的基类，这里表示任意 Pydantic 模型
    structured_content: Optional[BaseModel] = Field(
        default=None, description="使用 output_format 时的结构化数据"
    )

    # token 使用统计：记录这次 LLM 调用消耗了多少 token
    # 前向引用 "Usage" 字符串：因为 Usage 还没导入（在 TYPE_CHECKING 块中）
    # Python 允许用字符串形式写前向引用，运行时不会报错
    usage: Optional["Usage"] = Field(
        default=None, description="本次 LLM 调用的 token 消耗"
    )

    def __str__(self) -> str:
        """重写字符串表示，支持显示工具调用信息。

        重点学习：
          - 列表推导式（list comprehension）
          - 条件表达式（三元运算符）
          - 字符串方法 chain
        """
        time_str = self.timestamp.strftime("%H:%M:%S")

        if self.tool_calls:
            # 列表推导式：遍历每个 tool_call，格式化为 "工具名(参数1=值1, 参数2=值2)"
            # 第一层推导：for tc in self.tool_calls
            #   tc 是一个 ToolCallRequest 对象
            # 第二层推导：f'{k}={v}' for k, v in tc.parameters.items()
            #   .items() 返回 (key, value) 元组列表
            tool_info = ", ".join(
                [
                    f"{tc.tool_name}({', '.join(f'{k}={v}' for k, v in tc.parameters.items())})"
                    for tc in self.tool_calls
                ]
            )
            # 如果有文本内容，同时显示文本和工具调用
            if self.content and self.content.strip():
                # .strip() 去除首尾空白字符
                return (
                    f"[{self.source}] {time_str} | {self.content} [tools: {tool_info}]"
                )
            else:
                # 没有文本内容，只显示工具调用
                return f"[{self.source}] {time_str} | [calling tools: {tool_info}]"
        else:
            # 没有工具调用，普通文本消息
            return f"[{self.source}] {time_str} | {self.content}"


# ============================================================
# ToolMessage：工具执行结果
# ============================================================

class ToolMessage(BaseMessage):
    """工具执行结果消息。

    当 Agent 框架执行完工具后，将结果包装成此消息。
    LLM 会看到这个消息，然后决定下一步操作。

    流程位置：
      AssistantMessage(tool_calls=[...]) → 框架执行工具 → ToolMessage → LLM
    """

    role: Literal["tool"] = Field(default="tool", description="消息角色")

    # 关联哪个工具调用：与 ToolCallRequest.call_id 对应
    tool_call_id: str = Field(
        ..., description="对应的工具调用 ID"
    )

    # 工具名称：冗余存储，方便日志和调试
    tool_name: str = Field(..., description="执行的工具名称")

    # 执行是否成功
    success: bool = Field(..., description="工具是否执行成功")

    # 失败时的错误信息，成功时为 None
    error: Optional[str] = Field(default=None, description="失败时的错误信息")


# ============================================================
# MultiModalMessage：多模态消息
# ============================================================

class MultiModalMessage(BaseMessage):
    """多模态消息，支持文本、图片、音频、视频等。

    对应 OpenAI API 中的多模态内容格式。
    支持两种数据提供方式：
      1. data：直接提供二进制数据或 base64 字符串
      2. media_url：提供媒体 URL（如图片链接）
    两者必须二选一，不能同时提供也不能都不提供。

    关键学习点：
      - @model_validator：Pydantic 的模型级验证器
      - Union[bytes, str]：字段可以是 bytes 或 str 类型
      - default_factory=dict：每次实例化都创建新的空字典（避免共享）
    """

    # role 不是固定值，可以是 user 或 assistant（两种角色都可能发多模态消息）
    role: Literal["user", "assistant"] = Field(..., description="消息角色")

    # MIME 类型：标识内容格式
    # 例如："image/jpeg"、"audio/wav"、"video/mp4"、"text/plain"
    mime_type: str = Field(
        ...,
        description="内容的 MIME 类型（如 'image/jpeg'、'audio/wav'）",
    )

    # 数据内容：可以是原始字节或 base64 编码的字符串
    # Union[bytes, str]：Python 的联合类型语法
    # Python 3.10+ 可以用 bytes | str 代替 Union[bytes, str]
    data: Optional[Union[bytes, str]] = Field(
        None, description="二进制数据或 base64 字符串"
    )

    # 媒体 URL：当数据来自网络时使用
    media_url: Optional[str] = Field(
        None, description="媒体内容的 URL（当不提供 data 时使用）"
    )

    # 额外元数据：存储图片尺寸、音频时长等附加信息
    # default_factory=dict 确保每个实例有独立的字典
    metadata: Dict[str, Any] = Field(
        default_factory=dict, description="额外的内容元数据"
    )

    @model_validator(mode="after")
    def validate_media_data(self):
        """模型级验证器：确保 data 和 media_url 二选一。

        @model_validator 装饰器：
          - mode="after"：在所有字段验证完成后运行
          - mode="before"：在字段验证前运行（可以修改输入数据）
          - 这里用 "after"，因为我们需要检查字段值

        验证逻辑：
          - 都没提供 → 报错
          - 都提供了 → 报错
          - 只提供一个 → 正常
        """
        if self.data is None and self.media_url is None:
            raise ValueError("必须提供 'data' 或 'media_url' 其中之一")

        if self.data is not None and self.media_url is not None:
            raise ValueError("只能提供 'data' 或 'media_url' 中的一个")

        return self  # 验证器必须返回 self（或修改后的实例）

    # --- 类型判断辅助方法 ---

    def is_text(self) -> bool:
        """判断是否为文本消息。

        MIME 类型以 "text/" 开头就是文本，如 "text/plain"、"text/html"
        str.startswith() 是字符串方法，检查是否以指定前缀开头
        """
        return self.mime_type.startswith("text/")

    def is_image(self) -> bool:
        """判断是否为图片消息。"""
        return self.mime_type.startswith("image/")

    def is_audio(self) -> bool:
        """判断是否为音频消息。"""
        return self.mime_type.startswith("audio/")

    def is_video(self) -> bool:
        """判断是否为视频消息。"""
        return self.mime_type.startswith("video/")

    def to_base64(self) -> Optional[str]:
        """将数据转换为 base64 字符串。

        base64 编码用途：
          - 将二进制数据（图片、音频）转为文本，方便在 JSON 中传输
          - OpenAI API 要求图片数据以 base64 格式发送

        返回值：
          - 如果 data 是 str（已是 base64），直接返回
          - 如果 data 是 bytes，编码为 base64 字符串
          - 如果 data 是 None，返回 None
        """
        if self.data is None:
            return None

        # isinstance() 检查类型
        if isinstance(self.data, str):
            # 假设已经是 base64 编码的字符串
            return self.data

        # bytes 类型需要编码
        # base64.b64encode() 返回 bytes，需要 .decode("utf-8") 转为字符串
        import base64
        return base64.b64encode(self.data).decode("utf-8")


# ============================================================
# 消息联合类型
# ============================================================

# Message 是所有消息类型的联合类型
# 用途：
#   1. 类型注解：def process(msg: Message) -> str:
#   2. 类型检查器会验证 msg 只能是这五种类型之一
#   3. 运行时只是一个类型别名，没有实际作用
#
# Python 语法：
#   Union[A, B, C] 等价于 A | B | C（Python 3.10+）
#   作为类型别名，可以直接用 Message 替代冗长的 Union 定义
Message = Union[
    SystemMessage, UserMessage, AssistantMessage, ToolMessage, MultiModalMessage
]


# ============================================================
# 知识点总结
# ============================================================
#
# 1. Pydantic BaseModel 核心用法：
#    - 字段定义：field_name: type = Field(default, description)
#    - 必填字段：Field(...) 或不设 default
#    - 可选字段：Optional[type] = Field(default=None)
#    - 不可变模型：class Config: frozen = True
#
# 2. Python 类型注解：
#    - Literal["value"]：限定只能取特定值
#    - Optional[X] = Union[X, None]
#    - Union[A, B]：A 或 B
#    - List[X]：X 的列表
#    - Dict[K, V]：K-V 字典
#    - TYPE_CHECKING + 字符串前向引用：避免循环导入
#
# 3. Pydantic 验证器：
#    - @field_validator：字段级验证
#    - @model_validator(mode="after")：模型级验证
#    - 验证器必须返回 self 或修改后的实例
#
# 4. 设计模式：
#    - 继承复用：所有消息共享 BaseMessage 的字段和方法
#    - Literal 类型区分消息角色：类型安全
#    - 不可变模型：线程安全、防意外修改
#    - 消息联合类型：统一类型注解
# ============================================================
