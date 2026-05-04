"""
LLM API 封装 — OpenAI 兼容接口 + 自动重试 + 单例缓存 + 流式输出。

类比：公司统一采购热线——所有人打同一个号码，接线员自动重拨、记录通话时长。
流式模式类比：传真机逐页接收——不用等全部打印完，收一页看一页。
"""

import logging
import time
from functools import lru_cache
from typing import Generator, Optional

import httpx
from openai import OpenAI

from config.settings import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MAX_RETRIES,
    LLM_MODEL,
    LLM_RETRY_DELAY,
    LLM_TIMEOUT,
    LLM_READ_TIMEOUT,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# internal helpers
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _client() -> OpenAI:
    """创建或返回缓存的 OpenAI 客户端（单例）。

    使用 lru_cache 缓存，避免每次调用重新初始化连接池。
    禁用 SDK 内部重试（由外层 chat() 自行管理）。
    用 httpx.Timeout 精细控制连接/读取超时。

    Returns:
        配置好的 OpenAI 客户端实例

    Raises:
        RuntimeError: LLM_API_KEY 未配置
    """
    if not LLM_API_KEY:
        raise RuntimeError(
            "LLM_API_KEY is not set. "
            "Copy .env.example to .env and fill in your credentials."
        )
    timeout = httpx.Timeout(
        connect=LLM_TIMEOUT,
        read=LLM_READ_TIMEOUT,
        write=LLM_TIMEOUT,
        pool=LLM_TIMEOUT,
    )
    logger.info(
        "LLM client initialized: base_url=%s model=%s timeout=connect:%ds/read:%ds",
        LLM_BASE_URL, LLM_MODEL, LLM_TIMEOUT, LLM_READ_TIMEOUT,
    )
    return OpenAI(
        api_key=LLM_API_KEY,
        base_url=LLM_BASE_URL,
        timeout=timeout,
        max_retries=0,  # 禁用 SDK 内部重试，由本模块 chat() 统一管理
    )


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def chat(messages: list[dict[str, str]], temperature: float = 0.1) -> str:
    """发送消息到 LLM 并返回助手回复文本。

    内置自动重试：失败时按 (attempt+1) × LLM_RETRY_DELAY 递增等待。
    SDK 内部重试已禁用，所有重试由本函数统一管理。

    Args:
        messages: OpenAI 格式的消息列表 [{"role": "...", "content": "..."}]
        temperature: 采样温度 (0.0–2.0)，默认 0.1 保证输出稳定

    Returns:
        助手回复的纯文本内容

    Raises:
        RuntimeError: 所有重试次数耗尽后抛出
    """
    client: OpenAI = _client()

    last_error: Optional[Exception] = None
    for attempt in range(1 + LLM_MAX_RETRIES):
        try:
            response = client.chat.completions.create(
                model=LLM_MODEL,
                messages=messages,
                temperature=temperature,
            )
            content: str = response.choices[0].message.content or ""
            logger.info(
                "chat: %d tokens used",
                response.usage.total_tokens if response.usage else 0,
            )
            return content
        except Exception as exc:
            last_error = exc
            if attempt < LLM_MAX_RETRIES:
                delay: float = LLM_RETRY_DELAY * (attempt + 1)
                logger.warning(
                    "LLM call failed (attempt %d/%d): %s. Retrying in %.1fs...",
                    attempt + 1, LLM_MAX_RETRIES + 1, exc, delay,
                )
                time.sleep(delay)

    raise RuntimeError(
        f"LLM call failed after {LLM_MAX_RETRIES + 1} attempts"
    ) from last_error


# ---------------------------------------------------------------------------
# 流式 API（逐块返回，大幅缩短用户感知等待时间）
# ---------------------------------------------------------------------------

def stream_chat(
    messages: list[dict[str, str]], temperature: float = 0.1
) -> Generator[str, None, None]:
    """流式调用 LLM，逐块 yield delta.content 非空文本。

    流式优势：
    - 用户可立即看到模型逐字生成，不用等完整响应返回
    - 对比非流式 chat()：DeepSeek V4 Pro 长 prompt 需 80-120s，
      流式模式下首字符 5-10s 即可到达，感知等待大幅缩短
    - 特别适合 UI 实时展示生成进度的场景

    超时与重试：
    - 复用 _client() 的 httpx.Timeout 配置（connect=60s, read=180s）
    - 复用 LLM_MAX_RETRIES 重试次数与 LLM_RETRY_DELAY 递增等待策略
    - 流式请求独立异常捕获，网络抖动时自动重试全量请求
    - max_retries=0 已在 _client() 中设置，SDK 内部不自动重试

    调用方式：
        for chunk_text in stream_chat(messages, temperature=0.1):
            print(chunk_text, end="", flush=True)

    Args:
        messages: OpenAI 格式的消息列表 [{"role": "...", "content": "..."}]
        temperature: 采样温度 (0.0–2.0)，默认 0.1 保证输出稳定

    Yields:
        每次 yield 一段 LLM 增量输出文本（delta.content 非空时）

    Raises:
        RuntimeError: 所有重试次数耗尽后抛出
    """
    client: OpenAI = _client()

    last_error: Optional[Exception] = None
    for attempt in range(1 + LLM_MAX_RETRIES):
        try:
            # 发起流式请求，SDK 返回一个可迭代的 Stream 对象
            stream = client.chat.completions.create(
                model=LLM_MODEL,
                messages=messages,
                temperature=temperature,
                stream=True,
            )
            # 逐块遍历流式响应，仅 yield 有实际文本内容的 delta
            for chunk in stream:
                delta = chunk.choices[0].delta if chunk.choices else None
                if delta and delta.content:
                    yield delta.content
            # 流式迭代正常结束，退出重试循环
            logger.info("stream_chat: 流式响应接收完成")
            return
        except Exception as exc:
            last_error = exc
            if attempt < LLM_MAX_RETRIES:
                delay: float = LLM_RETRY_DELAY * (attempt + 1)
                logger.warning(
                    "流式调用失败 (attempt %d/%d): %s. Retrying in %.1fs...",
                    attempt + 1, LLM_MAX_RETRIES + 1, exc, delay,
                )
                time.sleep(delay)

    raise RuntimeError(
        f"流式调用失败，已重试 {LLM_MAX_RETRIES + 1} 次"
    ) from last_error
