"""自然语言意图解析接口与 OpenAI 兼容大模型实现。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    RateLimitError,
)
from pydantic import ValidationError

from backend.nl2sql.models import MAX_QUESTION_LENGTH

from .contracts import ParseResult, ParsedIntentDraft
from .errors import IntentParseCode, IntentParseError
from .prompt import (
    INTENT_PARSER_PROMPT_VERSION,
    build_intent_parser_messages,
    build_intent_repair_messages,
)


@runtime_checkable
class IntentParser(Protocol):
    """SqlAgentService 依赖的稳定意图解析接口。"""

    def parse(self, question: str) -> ParseResult:
        """把一次自然语言问题解析成受约束草稿。"""

        ...


@dataclass(frozen=True, slots=True)
class LlmIntentParserConfig:
    """模型调用的服务端配置。"""

    model_name: str
    prompt_version: str = INTENT_PARSER_PROMPT_VERSION
    timeout_seconds: float = 30.0
    max_output_tokens: int = 1_500
    max_validation_retries: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.model_name, str) or not self.model_name.strip():
            raise ValueError("model_name must not be empty")
        if (
            not isinstance(self.prompt_version, str)
            or not self.prompt_version.strip()
        ):
            raise ValueError("prompt_version must not be empty")
        if self.prompt_version != INTENT_PARSER_PROMPT_VERSION:
            raise ValueError("prompt_version does not match the installed prompt")
        if (
            not isinstance(self.timeout_seconds, (int, float))
            or isinstance(self.timeout_seconds, bool)
            or self.timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be positive")
        if (
            not isinstance(self.max_output_tokens, int)
            or isinstance(self.max_output_tokens, bool)
            or self.max_output_tokens <= 0
        ):
            raise ValueError("max_output_tokens must be a positive integer")
        if (
            not isinstance(self.max_validation_retries, int)
            or isinstance(self.max_validation_retries, bool)
            or not 0 <= self.max_validation_retries <= 1
        ):
            raise ValueError("max_validation_retries must be 0 or 1")


class LlmIntentParser:
    """通过 OpenAI 兼容 Chat Completions 接口提取 ParsedIntentDraft。"""

    def __init__(self, *, client: Any, config: LlmIntentParserConfig) -> None:
        if not isinstance(config, LlmIntentParserConfig):
            raise TypeError("config must be an LlmIntentParserConfig")
        try:
            completion_create = client.chat.completions.create
        except AttributeError as error:
            raise TypeError(
                "client must provide chat.completions.create"
            ) from error
        if not callable(completion_create):
            raise TypeError("client chat completion endpoint must be callable")

        self._completion_create = completion_create
        self._config = config

    @property
    def config(self) -> LlmIntentParserConfig:
        return self._config

    def parse(self, question: str) -> ParseResult:
        normalized_question = self._validate_question(question)
        messages = build_intent_parser_messages(normalized_question)

        response = self._request_completion(messages)
        content = self._extract_content(response)
        try:
            draft = self._validate_model_output(content, normalized_question)
        except IntentParseError as error:
            if (
                error.code is not IntentParseCode.RESPONSE_INVALID
                or self._config.max_validation_retries == 0
            ):
                raise
            # 修复调用仍使用同一个系统约束和原始问题。原始模型输出只回送
            # 给同一上游，不进入日志、API 响应或异常消息。
            repair_messages = build_intent_repair_messages(messages, content)
            repaired_response = self._request_completion(repair_messages)
            repaired_content = self._extract_content(repaired_response)
            draft = self._validate_model_output(
                repaired_content,
                normalized_question,
            )
        return ParseResult(
            draft=draft,
            model_name=self._config.model_name,
            prompt_version=self._config.prompt_version,
        )

    def _request_completion(self, messages: tuple[dict[str, str], ...]) -> Any:
        """执行一次有限模型请求，并统一转换上游错误。"""

        try:
            return self._completion_create(
                model=self._config.model_name,
                messages=list(messages),
                temperature=0,
                max_tokens=self._config.max_output_tokens,
                response_format={"type": "json_object"},
                timeout=self._config.timeout_seconds,
            )
        except APITimeoutError:
            raise IntentParseError(
                IntentParseCode.UPSTREAM_TIMEOUT,
                "intent model request timed out",
                retryable=True,
            ) from None
        except (APIConnectionError, RateLimitError):
            raise IntentParseError(
                IntentParseCode.UPSTREAM_UNAVAILABLE,
                "intent model is temporarily unavailable",
                retryable=True,
            ) from None
        except APIStatusError as error:
            retryable = error.status_code >= 500
            code = (
                IntentParseCode.UPSTREAM_UNAVAILABLE
                if retryable
                else IntentParseCode.UPSTREAM_REJECTED
            )
            message = (
                "intent model is temporarily unavailable"
                if retryable
                else "intent model rejected the request"
            )
            raise IntentParseError(
                code,
                message,
                retryable=retryable,
            ) from None

    @staticmethod
    def _validate_question(question: str) -> str:
        if not isinstance(question, str):
            raise IntentParseError(
                IntentParseCode.INPUT_INVALID,
                "question must be a string",
            )
        normalized = question.strip()
        if not normalized:
            raise IntentParseError(
                IntentParseCode.INPUT_INVALID,
                "question must not be empty",
            )
        if len(normalized) > MAX_QUESTION_LENGTH:
            raise IntentParseError(
                IntentParseCode.INPUT_INVALID,
                "question is too long",
            )
        return normalized

    @staticmethod
    def _extract_content(response: Any) -> str:
        choices = getattr(response, "choices", None)
        if not choices:
            raise IntentParseError(
                IntentParseCode.RESPONSE_INVALID,
                "intent model returned no choices",
            )
        message = getattr(choices[0], "message", None)
        content = getattr(message, "content", None)
        if not isinstance(content, str) or not content.strip():
            raise IntentParseError(
                IntentParseCode.RESPONSE_INVALID,
                "intent model returned no JSON content",
            )
        return content

    @staticmethod
    def _validate_model_output(
        content: str,
        source_question: str,
    ) -> ParsedIntentDraft:
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            raise IntentParseError(
                IntentParseCode.RESPONSE_INVALID,
                "intent model returned invalid JSON",
            ) from None
        if not isinstance(payload, dict):
            raise IntentParseError(
                IntentParseCode.RESPONSE_INVALID,
                "intent model JSON must be an object",
            )

        # source_question 只能来自真实请求。即使模型回显被提示注入修改，也
        # 不会污染审计记录；其他额外字段仍由 Pydantic extra=forbid 拒绝。
        payload["source_question"] = source_question
        try:
            return ParsedIntentDraft.model_validate(payload)
        except ValidationError:
            raise IntentParseError(
                IntentParseCode.RESPONSE_INVALID,
                "intent model JSON does not match the required schema",
            ) from None
