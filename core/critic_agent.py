"""
对抗评审 Agent — 对测试用例进行多维度打分、挑刺、提改进建议。

类比：Generator 是出卷老师，Critic 是评审老师——
出卷后评审老师打分、圈错、写评语，驱动用例质量螺旋上升。

五维评分（每维 1-10）：
- 需求覆盖度（coverage）：是否覆盖所有功能点及正常/异常/边界流程
- 逻辑自洽性（logic）：用例间有无矛盾，步骤顺序是否合理
- 用例去重性（dedup）：是否存在重复或高度相似的冗余用例
- 规范合规性（compliance）：标题是否清晰、步骤可执行、优先级合理
- 标准用例参考度（reference）：与标准/黄金用例的覆盖偏差
"""

import json
import logging
import re
from typing import Any

from config.prompts import PromptManager
from config.settings import CRITIC_MAX_ATTEMPTS, CRITIC_TEMPERATURE
from core.llm_api import chat

logger = logging.getLogger(__name__)


class CriticAgent:
    """对抗评审 Agent：五维评分（1-10）+ 问题列表 + 改进建议。

    不依赖外部服务，直接调用 LLM 进行评审。
    解析失败自动重试，最终返回兜底报告保证上游不崩溃。
    """

    def __init__(self, max_attempts: int = CRITIC_MAX_ATTEMPTS) -> None:
        """初始化评审 Agent。

        Args:
            max_attempts: JSON 解析最大重试次数（默认 2）
        """
        self.max_attempts: int = max_attempts

    # ------------------------------------------------------------------
    # 核心方法
    # ------------------------------------------------------------------

    def review(
        self,
        test_cases: list[dict[str, Any]],
        requirement: str,
        golden_case: str = "",
    ) -> dict[str, Any]:
        """评审用例列表，返回五维度评分报告。

        Args:
            test_cases: 待评审用例列表
            requirement: 原始需求文本
            golden_case: 可选的标准/黄金用例，LLM 参考其评估覆盖偏差

        Returns:
            {
                overall_score, coverage_score, logic_score, dedup_score,
                compliance_score, reference_score,
                issues: [{case_index, severity, description, suggestion}],
                improvement_summary
            }
        """
        cases_text: str = self._format_cases(test_cases)
        messages: list[dict[str, str]] = self._build_messages(
            cases_text, requirement, golden_case
        )
        reply: str = chat(messages, temperature=CRITIC_TEMPERATURE)
        return self._parse_with_fallback(reply)

    # ------------------------------------------------------------------
    # 格式化 + Prompt
    # ------------------------------------------------------------------

    def _format_cases(self, cases: list[dict[str, Any]]) -> str:
        """将用例列表格式化为带编号的文本，方便 LLM 逐条引用。

        Args:
            cases: 用例列表

        Returns:
            格式化后的字符串，每条用例含标题/优先级/步骤/预期结果
        """
        if not cases:
            return "（无用例）"
        parts: list[str] = []
        for i, c in enumerate(cases):
            steps: str = (
                "\n".join(
                    f"    {j}. {s}"
                    for j, s in enumerate(c.get("steps", []), 1)
                )
                or "    （无步骤）"
            )
            parts.append(
                f"[用例{i}] 标题: {c.get('title', '无标题')} | "
                f"优先级: {c.get('priority', '?')}\n"
                f"  步骤:\n{steps}\n"
                f"  预期: {c.get('expected_result', '无')}"
            )
        return "\n\n".join(parts)

    def _build_messages(
        self,
        cases_text: str,
        requirement: str,
        golden_case: str = "",
    ) -> list[dict[str, str]]:
        """构建评审 prompt messages（从 PromptManager 获取模板并填充）。

        Args:
            cases_text: 格式化后的用例文本
            requirement: 原始需求文本
            golden_case: 可选的标准用例文本

        Returns:
            [{"role": "system", ...}, {"role": "user", ...}] 格式的 messages
        """
        golden_text: str = ""
        if golden_case.strip():
            golden_text = (
                "## 标准用例（仅供参考，评估覆盖偏差）\n"
                + golden_case.strip()
            )
        return PromptManager.get_messages(
            "critic",
            requirement=requirement,
            cases_text=cases_text,
            golden_case=golden_text,
        )

    # ------------------------------------------------------------------
    # 解析 + 兜底
    # ------------------------------------------------------------------

    def _parse_with_fallback(self, reply: str) -> dict[str, Any]:
        """解析 JSON 评审结果，失败重试，最终返回兜底报告。

        兜底策略保证上游 UI 不会因 LLM 格式异常而崩溃。

        Args:
            reply: LLM 原始回复文本

        Returns:
            评审报告字典（正常解析或兜底报告）
        """
        for attempt in range(self.max_attempts):
            try:
                return self._extract_json(reply)
            except (json.JSONDecodeError, ValueError) as exc:
                logger.warning(
                    "评审解析失败(%d/%d): %s",
                    attempt + 1,
                    self.max_attempts,
                    exc,
                )

        # 兜底策略：返回最小可用报告（五维全0），避免上游崩溃
        logger.error("评审解析全部失败，返回兜底报告")
        return {
            "overall_score": 0,
            "coverage_score": 0,
            "logic_score": 0,
            "dedup_score": 0,
            "compliance_score": 0,
            "reference_score": 0,
            "issues": [
                {
                    "case_index": -1,
                    "severity": "critical",
                    "description": "自动评审失败：LLM 返回格式无法解析",
                    "suggestion": f"请人工评审。原文: {reply[:200]}",
                }
            ],
            "improvement_summary": "评审流程异常，建议人工复查所有用例。",
        }

    def _extract_json(self, text: str) -> dict[str, Any]:
        """从 LLM 回复中提取 JSON 对象并解析。

        处理 ```json ... ``` 或 ``` ... ``` 包裹的代码块。

        Args:
            text: LLM 原始回复文本

        Returns:
            解析后的评审报告字典

        Raises:
            json.JSONDecodeError: JSON 解析失败
        """
        text = text.strip()
        m: re.Match[str] | None = re.search(
            r"```(?:json)?\s*([\s\S]*?)```", text
        )
        if m:
            text = m.group(1).strip()
        return json.loads(text)


