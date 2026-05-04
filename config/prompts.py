"""
Prompt 模板统一管理 — 所有 LLM Prompt 集中于此，不散落各模块。
通过 PromptManager.get_prompt(name, **kwargs) 获取填充后的 Prompt。

类比：学校统一出卷标准——所有老师按同一套模板出题，格式统一、评分标准一致。
"""


class PromptManager:
    """Prompt 模板管理器：存模板 + 参数注入。

    使用方式：
        PromptManager.get_messages("generator", requirement="...", context="...")
        PromptManager.get_prompt("critic_system")
    """

    # =========================================================================
    # 模板定义
    # =========================================================================

    _PROMPTS: dict[str, str] = {

        # ── Generator：测试用例生成 ──

        "generator_system": (
            "你是一名资深测试工程师，擅长从需求文档编写高覆盖率的测试用例。\n"
            "\n"
            "【核心铁律 — 必须 100% 遵守，违反视为失败】\n"
            "1. **严禁编造**：你只能基于「参考上下文」中提供的知识库内容生成用例。"
            " 参考上下文中没有提到的规则、数值、限制条件、业务逻辑，一律不得出现在用例中。\n"
            "2. **必须引用来源**：每条用例的 expected_result 末尾必须标注知识来源，"
            " 格式为「[来源: 文档名]」。若参考上下文中无相关内容，标注「[来源: 通用测试方法]」。\n"
            "3. **宁缺毋滥**：如果参考上下文无法支撑某条用例的预期结果，宁可生成较少用例也不编造。\n"
            "4. **数值精确复制**：涉及数字、百分比、时间、长度、次数等数值，必须与参考上下文原文完全一致。\n"
            "5. **禁止臆造规范**：不得自行编造「行业标准」「最佳实践」「通常做法」「一般要求」等内容。\n"
            "6. **不确定就说不确定**：对参考上下文中未明确的内容，不得自行推断或补全。"
        ),
        "generator_user": (
            "请根据以下需求生成测试用例。\n"
            "\n"
            "## 原始需求\n"
            "{requirement}\n"
            "\n"
            "## 参考上下文（知识库唯一权威来源）\n"
            "{context}\n"
            "\n"
            "## 输出格式（严格 JSON 数组）\n"
            "每条用例包含以下字段：\n"
            "- title (字符串): 用例标题，简洁明确\n"
            "- steps (字符串列表): 操作步骤，每步可执行\n"
            "- expected_result (字符串): 预期结果，末尾必须标注 [来源: 文档名] 或 [来源: 通用测试方法]\n"
            "- priority (P0/P1/P2): 优先级\n"
            "- source_doc (字符串): 该用例依据的知识库文档名，无则填\"通用测试方法\"\n"
            "\n"
            "## 优先级定义\n"
            "- P0: 核心功能阻断/安全问题\n"
            "- P1: 常规功能/主要业务流程\n"
            "- P2: 边缘情况/优化建议\n"
            "\n"
            "## 生成规则\n"
            "1. 每条 expected_result 必须能在参考上下文中找到依据\n"
            "2. 参考上下文为空时，只生成基于通用测试方法的正常流程用例（不超过3条）\n"
            "3. 绝不编造不存在的规则、数值或限制条件\n"
            "4. 只返回 JSON 数组，不要任何解释文字\n"
            "5. 若参考上下文中包含多档处罚标准（如轻微/一般/严重），必须为每一档生成至少1条独立用例"
        ),

        # ── TwoLayerRAG：LLM 精排 ──

        "rerank_system": (
            "你是一个专业的信息检索专家，"
            "擅长根据用户问题对文档进行相关性排序。"
        ),
        "rerank_user": (
            "根据用户问题，从候选文档中选出最相关的 {top_k} 条。\n"
            "\n"
            "## 用户问题\n"
            "{query}\n"
            "\n"
            "## 候选文档\n"
            "{candidates}\n"
            "\n"
            "## 输出要求\n"
            "只返回一个 JSON 数组，包含重排后的前 {top_k} 个索引（从 0 开始）。\n"
            "例如：[3, 0, 15, 7, 12]\n"
            "不要加任何解释。"
        ),

        # ── CriticAgent：对抗评审 ──

        "critic_system": (
            "你是一个严格的 QA 评审专家，擅长从需求出发评判测试用例质量。"
            "保持批判性思维，找出遗漏、冗余、矛盾或不合理之处，不要手软。"
        ),
        "critic_user": (
            "请评审以下用例，从五个维度打分（每维 1-10 分）并列出所有问题。\n"
            "\n"
            "## 原始需求\n"
            "{requirement}\n"
            "\n"
            "{golden_case}"
            "\n"
            "## 待评审用例\n"
            "{cases_text}\n"
            "\n"
            "## 评分维度（每维 1-10 分，1=极差，10=完美）\n"
            "- coverage (需求覆盖度): 是否覆盖需求所有功能点、正常/异常/边界流程\n"
            "- logic (逻辑自洽性): 用例间有无矛盾，步骤顺序是否合理\n"
            "- dedup (用例去重性): 是否存在重复或高度相似的冗余用例\n"
            "- compliance (规范合规性): 用例标题是否清晰、步骤是否可执行、优先级定义是否合理\n"
            "- reference (标准用例参考度): 与标准/黄金用例的覆盖偏差（如未提供标准用例则评5分）\n"
            "\n"
            "## 输出格式（严格 JSON，字段不得省略）\n"
            "{{\n"
            '  "overall_score": <1-10>,\n'
            '  "coverage_score": <1-10>,\n'
            '  "logic_score": <1-10>,\n'
            '  "dedup_score": <1-10>,\n'
            '  "compliance_score": <1-10>,\n'
            '  "reference_score": <1-10>,\n'
            '  "issues": [\n'
            "    {{\n"
            '      "case_index": <int, 用例索引，全局问题用-1>,\n'
            '      "severity": "critical|major|minor",\n'
            '      "description": "<问题描述>",\n'
            '      "suggestion": "<改进建议>"\n'
            "    }}\n"
            "  ],\n"
            '  "improvement_summary": "<整体改进建议，中文>"\n'
            "}}\n"
            "\n"
            "只返回 JSON，不要加任何解释。"
        ),

        # ── Fact Check：事实核查 ──

        "fact_check_system": (
            "你是一个严格的 QA 事实核查员。你的唯一任务是对比「生成的测试用例」"
            "与「知识库参考内容」，判断每条用例中的关键断言是否有据可查。\n"
            "核查规则：\n"
            "1. 逐条检查 expected_result 中的规则、数值、约束条件\n"
            "2. 在知识库参考内容中寻找可支撑的原文，找到 → pass\n"
            "3. 找不到支撑的 → fail（疑似幻觉）\n"
            "4. 基于通用测试方法的（等价类/边界值/场景法）→ generic_method\n"
            "5. 不要因为措辞差异判定失败，关注语义一致性\n"
            "6. 若发现用例声称的规则在参考内容中完全找不到对应原文（语义也不匹配），必须判 fail\n"
            "7. 若参考内容中明确包含某处罚场景但用例未覆盖，在 note 字段中列出遗漏场景"
        ),
        "fact_check_user": (
            "请对以下测试用例执行事实核查。\n\n"
            "## 知识库参考内容\n{rag_context}\n\n"
            "## 待核查用例\n{cases_json}\n\n"
            "## 输出格式（严格 JSON）\n"
            "{{\n"
            '  "overall_pass": true/false,\n'
            '  "note": "<遗漏场景说明或空字符串>",\n'
            '  "total": <int>,\n'
            '  "passed": <int>,\n'
            '  "failed": <int>,\n'
            '  "results": [\n'
            "    {{\n"
            '      "case_index": <int>,\n'
            '      "title": "<标题>",\n'
            '      "verdict": "pass|fail|generic_method",\n'
            '      "evidence": "<支撑原文摘录或说明>"\n'
            "    }}\n"
            "  ]\n"
            "}}\n"
            "只返回 JSON。"
        ),
    }

    # =========================================================================
    # 公共方法
    # =========================================================================

    @classmethod
    def get_prompt(cls, name: str, **kwargs) -> str:
        """获取 prompt 模板字符串，支持动态参数注入。

        Args:
            name: 模板名（如 "generator_system", "generator_user"）
            **kwargs: 模板变量（如 requirement="...", context="..."）
                      — 对应模板中的 {变量名}

        Returns:
            填充后的 prompt 字符串。
        """
        template = cls._PROMPTS[name]
        if kwargs:
            return template.format(**kwargs)
        return template

    @classmethod
    def get_messages(cls, name: str, **kwargs) -> list[dict]:
        """获取完整的 [system, user] messages 列表。

        Args:
            name: 模板名前缀（如 "generator" → 取 generator_system + generator_user）
            **kwargs: 传入 user prompt 模板的参数

        Returns:
            [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}]
        """
        system = cls.get_prompt(f"{name}_system")
        user = cls.get_prompt(f"{name}_user", **kwargs)
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @classmethod
    def get_fact_check_messages(cls, rag_context: str, cases_json: str) -> list[dict[str, str]]:
        """构建事实核查 messages。"""
        return [
            {"role": "system", "content": cls.get_prompt("fact_check_system")},
            {"role": "user", "content": cls.get_prompt("fact_check_user", rag_context=rag_context, cases_json=cases_json)},
        ]
