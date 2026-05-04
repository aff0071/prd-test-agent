# LLM 统一调用接口学习笔记

> **所属项目**：prd-test-agent（AI驱动的测试用例自动生成工具）
> **模块定位**：LLM统一调用接口，屏蔽多厂商API差异
> **简历价值**：体现API封装设计、容错重试机制、配置管理工程化能力

---

## 1. 背景：OpenAI 兼容 API 生态

### 1.1 为什么不用各家的原生 SDK

DeepSeek 有 `deepseek-sdk`，OpenAI 有 `openai`，智谱有 `zhipuai`，月之暗面有 `moonshot`……如果每家都装原生 SDK，代码中会充斥大量 `if provider == "deepseek": ... elif provider == "openai": ...` 的分支判断。

### 1.2 OpenAI API 格式已成为事实标准

几乎所有国产大模型提供商都兼容 OpenAI 的 HTTP API 格式：

```
POST /v1/chat/completions
Authorization: Bearer <API_KEY>
Content-Type: application/json

{
  "model": "deepseek-chat",
  "messages": [
    {"role": "system", "content": "You are helpful."},
    {"role": "user", "content": "Hello"}
  ],
  "temperature": 0.1
}
```

这意味着**换模型 = 换 `base_url` + `model`，不换代码**。

| 提供商 | base_url | 备注 |
|--------|----------|------|
| OpenAI | `https://api.openai.com/v1` | 原生 |
| DeepSeek | `https://api.deepseek.com` | 兼容 OpenAI 格式 |
| vLLM（本地） | `http://localhost:8000/v1` | 自部署开源模型 |
| Ollama | `http://localhost:11434/v1` | 本地运行 |

### 1.3 openai 官方 SDK 天然支持多提供商

```python
from openai import OpenAI

# 切换提供商只需改两行
client = OpenAI(
    api_key="sk-xxx",
    base_url="https://api.deepseek.com",  # ← 换这里
)
```

`openai` Python SDK（v1.0+）本质上是一个 HTTP 客户端，它只是按 OpenAI 格式序列化请求、发 HTTP POST、反序列化响应。**用 `openai` SDK 访问 DeepSeek，和用它访问 OpenAI，对 SDK 来说没有区别。**

---

## 2. .env 配置模式

### 2.1 为什么用 .env

- **密钥不进代码**：`api_key` 写在 `.env` 里，`.env` 添加到 `.gitignore`，不会被提交到 Git
- **环境区分**：开发 / 测试 / 生产可以用不同的 `.env` 文件，不需要改代码
- **团队协作**：`.env.example` 提供模板，新人 clone 后 `cp .env.example .env` 填入自己的 key 即可

### 2.2 .env.example 模板

```bash
# DeepSeek (default)
LLM_API_KEY=sk-your-deepseek-key
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat

# OpenAI
# LLM_API_KEY=sk-your-openai-key
# LLM_BASE_URL=https://api.openai.com/v1
# LLM_MODEL=gpt-4o
```

### 2.3 读取逻辑

```python
from dotenv import load_dotenv

def _env() -> dict[str, str]:
    load_dotenv()                              # 自动搜索并加载 .env
    return {
        "api_key": os.getenv("LLM_API_KEY", ""),
        "base_url": os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
        "model":    os.getenv("LLM_MODEL", "gpt-4o"),
    }
```

`load_dotenv()` 按以下顺序搜索 `.env` 文件：当前工作目录 → 父目录 → 用户主目录。如果找不到，静默跳过（使用 `os.getenv` 的默认值）。

---

## 3. 客户端单例：`@lru_cache`

### 3.1 问题

如果每次调用 `chat()` 都重新 `OpenAI(api_key=..., base_url=...)`，会产生不必要的对象创建和连接开销。更重要的是，每次创建时 `load_dotenv()` 会重新读文件。

### 3.2 解法：缓存函数结果

```python
from functools import lru_cache

@lru_cache(maxsize=1)
def _client() -> OpenAI:
    cfg = _env()
    return OpenAI(api_key=cfg["api_key"], base_url=cfg["base_url"])
```

`@lru_cache(maxsize=1)` 的效果：
- 第一次调用 `_client()` → 创建 OpenAI 实例，缓存
- 后续调用 `_client()` → 直接返回缓存的实例
- `maxsize=1` 表示只缓存最近一个结果（这里只需要一个 client）

**注意**：`lru_cache` 意味着 client 只在进程生命周期内创建一次。如果 `.env` 在运行时被修改，需要重启进程才能生效。对于原型/内部工具场景，这是一个合理的取舍。

---

## 4. 重试机制

### 4.1 为什么需要重试

大模型 API 的常见瞬态故障：

| 错误类型 | 原因 | 重试能解决？ |
|----------|------|------------|
| 429 Rate Limit | 并发超限 | 是（等待后重试） |
| 502/503 Bad Gateway | 服务端临时过载 | 是 |
| Connection Reset | 网络抖动 | 是 |
| 401 Unauthorized | API Key 错误 | **否**（不应重试） |

### 4.2 实现

```python
_MAX_RETRIES = 2        # 额外重试次数（总共 3 次尝试）
_RETRY_DELAY = 1.0      # 基础延迟（秒）

for attempt in range(1 + _MAX_RETRIES):      # attempt = 0, 1, 2
    try:
        response = client.chat.completions.create(...)
        return response.choices[0].message.content
    except Exception as exc:
        if attempt < _MAX_RETRIES:            # 还可以重试
            delay = _RETRY_DELAY * (attempt + 1)  # 1s, 2s
            logger.warning("LLM call failed: %s. Retrying in %.1fs...", exc, delay)
            time.sleep(delay)
        else:
            raise RuntimeError("LLM call failed after 3 attempts") from exc
```