# ---------------------------------------------------------------------------
# 自测：模拟用例故意埋坑，验证评审能力
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("=" * 50)
    print("CriticAgent 自测")
    print("=" * 50)

    # 构造 5 条用例，故意埋两个坑：
    # ① 缺少密码长度边界值独立用例（6位/20位的边界测试）
    # ② [2] 和 [4] 矛盾：一个说锁定后提示，一个说锁定后可继续尝试
    mock_cases: list[dict[str, Any]] = [
        {
            "title": "正确手机号和密码登录成功",
            "steps": [
                "打开登录页",
                "输入手机号13800138000",
                "输入密码abc12345",
                "点击登录",
            ],
            "expected_result": "登录成功跳转首页",
            "priority": "P1",
        },
        {
            "title": "手机号为空登录",
            "steps": [
                "打开登录页",
                "不输入手机号",
                "输入密码",
                "点击登录",
            ],
            "expected_result": "提示请输入手机号",
            "priority": "P1",
        },
        {
            "title": "密码错误锁定账号",
            "steps": [
                "打开登录页",
                "输入正确手机号",
                "连续5次输入错误密码",
                "点击登录",
            ],
            "expected_result": "提示账号已锁定15分钟后重试",
            "priority": "P0",
        },
        {
            "title": "未注册手机号登录",
            "steps": [
                "打开登录页",
                "输入未注册手机号",
                "输入密码",
                "点击登录",
            ],
            "expected_result": "提示该手机号未注册",
            "priority": "P1",
        },
        {
            "title": "账号锁定后仍可尝试登录",
            "steps": [
                "打开登录页",
                "输入被锁定手机号",
                "输入正确密码",
                "点击登录",
            ],
            "expected_result": "登录成功锁定自动解除",
            "priority": "P0",
        },
    ]
    requirement: str = (
        "用户登录功能需支持手机号和密码登录，密码6-20位，连续5次失败锁定15分钟"
    )

    # 标准用例（golden case），用于对比评审
    golden: str = (
        "标准用例：输入合法手机号(13800138000)与合规密码(abc12345)，"
        "点击登录，预期跳转到首页。若输入5位或21位密码，提示密码格式错误。"
    )

    critic: CriticAgent = CriticAgent()
    report: dict[str, Any] = critic.review(
        mock_cases, requirement, golden_case=golden
    )

    print(
        f"\n综合得分: {report['overall_score']}/10"
        f"  (覆盖:{report['coverage_score']} 逻辑:{report['logic_score']}"
        f" 去重:{report['dedup_score']} 规范:{report['compliance_score']}"
        f" 参考:{report['reference_score']})"
    )
    print(f"\n发现 {len(report['issues'])} 个问题:")
    for iss in report["issues"]:
        print(
            f"  [{iss['severity']}] 用例#{iss['case_index']}: "
            f"{iss['description'][:80]}"
        )
    print(f"\n改进建议: {report['improvement_summary'][:100]}")
    print("\n自测完成！")
