"""
全局配置中心 — 所有固定参数、超参、模型名统一从这里读取。
优先级：环境变量 > 此处默认值。启动时加载 .env。
"""

import os

from dotenv import load_dotenv

load_dotenv()

# ==========================================================================
# LLM 配置
# ==========================================================================

LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-v4-pro")
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "2"))
LLM_RETRY_DELAY = float(os.getenv("LLM_RETRY_DELAY", "1.0"))
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT", "60"))
LLM_READ_TIMEOUT = int(os.getenv("LLM_READ_TIMEOUT", "180"))

# ==========================================================================
# Embedding 配置
# ==========================================================================

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2")

# ==========================================================================
# RAG 配置
# ==========================================================================

RAG_CHUNK_SIZE = int(os.getenv("RAG_CHUNK_SIZE", "500"))
RAG_CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP", "50"))
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "15"))
RAG_COARSE_K = int(os.getenv("RAG_COARSE_K", "20"))
RAG_COLLECTION_NAME = os.getenv("RAG_COLLECTION_NAME", "documents")

# ==========================================================================
# Generation 配置
# ==========================================================================

GENERATOR_TEMPERATURE = float(os.getenv("GENERATOR_TEMPERATURE", "0.1"))

# ==========================================================================
# Rerank 配置
# ==========================================================================

RERANK_TEMPERATURE = float(os.getenv("RERANK_TEMPERATURE", "0.0"))

# ==========================================================================
# Critic 配置
# ==========================================================================

CRITIC_TEMPERATURE = float(os.getenv("CRITIC_TEMPERATURE", "0.1"))
CRITIC_MAX_ATTEMPTS = int(os.getenv("CRITIC_MAX_ATTEMPTS", "2"))
RAG_DECOMPOSE_MIN_CHARS = int(os.getenv("RAG_DECOMPOSE_MIN_CHARS", "80"))