**退避策略**：`delay = 1.0 * (attempt + 1)` → 第 1 次重试等 1s，第 2 次等 2s。这是一种线性退避，对于原型场景足够，生产环境可换指数退避 `2 ** attempt`。

### 4.3 为什么不区分错误类型

当前实现对所有异常一视同仁（都重试）。更精细的做法是：

```python
# 未来可选优化
from openai import RateLimitError, APITimeoutError, APIConnectionError

try:
    ...
except (RateLimitError, APITimeoutError, APIConnectionError):
    # 只对可恢复错误重试
except openai.AuthenticationError:
    raise  # 401 不重试，直接报
```

当前选择"全重试"是为了**简单**：原型阶段的重试范围宽泛一些不会造成损失（最多浪费 3s），但漏掉一个可恢复的错误会让用户体验更差。

---

## 5. 设计思路

### 5.1 极简公开 API

```python
# 整个模块只有一个公开函数
from core.llm_api import chat

reply = chat([
    {"role": "system", "content": "You are a helpful assistant."},
    {"role": "user", "content": "What is RAG?"},
], temperature=0.1)
```

调用方不需要：
- 知道用的是 DeepSeek 还是 OpenAI（由 `.env` 决定）
- 管理 client 生命周期（内部 `@lru_cache` 自动缓存）
- 处理重试（内部自动重试 2 次）
- 手动设置 `model` 参数（从 `.env` 读取）

### 5.2 职责分离

```
.env  ←  配置源        （环境变量 / 文件）
  ↓
_env()  ←  配置读取器   （load_dotenv + os.getenv + 默认值）
  ↓
_client()  ←  客户端工厂 （@lru_cache 单例）
  ↓
chat()  ←  业务接口     （调用 + 重试 + 日志 + 异常转换）
```

每层只做一件事，修改配置逻辑不影响业务接口，修改重试策略不影响客户端创建。

### 5.3 与现有模块的关系

```
app.py  ──→  core/llm_api.py    # LLM 调用
         ──→  core/rag_basic.py  # 检索
              └── core/parser.py # 文档解析
```

`llm_api` 是最独立的模块——不依赖 `parser` 或 `rag_basic`，可以被任何需要 LLM 调用的上层代码使用。

---

### 面试三问三答

**Q1："为什么用 OpenAI SDK 去调 DeepSeek？"**

> DeepSeek（以及其他国产厂商）的 API 兼容 OpenAI 的 HTTP 格式。`openai` SDK 本质上是一个序列化请求 + 发 HTTP POST + 反序列化响应的客户端——它对后端是谁不关心，只要 URL 对了、格式对了，就能工作。这样切换模型只需要改 `.env` 里的 `LLM_BASE_URL` 和 `LLM_MODEL`，一行代码不用动。

**Q2："为什么缓存 client 而不每次都创建新的？"**

> OpenAI 的 client 对象内部维护了 HTTP 连接池，重复创建会造成不必要的 TLS 握手和连接开销。用 `@lru_cache` 确保整个进程生命周期内只有一个 client 实例，既节省资源，也避免了每次调用都重新 `load_dotenv()` 读文件。对于原型工具，这是一个零成本的优化。

**Q3："重试策略为什么不区分 401 和 429？"**

> 当前选择了"宽重试"策略以保持代码简单——对原型阶段来说，多一次无谓重试最多浪费几秒，但漏掉一个可恢复的错误会让用户困惑。生产环境应该细化：`RateLimitError` 和 `APITimeoutError` 可以重试，`AuthenticationError`（401）直接抛。代码结构已经支持这个扩展——只需在 `except` 分支加上类型判断。

---

## 关键要点

1. **OpenAI API 格式是行业标准**：一次封装，换模型只改 `.env`，不改代码
2. **`.env` 配置分离**：密钥不进代码，`.env.example` 提供团队协作模板
3. **`@lru_cache` 单例 client**：避免重复初始化，零成本优化
4. **3 次尝试 + 线性退避**：对 API 限流和网络抖动自动恢复
5. **极简公开 API**：整个模块一个 `chat()` 函数，调用方无需了解底层细节

---

## 项目踩坑与复盘

### 踩坑1：从本地_env()迁移到config/settings的导入问题

重构时将`_env()`函数删除、配置统一迁移到`config/settings.py`后，`llm_api.py`的`@lru_cache`装饰的`_client()`函数需要改为从settings导入变量。最初遗漏了`LLM_TIMEOUT`和`LLM_READ_TIMEOUT`两个变量，导致`chat()`中使用的超时参数为None。

**解决：** 逐行对比旧`_env()`返回值和settings.py导出的变量列表，确保所有配置项一一对应。加了类型转换`int()/float()`以防止`os.getenv`返回字符串导致的运行时类型错误。

---

## 简历可复用亮点

| 序号 | 亮点（可直接写入简历） |
|------|----------------------|
| 1 | 封装OpenAI兼容格式的统一LLM调用接口，一套代码适配DeepSeek/OpenAI/本地vLLM |
| 2 | 实现@lru_cache单例客户端管理+2次自动重试+线性退避，保障API调用可靠性 |
| 3 | 设计配置三级优先级体系（环境变量>.env>默认值），参数可无代码调整 |

**技术栈标签：** `OpenAI SDK` · `python-dotenv` · `多提供商兼容` · `@lru_cache` · `自动重试` · `配置管理`

