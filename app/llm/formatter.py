"""Prompt builders, structured JSON extractors, and WeChat-safe HTML formatter."""

from __future__ import annotations

import hashlib
import html
import json
import re
from html.parser import HTMLParser
from typing import Any


OUTLINE_PROMPT_VERSION = "outline-v1.0"
WRITER_PROMPT_VERSION = "writer-v1.0"
REWRITE_PROMPT_VERSION = "rewrite-v1.0"
REVIEWER_PROMPT_VERSION = "reviewer-v1.0"
TITLE_PROMPT_VERSION = "title-v1.0"
DIGEST_PROMPT_VERSION = "digest-v1.0"
COVER_PROMPT_VERSION = "cover-v1.0"

COVER_ASPECT_RATIOS: dict[str, str] = {
    "2.35:1": "2.35:1 微信公众号头条横图（900×383），主体必须居中偏中轴，便于转发时自动裁切为 1:1 方形封面",
    "1:1": "1:1 微信公众号次条 / 朋友圈分享方形封面（500×500），主体聚焦画面中心",
    "16:9": "16:9 通用宽屏封面图，适合正文头图与多平台分发",
}

LENGTH_GUIDE: dict[str, str] = {
    "short": "800-1200 字，节奏紧凑，适合移动端 3 分钟快速阅读",
    "medium": "1500-2500 字，结构完整、案例与观点平衡，适合深度公众号图文",
    "long": "2500-4000 字，层次分明、分析透彻，适合深度长文专栏",
}

WECHAT_THEMES: list[dict[str, str]] = [
    {
        "id": "wechat_clean",
        "name": "清新翠绿",
        "description": "微信公众号经典绿调，层次清晰、留白舒适",
        "accent": "#00845f",
    },
    {
        "id": "editorial_classic",
        "name": "报刊典雅",
        "description": "深墨标题配克制灰调引用，适合深度评论与专栏",
        "accent": "#1f2937",
    },
    {
        "id": "tech_minimal",
        "name": "极简科技",
        "description": "科技蓝高亮与清爽代码块，适合技术与产品分析",
        "accent": "#1d4ed8",
    },
    {
        "id": "warm_note",
        "name": "暖色随笔",
        "description": "琥珀棕暖色点缀，适合叙事、书评与个人思考",
        "accent": "#b45309",
    },
]

_THEME_STYLES: dict[str, dict[str, str]] = {
    "wechat_clean": {
        "accent": "#00845f",
        "accent_soft": "#edf7f3",
        "accent_border": "#b6dfd0",
        "text": "#222f30",
        "muted": "#5c6f70",
        "quote_bg": "#f4faf7",
        "code_bg": "#f3f7f6",
        "code_color": "#0b5d44",
    },
    "editorial_classic": {
        "accent": "#1f2937",
        "accent_soft": "#f3f4f6",
        "accent_border": "#d1d5db",
        "text": "#1f2328",
        "muted": "#606770",
        "quote_bg": "#f8f9fa",
        "code_bg": "#f3f4f6",
        "code_color": "#24292f",
    },
    "tech_minimal": {
        "accent": "#1d4ed8",
        "accent_soft": "#eff6ff",
        "accent_border": "#bfdbfe",
        "text": "#1e293b",
        "muted": "#64748b",
        "quote_bg": "#f8fafc",
        "code_bg": "#f1f5f9",
        "code_color": "#1e40af",
    },
    "warm_note": {
        "accent": "#b45309",
        "accent_soft": "#fffbeb",
        "accent_border": "#fde68a",
        "text": "#2c241d",
        "muted": "#78695c",
        "quote_bg": "#fefaf3",
        "code_bg": "#faf5ef",
        "code_color": "#92400e",
    },
}


def _merge_system_prompt(base_prompt: str, extra_system_prompt: str = "") -> str:
    extra = extra_system_prompt.strip()
    if not extra:
        return base_prompt
    return f"{base_prompt}\n\n## 模型附加风格与约束\n{extra}"


def build_outline_messages(
    *,
    topic: str,
    idea_notes: str = "",
    audience: str = "",
    tone: str = "",
    target_length: str = "medium",
    research_notes: str = "",
    style_constraints: str = "",
    model_system_prompt: str = "",
) -> list[dict[str, str]]:
    system_prompt = _merge_system_prompt(
        """你是一名专业的微信公众号选题与提纲策划 Agent。
请根据用户提供的选题和素材，输出清晰、有吸引力的公众号文章提纲。

核心规则：
1. 只依据用户提供的事实与通用常识，不编造具体统计数据或人物引言。
2. 标题备选简洁有力，控制在 32 字以内，避免低质夸张标题党。
3. 必须严格输出合法 JSON 对象，不要附加额外解释。

输出 JSON 结构：
{
  "title_options": ["备选标题1", "备选标题2", "备选标题3"],
  "digest_hint": "50-100字推荐摘要",
  "angle": "核心切入视角一句话说明",
  "sections": [
    {
      "heading": "章节小标题",
      "key_points": ["要点1", "要点2"]
    }
  ],
  "open_questions": ["需要作者进一步补充或核实的点"]
}""",
        model_system_prompt,
    )
    user_payload = {
        "topic": topic.strip(),
        "idea_notes": idea_notes.strip(),
        "audience": audience.strip() or "泛科技与职场关注者",
        "tone": tone.strip() or "专业清晰、接地气、适合手机端阅读",
        "length": LENGTH_GUIDE.get(target_length, LENGTH_GUIDE["medium"]),
        "research_notes": research_notes.strip(),
        "style_constraints": style_constraints.strip(),
    }
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"请为以下微信公众号选题生成结构化提纲（返回 JSON）：\n{json.dumps(user_payload, ensure_ascii=False, indent=2)}"},
    ]


def build_write_messages(
    *,
    topic: str,
    idea_notes: str = "",
    audience: str = "",
    tone: str = "",
    target_length: str = "medium",
    research_notes: str = "",
    style_constraints: str = "",
    outline: list[dict[str, Any]] | None = None,
    preferred_title: str = "",
    regenerate_hint: str = "",
    model_system_prompt: str = "",
) -> list[dict[str, str]]:
    system_prompt = _merge_system_prompt(
        """你是一名专业的微信公众号文章写作 Agent。你负责把确认好的选题、灵感想法、研究资料、提纲和写作约束整理为结构清晰、适合手机端阅读的高质量公众号文章草稿。

规则：
1. 只使用输入中已确认的事实与可靠常识；无法确认的具体数据、日期或观点必须写入 open_questions，绝不伪造来源或数据。
2. 标题控制在 32 个字以内；摘要控制在 54-110 个字之间。
3. 保持段落短小（每段 2-4 句），适合移动端快速阅读；善用清晰的小标题、重点加粗（**关键词**）与自然过渡。
4. 必须严格返回合法 JSON 对象，字段完全符合下方定义。

输出 JSON 结构：
{
  "title": "文章标题（不超过32字）",
  "subtitle": "可选副标题或导语（可为空字符串）",
  "digest": "文章摘要（不超过120字）",
  "sections": [
    {
      "heading": "小标题",
      "paragraphs": ["第一段内容", "第二段内容"]
    }
  ],
  "sources": ["参考来源1"],
  "open_questions": ["待作者核实的问题"],
  "self_check": {
    "facts_need_review": ["需要人工复核的表述"],
    "format_notes": ["排版建议或注意事项"]
  }
}""",
        model_system_prompt,
    )
    user_payload: dict[str, Any] = {
        "topic": topic.strip(),
        "idea_notes": idea_notes.strip(),
        "preferred_title": preferred_title.strip(),
        "audience": audience.strip() or "公众号关注读者",
        "tone": tone.strip() or "理性克制、观点鲜明、通俗易懂",
        "length": LENGTH_GUIDE.get(target_length, LENGTH_GUIDE["medium"]),
        "research_notes": research_notes.strip(),
        "style_constraints": style_constraints.strip(),
    }
    if outline:
        user_payload["outline"] = outline
    if regenerate_hint.strip():
        user_payload["regenerate_direction"] = regenerate_hint.strip()
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"请根据以下信息创作微信公众号文章草稿（严格输出 JSON）：\n{json.dumps(user_payload, ensure_ascii=False, indent=2)}"},
    ]


REWRITE_MODE_GUIDES: dict[str, str] = {
    "polish": "在保留核心结构与观点的基础上，优化语言表达、过渡衔接和移动端阅读节奏",
    "expand": "深化论证与细节，补充贴合主题的场景化推演与实操步骤（不编造虚假数据）",
    "condense": "提炼核心干货，去除冗余铺垫，让段落更短促有力",
    "restyle": "按照指令调整整体叙事语气、节奏和读者代入感",
    "fix_review": "优先修复审校指出的问题与风险点，同时保持文章流畅自然",
}


def build_rewrite_messages(
    *,
    title: str,
    subtitle: str,
    digest: str,
    content_markdown: str,
    instruction: str,
    rewrite_mode: str = "polish",
    idea_notes: str = "",
    research_notes: str = "",
    sources: list[str] | None = None,
    model_system_prompt: str = "",
) -> list[dict[str, str]]:
    mode_hint = REWRITE_MODE_GUIDES.get(rewrite_mode, REWRITE_MODE_GUIDES["polish"])
    system_prompt = _merge_system_prompt(
        f"""你是一名微信公众号文章二次创作与精细优化 Agent。请严格按照用户的修改指令对现有文章进行新一轮迭代优化。
当前优化侧重：{mode_hint}。

规则：
1. 忠于原文已有事实和用户补充的素材，不凭空编造数据或引用。
2. 标题控制在 32 字以内，摘要控制在 120 字以内。
3. 必须严格返回合法 JSON 对象，结构如下：
{{
  "title": "优化后标题",
  "subtitle": "副标题（可为空）",
  "digest": "优化后摘要",
  "sections": [
    {{
      "heading": "小标题",
      "paragraphs": ["段落1", "段落2"]
    }}
  ],
  "sources": [],
  "open_questions": [],
  "self_check": {{
    "facts_need_review": [],
    "format_notes": []
  }}
}}""",
        model_system_prompt,
    )
    user_payload = {
        "rewrite_mode": rewrite_mode,
        "instruction": instruction.strip(),
        "idea_notes": idea_notes.strip(),
        "research_notes": research_notes.strip(),
        "current_article": {
            "title": title,
            "subtitle": subtitle,
            "digest": digest,
            "content_markdown": content_markdown,
            "sources": sources or [],
        },
    }
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"请按指令改写以下公众号文章（严格输出 JSON）：\n{json.dumps(user_payload, ensure_ascii=False, indent=2)}"},
    ]


def build_title_messages(
    *,
    topic: str,
    idea_notes: str = "",
    current_title: str = "",
    content_markdown: str = "",
    tone: str = "",
    audience: str = "",
    extra_requirement: str = "",
    count: int = 5,
    model_system_prompt: str = "",
) -> list[dict[str, str]]:
    system_prompt = _merge_system_prompt(
        """你是一名资深微信公众号标题策划专家。请根据文章的选题、灵感想法或已有正文，生成多个不同切入角度的优质备选标题。

规则：
1. 每个标题严格控制在 32 个汉字以内（推荐 14-28 字），适合微信信息流与转发卡片展示。
2. 避免低俗标题党、夸大虚假承诺，力求准确、有信息增量或情绪共鸣。
3. 角度要有明显区分（例如：干货直给、痛点反问、观点反差、故事场景、克制专栏）。
4. 必须严格输出合法 JSON 对象：
{
  "candidates": [
    {
      "title": "候选标题",
      "angle": "切入角度（4-8字）",
      "reason": "简短推荐理由"
    }
  ]
}""",
        model_system_prompt,
    )
    excerpt = content_markdown.strip()[:3000]
    user_payload = {
        "topic": topic.strip(),
        "idea_notes": idea_notes.strip(),
        "current_title": current_title.strip(),
        "audience": audience.strip(),
        "tone": tone.strip(),
        "extra_requirement": extra_requirement.strip(),
        "count": max(3, min(8, count)),
        "article_excerpt": excerpt,
    }
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"请为这篇微信公众号文章生成 {user_payload['count']} 个备选标题（严格输出 JSON）：\n{json.dumps(user_payload, ensure_ascii=False, indent=2)}"},
    ]


def build_digest_messages(
    *,
    title: str,
    topic: str = "",
    idea_notes: str = "",
    content_markdown: str = "",
    tone: str = "",
    extra_requirement: str = "",
    count: int = 3,
    model_system_prompt: str = "",
) -> list[dict[str, str]]:
    system_prompt = _merge_system_prompt(
        """你是一名微信公众号编辑，擅长撰写高点击率、信息密度恰到好处的公众号摘要（digest）与导语。

规则：
1. 每条摘要控制在 50-115 个汉字之间（绝不超过 120 字微信上限）。
2. 准确提炼文章核心价值，不剧透完所有结论同时引发打开欲。
3. 忠于文章内容，不编造正文未提及的数据或结论。
4. 必须严格输出合法 JSON 对象：
{
  "candidates": [
    {
      "digest": "推荐摘要正文",
      "style": "风格标签（如：核心提炼 / 痛点共鸣 / 结论前置）",
      "subtitle": "可选一句话导语（15-40字）"
    }
  ]
}""",
        model_system_prompt,
    )
    user_payload = {
        "title": title.strip(),
        "topic": topic.strip(),
        "idea_notes": idea_notes.strip(),
        "tone": tone.strip(),
        "extra_requirement": extra_requirement.strip(),
        "count": max(2, min(5, count)),
        "content_markdown": content_markdown.strip()[:4500],
    }
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"请为这篇微信公众号文章生成 {user_payload['count']} 条候选摘要与导语（严格输出 JSON）：\n{json.dumps(user_payload, ensure_ascii=False, indent=2)}"},
    ]


def build_cover_prompt_messages(
    *,
    title: str,
    topic: str = "",
    digest: str = "",
    idea_notes: str = "",
    content_markdown: str = "",
    tone: str = "",
    aspect_ratio: str = "2.35:1",
    visual_style: str = "",
    extra_requirement: str = "",
    count: int = 3,
    model_system_prompt: str = "",
) -> list[dict[str, str]]:
    ratio_desc = COVER_ASPECT_RATIOS.get(aspect_ratio, COVER_ASPECT_RATIOS["2.35:1"])
    system_prompt = _merge_system_prompt(
        f"""你是一名资深微信公众号视觉指导与 AI 绘画提示词工程师。你需要根据文章主题、标题、摘要和内容氛围，设计适合在微信公众号「AI 配图」及其他 AI 生图工具（如即梦、可灵、Midjourney、Flux）中直接使用的封面图提示词方案。

核心规则：
1. 封面比例要求：{ratio_desc}。
2. `prompt_zh` 必须可直接粘贴到微信公众号后台「AI 配图」输入框：用自然流畅的中文描绘具象的画面主体、环境氛围、材质质感、构图景别、光影与色调，末尾明确包含“画面干净，无任何文字、无水印、无logo”。
3. `prompt_en` 提供同等意境的高质量英文生图提示词，方便在 Midjourney / Flux / Imagen 等工具中使用，明确包含 `no text, no letters, no watermark, clean composition`。
4. 禁止把文章标题文字直接画进封面图中（防止 AI 生成乱码汉字），改为通过视觉隐喻、符号和场景表达主题。
5. 生成的多个方案应在视觉风格与创意意象上有明显区分。
6. 必须严格输出合法 JSON 对象：
{{
  "candidates": [
    {{
      "style": "视觉风格名称（如：极简3D质感 / 现代扁平插画 / 电影感胶片摄影）",
      "aspect_ratio": "{aspect_ratio}",
      "concept": "一句话说明画面与文章主题的视觉关联",
      "prompt_zh": "可直接粘贴到微信公众号 AI 配图的中文提示词",
      "prompt_en": "Detailed English image generation prompt",
      "negative_prompt": "文字, 汉字, 字母, 水印, logo, 模糊, 杂乱背景, 畸形",
      "color_palette": "推荐主色调与点缀色",
      "composition_tip": "构图与微信 2.35:1 / 1:1 裁剪适配建议"
    }}
  ]
}}""",
        model_system_prompt,
    )
    user_payload = {
        "title": title.strip(),
        "topic": topic.strip(),
        "digest": digest.strip(),
        "idea_notes": idea_notes.strip(),
        "tone": tone.strip(),
        "aspect_ratio": aspect_ratio,
        "preferred_visual_style": visual_style.strip(),
        "extra_requirement": extra_requirement.strip(),
        "count": max(2, min(5, count)),
        "content_excerpt": content_markdown.strip()[:3000],
    }
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"请为这篇微信公众号文章生成 {user_payload['count']} 套封面 AI 配图提示词方案（严格输出 JSON）：\n{json.dumps(user_payload, ensure_ascii=False, indent=2)}"},
    ]


def build_review_messages(
    *,
    title: str,
    digest: str,
    content_markdown: str,
    sources: list[str] | None = None,
    research_notes: str = "",
    model_system_prompt: str = "",
) -> list[dict[str, str]]:
    system_prompt = _merge_system_prompt(
        """你是一名微信公众号文章审校 Agent。你负责检查事实可靠性、逻辑连贯性、表达清晰度、版权风险、敏感表述和微信公众号发布规范（标题<=32字、摘要<=120字、段落适合移动端阅读）。

规则：
1. 不擅自补充没有来源的事实。
2. 每条问题都标记 category（fact|logic|style|copyright|sensitive|format）、severity（low|medium|high|critical）、location、message、suggestion 和 needs_human_decision。
3. 存在 high 或 critical 级别问题时，approved 必须为 false，并将阻塞原因写入 publish_blockers。
4. 必须严格返回合法 JSON 对象：
{
  "approved": false,
  "summary": "整体审校结论摘要",
  "issues": [
    {
      "category": "fact",
      "severity": "medium",
      "location": "第二部分第1段",
      "message": "问题描述",
      "suggestion": "修改建议",
      "needs_human_decision": true
    }
  ],
  "publish_blockers": []
}""",
        model_system_prompt,
    )
    user_payload = {
        "title": title,
        "title_length": len(title),
        "digest": digest,
        "digest_length": len(digest),
        "content_markdown": content_markdown,
        "sources": sources or [],
        "research_notes": research_notes,
    }
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"请审校以下微信公众号文章草稿（严格输出 JSON）：\n{json.dumps(user_payload, ensure_ascii=False, indent=2)}"},
    ]


def extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Extract the first valid JSON object from an LLM response."""

    text = str(raw_text or "").strip()
    if not text:
        return None

    # 1. Direct JSON parse
    try:
        direct = json.loads(text)
        if isinstance(direct, dict):
            return direct
    except json.JSONDecodeError:
        pass

    # 2. Fenced code blocks
    for match in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE):
        candidate = match.group(1).strip()
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue

    # 3. Balanced top-level brace scan
    start_idx = text.find("{")
    while start_idx != -1:
        depth = 0
        in_string = False
        escaped = False
        for pos in range(start_idx, len(text)):
            ch = text[pos]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start_idx : pos + 1]
                    try:
                        parsed = json.loads(candidate)
                        if isinstance(parsed, dict):
                            return parsed
                    except json.JSONDecodeError:
                        break
        start_idx = text.find("{", start_idx + 1)
    return None


def _ensure_string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item or "").strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def parse_outline_output(raw_text: str, fallback_topic: str = "") -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    parsed = extract_json_object(raw_text)
    if parsed is None:
        warnings.append("模型未返回标准 JSON 提纲，已按文本段落降级解析")
        lines = [line.strip(" -#*\t") for line in raw_text.splitlines() if line.strip()]
        sections = [{"heading": line[:60], "key_points": []} for line in lines[:8]] or [
            {"heading": fallback_topic or "核心内容", "key_points": []}
        ]
        return (
            {
                "title_options": [fallback_topic[:32]] if fallback_topic else [],
                "digest_hint": "",
                "angle": "",
                "sections": sections,
                "open_questions": [],
            },
            warnings,
        )

    raw_sections = parsed.get("sections") or []
    sections: list[dict[str, Any]] = []
    if isinstance(raw_sections, list):
        for item in raw_sections:
            if isinstance(item, dict):
                heading = str(item.get("heading") or item.get("title") or "").strip()
                points = _ensure_string_list(item.get("key_points") or item.get("points"))
                if heading or points:
                    sections.append({"heading": heading or "未命名章节", "key_points": points})
            elif isinstance(item, str) and item.strip():
                sections.append({"heading": item.strip(), "key_points": []})

    return (
        {
            "title_options": _ensure_string_list(parsed.get("title_options")),
            "digest_hint": str(parsed.get("digest_hint") or parsed.get("digest") or "").strip(),
            "angle": str(parsed.get("angle") or "").strip(),
            "sections": sections,
            "open_questions": _ensure_string_list(parsed.get("open_questions")),
        },
        warnings,
    )


def sections_to_markdown(sections: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for section in sections:
        heading = str(section.get("heading") or "").strip()
        if heading:
            blocks.append(f"## {heading}")
        paragraphs = section.get("paragraphs") or []
        if isinstance(paragraphs, str):
            paragraphs = [paragraphs]
        for para in paragraphs:
            text = str(para or "").strip()
            if text:
                blocks.append(text)
    return "\n\n".join(blocks).strip()


def _fallback_parse_markdown_article(raw_text: str, fallback_topic: str) -> dict[str, Any]:
    lines = raw_text.strip().splitlines()
    title = fallback_topic.strip()[:32] or "AI 创作文章"
    body_lines: list[str] = []
    found_title = False
    for line in lines:
        stripped = line.strip()
        if not found_title and stripped.startswith("# "):
            title = stripped[2:].strip()[:64] or title
            found_title = True
            continue
        body_lines.append(line)
    markdown = "\n".join(body_lines).strip() or raw_text.strip()
    plain_first = re.sub(r"[#>*`_\-\[\]]+", "", markdown).strip()
    digest = re.sub(r"\s+", " ", plain_first)[:100]
    return {
        "title": title,
        "subtitle": "",
        "digest": digest,
        "sections": [],
        "content_markdown": markdown,
        "sources": [],
        "open_questions": [],
        "self_check": {"facts_need_review": [], "format_notes": []},
    }


def parse_write_output(raw_text: str, fallback_topic: str = "") -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    parsed = extract_json_object(raw_text)
    if parsed is None:
        warnings.append("模型未返回标准 JSON 结构，已自动按 Markdown 正文降级解析")
        return _fallback_parse_markdown_article(raw_text, fallback_topic), warnings

    title = str(parsed.get("title") or fallback_topic or "未命名文章").strip()
    subtitle = str(parsed.get("subtitle") or "").strip()
    digest = str(parsed.get("digest") or "").strip()

    raw_sections = parsed.get("sections")
    sections: list[dict[str, Any]] = []
    if isinstance(raw_sections, list):
        for entry in raw_sections:
            if isinstance(entry, dict):
                heading = str(entry.get("heading") or entry.get("title") or "").strip()
                raw_paras = entry.get("paragraphs")
                if raw_paras is None and entry.get("content"):
                    raw_paras = [entry["content"]]
                paragraphs = _ensure_string_list(raw_paras)
                if heading or paragraphs:
                    sections.append({"heading": heading, "paragraphs": paragraphs})

    markdown = sections_to_markdown(sections)
    if not markdown and parsed.get("content_markdown"):
        markdown = str(parsed["content_markdown"]).strip()
    elif not markdown and parsed.get("content"):
        markdown = str(parsed["content"]).strip()

    if not markdown:
        warnings.append("结构化输出缺少有效正文段落，已保留原始文本")
        markdown = raw_text.strip()

    if not digest:
        plain = re.sub(r"[#>*`_\-\[\]]+", "", markdown).strip()
        digest = re.sub(r"\s+", " ", plain)[:90]

    raw_self_check = parsed.get("self_check") if isinstance(parsed.get("self_check"), dict) else {}
    self_check = {
        "facts_need_review": _ensure_string_list(raw_self_check.get("facts_need_review")),
        "format_notes": _ensure_string_list(raw_self_check.get("format_notes")),
    }

    if len(title) > 32:
        warnings.append(f"生成标题长度为 {len(title)} 字，超过微信建议的 32 字上限，建议提交前精简")

    return (
        {
            "title": title,
            "subtitle": subtitle,
            "digest": digest,
            "sections": sections,
            "content_markdown": markdown,
            "sources": _ensure_string_list(parsed.get("sources")),
            "open_questions": _ensure_string_list(parsed.get("open_questions")),
            "self_check": self_check,
        },
        warnings,
    )


def parse_review_output(raw_text: str) -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    parsed = extract_json_object(raw_text)
    if parsed is None:
        warnings.append("审校模型未返回标准 JSON，已作为整体意见保留")
        return (
            {
                "approved": False,
                "summary": raw_text.strip()[:800],
                "issues": [],
                "publish_blockers": ["模型审校输出非标准结构，请人工复核"],
            },
            warnings,
        )

    valid_categories = {"fact", "logic", "style", "copyright", "sensitive", "format"}
    valid_severities = {"low", "medium", "high", "critical"}
    raw_issues = parsed.get("issues") if isinstance(parsed.get("issues"), list) else []
    issues: list[dict[str, Any]] = []
    has_blocking_issue = False
    for item in raw_issues:
        if not isinstance(item, dict):
            continue
        category = str(item.get("category") or "style").strip().lower()
        if category not in valid_categories:
            category = "style"
        severity = str(item.get("severity") or "medium").strip().lower()
        if severity not in valid_severities:
            severity = "medium"
        if severity in {"high", "critical"}:
            has_blocking_issue = True
        issues.append(
            {
                "category": category,
                "severity": severity,
                "location": str(item.get("location") or "全文").strip(),
                "message": str(item.get("message") or "").strip(),
                "suggestion": str(item.get("suggestion") or "").strip(),
                "needs_human_decision": bool(item.get("needs_human_decision", severity in {"high", "critical"})),
            }
        )

    publish_blockers = _ensure_string_list(parsed.get("publish_blockers"))
    approved = bool(parsed.get("approved", False)) and not has_blocking_issue and not publish_blockers
    summary = str(parsed.get("summary") or ("审校通过，未发现高风险阻塞项" if approved else "发现待修改或待人工确认事项")).strip()
    return (
        {
            "approved": approved,
            "summary": summary,
            "issues": issues,
            "publish_blockers": publish_blockers,
        },
        warnings,
    )


def parse_title_output(raw_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    parsed = extract_json_object(raw_text)
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()

    if parsed is not None:
        raw_list = parsed.get("candidates") or parsed.get("titles") or parsed.get("title_options") or []
        if isinstance(raw_list, list):
            for item in raw_list:
                if isinstance(item, dict):
                    title = str(item.get("title") or "").strip().strip("《》\"' ")
                    if not title or title in seen:
                        continue
                    seen.add(title)
                    candidates.append(
                        {
                            "title": title[:64],
                            "angle": str(item.get("angle") or "综合推荐").strip()[:24],
                            "reason": str(item.get("reason") or "").strip()[:160],
                            "length": len(title),
                        }
                    )
                elif isinstance(item, str):
                    title = item.strip().strip("《》\"' ")
                    if title and title not in seen:
                        seen.add(title)
                        candidates.append({"title": title[:64], "angle": "推荐", "reason": "", "length": len(title)})

    if not candidates:
        warnings.append("模型未返回标准 JSON 候选标题，已按行提取")
        for line in raw_text.splitlines():
            cleaned = re.sub(r"^\s*(?:\d+[.、\)]\s*|[-*•]\s*)", "", line).strip().strip("《》\"' ")
            if 4 <= len(cleaned) <= 64 and cleaned not in seen:
                seen.add(cleaned)
                candidates.append({"title": cleaned, "angle": "推荐", "reason": "", "length": len(cleaned)})
                if len(candidates) >= 8:
                    break

    return candidates, warnings


def parse_cover_prompt_output(raw_text: str, aspect_ratio: str = "2.35:1") -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    parsed = extract_json_object(raw_text)
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()

    if parsed is not None:
        raw_list = parsed.get("candidates") or parsed.get("prompts") or parsed.get("covers") or []
        if isinstance(raw_list, list):
            for item in raw_list:
                if isinstance(item, dict):
                    prompt_zh = str(item.get("prompt_zh") or item.get("prompt") or "").strip()
                    prompt_en = str(item.get("prompt_en") or "").strip()
                    if not (prompt_zh or prompt_en):
                        continue
                    dedup_key = prompt_zh or prompt_en
                    if dedup_key in seen:
                        continue
                    seen.add(dedup_key)
                    candidates.append(
                        {
                            "style": str(item.get("style") or "精选视觉方案").strip()[:32],
                            "aspect_ratio": str(item.get("aspect_ratio") or aspect_ratio).strip()[:16],
                            "concept": str(item.get("concept") or "").strip()[:200],
                            "prompt_zh": prompt_zh[:1000],
                            "prompt_en": prompt_en[:1000],
                            "negative_prompt": str(
                                item.get("negative_prompt") or "文字, 水印, logo, 模糊, 低画质, 畸形"
                            ).strip()[:300],
                            "color_palette": str(item.get("color_palette") or "").strip()[:120],
                            "composition_tip": str(item.get("composition_tip") or "").strip()[:200],
                        }
                    )
        elif parsed.get("prompt_zh") or parsed.get("prompt"):
            prompt_zh = str(parsed.get("prompt_zh") or parsed.get("prompt") or "").strip()
            candidates.append(
                {
                    "style": str(parsed.get("style") or "精选视觉方案").strip()[:32],
                    "aspect_ratio": str(parsed.get("aspect_ratio") or aspect_ratio).strip()[:16],
                    "concept": str(parsed.get("concept") or "").strip()[:200],
                    "prompt_zh": prompt_zh[:1000],
                    "prompt_en": str(parsed.get("prompt_en") or "").strip()[:1000],
                    "negative_prompt": str(
                        parsed.get("negative_prompt") or "文字, 水印, logo, 模糊, 低画质, 畸形"
                    ).strip()[:300],
                    "color_palette": str(parsed.get("color_palette") or "").strip()[:120],
                    "composition_tip": str(parsed.get("composition_tip") or "").strip()[:200],
                }
            )

    if not candidates and raw_text.strip():
        warnings.append("模型未返回标准 JSON 封面提示词，已按文本保留")
        cleaned = raw_text.strip()[:800]
        candidates.append(
            {
                "style": "通用封面方案",
                "aspect_ratio": aspect_ratio,
                "concept": "",
                "prompt_zh": cleaned,
                "prompt_en": "",
                "negative_prompt": "文字, 水印, logo, 模糊, 低画质",
                "color_palette": "",
                "composition_tip": "建议主体居中构图，兼顾 2.35:1 横图与 1:1 裁切",
            }
        )

    return candidates, warnings


def parse_digest_output(raw_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    parsed = extract_json_object(raw_text)
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()

    if parsed is not None:
        raw_list = parsed.get("candidates") or parsed.get("digests") or []
        if isinstance(raw_list, list):
            for item in raw_list:
                if isinstance(item, dict):
                    digest = str(item.get("digest") or item.get("summary") or "").strip()
                    if not digest or digest in seen:
                        continue
                    seen.add(digest)
                    candidates.append(
                        {
                            "digest": digest[:160],
                            "style": str(item.get("style") or "推荐摘要").strip()[:24],
                            "subtitle": str(item.get("subtitle") or "").strip()[:80],
                            "length": len(digest),
                        }
                    )
                elif isinstance(item, str):
                    digest = item.strip()
                    if digest and digest not in seen:
                        seen.add(digest)
                        candidates.append(
                            {"digest": digest[:160], "style": "推荐摘要", "subtitle": "", "length": len(digest)}
                        )
        elif parsed.get("digest"):
            digest = str(parsed["digest"]).strip()
            candidates.append(
                {
                    "digest": digest[:160],
                    "style": "推荐摘要",
                    "subtitle": str(parsed.get("subtitle") or "").strip()[:80],
                    "length": len(digest),
                }
            )

    if not candidates:
        warnings.append("模型未返回标准 JSON 候选摘要，已按段落提取")
        for block in [b.strip() for b in re.split(r"\n\s*\n+", raw_text.strip()) if b.strip()]:
            cleaned = re.sub(r"^\s*(?:\d+[.、\)]\s*|[-*•]\s*)", "", block).strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                candidates.append(
                    {"digest": cleaned[:120], "style": "推荐摘要", "subtitle": "", "length": len(cleaned[:120])}
                )
                if len(candidates) >= 3:
                    break

    return candidates, warnings


def parse_cover_prompt_output(raw_text: str, aspect_ratio: str = "2.35:1") -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    parsed = extract_json_object(raw_text)
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()

    if parsed is not None:
        raw_list = parsed.get("candidates") or parsed.get("prompts") or parsed.get("covers") or []
        if isinstance(raw_list, list):
            for item in raw_list:
                if isinstance(item, dict):
                    prompt_zh = str(item.get("prompt_zh") or item.get("prompt") or "").strip()
                    prompt_en = str(item.get("prompt_en") or "").strip()
                    if not (prompt_zh or prompt_en):
                        continue
                    dedup_key = prompt_zh or prompt_en
                    if dedup_key in seen:
                        continue
                    seen.add(dedup_key)
                    candidates.append(
                        {
                            "style": str(item.get("style") or "精选视觉方案").strip()[:32],
                            "aspect_ratio": str(item.get("aspect_ratio") or aspect_ratio).strip()[:16],
                            "concept": str(item.get("concept") or "").strip()[:200],
                            "prompt_zh": prompt_zh[:1000],
                            "prompt_en": prompt_en[:1000],
                            "negative_prompt": str(
                                item.get("negative_prompt") or "文字, 水印, logo, 模糊, 低画质, 畸形"
                            ).strip()[:300],
                            "color_palette": str(item.get("color_palette") or "").strip()[:120],
                            "composition_tip": str(item.get("composition_tip") or "").strip()[:200],
                        }
                    )
        elif parsed.get("prompt_zh") or parsed.get("prompt"):
            prompt_zh = str(parsed.get("prompt_zh") or parsed.get("prompt") or "").strip()
            candidates.append(
                {
                    "style": str(parsed.get("style") or "精选视觉方案").strip()[:32],
                    "aspect_ratio": str(parsed.get("aspect_ratio") or aspect_ratio).strip()[:16],
                    "concept": str(parsed.get("concept") or "").strip()[:200],
                    "prompt_zh": prompt_zh[:1000],
                    "prompt_en": str(parsed.get("prompt_en") or "").strip()[:1000],
                    "negative_prompt": str(
                        parsed.get("negative_prompt") or "文字, 水印, logo, 模糊, 低画质, 畸形"
                    ).strip()[:300],
                    "color_palette": str(parsed.get("color_palette") or "").strip()[:120],
                    "composition_tip": str(parsed.get("composition_tip") or "").strip()[:200],
                }
            )

    if not candidates and raw_text.strip():
        warnings.append("模型未返回标准 JSON 封面提示词，已按文本保留")
        cleaned = raw_text.strip()[:800]
        candidates.append(
            {
                "style": "通用封面方案",
                "aspect_ratio": aspect_ratio,
                "concept": "",
                "prompt_zh": cleaned,
                "prompt_en": "",
                "negative_prompt": "文字, 水印, logo, 模糊, 低画质",
                "color_palette": "",
                "composition_tip": "建议主体居中构图，兼顾 2.35:1 横图与 1:1 裁切",
            }
        )

    return candidates, warnings


def _format_inline_markdown(text: str, palette: dict[str, str]) -> str:
    """Escape raw text and convert safe inline Markdown constructs to inline-styled HTML."""

    escaped = html.escape(text, quote=True)

    # Inline code first using placeholder tokens so bold/italic don't corrupt code content
    code_tokens: list[str] = []

    def replace_code(match: re.Match[str]) -> str:
        snippet = match.group(1)
        idx = len(code_tokens)
        code_tokens.append(
            f'<code style="background:{palette["code_bg"]};color:{palette["code_color"]};'
            f'padding:2px 6px;border-radius:4px;font-size:14px;'
            f'font-family:Menlo,Monaco,Consolas,monospace;">{snippet}</code>'
        )
        return f"\x00CODE{idx}\x00"

    escaped = re.sub(r"`([^`]+)`", replace_code, escaped)
    escaped = re.sub(
        r"\*\*([^*]+)\*\*",
        rf'<strong style="color:{palette["accent"]};font-weight:700;">\1</strong>',
        escaped,
    )
    escaped = re.sub(r"\*([^*]+)\*", r'<em style="font-style:italic;">\1</em>', escaped)

    for idx, token_html in enumerate(code_tokens):
        escaped = escaped.replace(f"\x00CODE{idx}\x00", token_html)
    return escaped


def render_wechat_html(
    markdown_text: str,
    theme: str = "wechat_clean",
    subtitle: str = "",
    *,
    mermaid_diagrams: list[dict[str, Any]] | None = None,
    render_mermaid: bool = True,
) -> str:
    """Render Markdown content into clean, inline-styled WeChat Official Account HTML."""

    palette = _THEME_STYLES.get(theme, _THEME_STYLES["wechat_clean"])
    lines = str(markdown_text or "").replace("\r\n", "\n").split("\n")
    html_parts: list[str] = []

    if subtitle.strip():
        safe_sub = _format_inline_markdown(subtitle.strip(), palette)
        html_parts.append(
            f'<section style="margin:0 0 20px;padding:12px 16px;background:{palette["accent_soft"]};'
            f'border-left:4px solid {palette["accent"]};border-radius:4px;font-size:15px;'
            f'line-height:1.75;color:{palette["muted"]};">{safe_sub}</section>'
        )

    i = 0
    total = len(lines)
    while i < total:
        raw_line = lines[i]
        stripped = raw_line.strip()

        if not stripped:
            i += 1
            continue

        # Fenced code block
        fence = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)
        if fence:
            delimiter, language = fence.groups()
            start_line = i + 1
            code_lines: list[str] = []
            i += 1
            while i < total:
                line = lines[i].strip()
                if line.startswith(delimiter) and not line.strip(delimiter[0]):
                    break
                code_lines.append(lines[i])
                i += 1
            closed = i < total
            if closed:
                i += 1
            source = "\n".join(code_lines)
            if render_mermaid and language.strip().lower() == "mermaid":
                key = hashlib.sha256(source.encode("utf-8")).hexdigest()
                error = ""
                if not closed:
                    error = "缺少结束标记 " + delimiter
                elif not source.strip():
                    error = "图表内容为空"
                elif len(source) > 50000:
                    error = "图表超过 50000 字符，请拆分"
                if mermaid_diagrams is not None:
                    mermaid_diagrams.append({"id": key, "source": source, "line": start_line, "error": error})
                html_parts.append(
                    f'<img data-mermaid="{key}" alt="Mermaid 图表" '
                    'style="display:block;max-width:100%;height:auto;margin:16px auto;" />'
                )
                continue
            code_body = html.escape(source)
            html_parts.append(
                f'<pre style="margin:16px 0;padding:14px 16px;background:{palette["code_bg"]};'
                f'border:1px solid {palette["accent_border"]};border-radius:8px;overflow-x:auto;'
                f'font-size:13px;line-height:1.65;color:{palette["text"]};'
                f'font-family:Menlo,Monaco,Consolas,monospace;white-space:pre-wrap;word-break:break-word;">'
                f"<code>{code_body}</code></pre>"
            )
            continue

        # Horizontal rule
        if re.fullmatch(r"[-*_]{3,}", stripped):
            html_parts.append(
                f'<hr style="border:none;border-top:1px solid {palette["accent_border"]};margin:24px 0;" />'
            )
            i += 1
            continue

        # Headings
        heading_match = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if heading_match:
            level = len(heading_match.group(1))
            heading_text = _format_inline_markdown(heading_match.group(2).strip(), palette)
            if level <= 2:
                html_parts.append(
                    f'<h2 style="margin:28px 0 14px;padding:6px 0 6px 12px;'
                    f'border-left:4px solid {palette["accent"]};font-size:18px;font-weight:700;'
                    f'line-height:1.45;color:{palette["text"]};">{heading_text}</h2>'
                )
            else:
                html_parts.append(
                    f'<h3 style="margin:22px 0 10px;font-size:16px;font-weight:700;'
                    f'line-height:1.5;color:{palette["accent"]};">{heading_text}</h3>'
                )
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < total and lines[i].strip().startswith(">"):
                quote_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            quote_html = "<br />".join(_format_inline_markdown(q, palette) for q in quote_lines if q)
            html_parts.append(
                f'<blockquote style="margin:16px 0;padding:12px 16px;background:{palette["quote_bg"]};'
                f'border-left:3px solid {palette["accent"]};border-radius:4px;'
                f'font-size:15px;line-height:1.75;color:{palette["muted"]};">{quote_html}</blockquote>'
            )
            continue

        # Unordered list
        if re.match(r"^[-*+]\s+", stripped):
            items_html: list[str] = []
            while i < total and re.match(r"^[-*+]\s+", lines[i].strip()):
                item_text = re.sub(r"^[-*+]\s+", "", lines[i].strip())
                items_html.append(
                    f'<li style="margin:6px 0;line-height:1.8;">{_format_inline_markdown(item_text, palette)}</li>'
                )
                i += 1
            html_parts.append(
                f'<ul style="margin:14px 0;padding-left:22px;color:{palette["text"]};font-size:16px;">'
                + "".join(items_html)
                + "</ul>"
            )
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            items_html = []
            while i < total and re.match(r"^\d+\.\s+", lines[i].strip()):
                item_text = re.sub(r"^\d+\.\s+", "", lines[i].strip())
                items_html.append(
                    f'<li style="margin:6px 0;line-height:1.8;">{_format_inline_markdown(item_text, palette)}</li>'
                )
                i += 1
            html_parts.append(
                f'<ol style="margin:14px 0;padding-left:22px;color:{palette["text"]};font-size:16px;">'
                + "".join(items_html)
                + "</ol>"
            )
            continue

        # Normal paragraph (collect consecutive plain lines)
        para_lines: list[str] = [stripped]
        i += 1
        while i < total:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("```", "~~~"))
                or nxt.startswith("#")
                or nxt.startswith(">")
                or re.fullmatch(r"[-*_]{3,}", nxt)
                or re.match(r"^[-*+]\s+", nxt)
                or re.match(r"^\d+\.\s+", nxt)
            ):
                break
            para_lines.append(nxt)
            i += 1
        para_html = "<br />".join(_format_inline_markdown(line, palette) for line in para_lines)
        html_parts.append(
            f'<p style="margin:0 0 16px;font-size:16px;line-height:1.85;letter-spacing:0.03em;'
            f'color:{palette["text"]};text-align:justify;">{para_html}</p>'
        )

    inner = "\n".join(html_parts)
    return (
        f'<section style="font-family:-apple-system,BlinkMacSystemFont,\'PingFang SC\',\'Microsoft YaHei\',sans-serif;'
        f'color:{palette["text"]};padding:4px 2px;word-break:break-word;">\n{inner}\n</section>'
    )


_ALLOWED_HTML_TAGS = {
    "section",
    "p",
    "div",
    "span",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "strong",
    "b",
    "em",
    "i",
    "u",
    "s",
    "blockquote",
    "ul",
    "ol",
    "li",
    "pre",
    "code",
    "hr",
    "br",
    "img",
    "a",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "figure",
    "figcaption",
}
_VOID_TAGS = {"hr", "br", "img"}
_DROP_CONTENT_TAGS = {"script", "style", "iframe", "object", "embed", "noscript"}
_ALLOWED_ATTRS = {"style", "src", "alt", "href", "title", "width", "height", "colspan", "rowspan"}


class _WechatHtmlSanitizer(HTMLParser):
    def __init__(self, mermaid_ids: list[str] | None, mermaid_urls: dict[str, str] | None) -> None:
        super().__init__(convert_charrefs=False)
        self.mermaid_ids = mermaid_ids
        self.mermaid_urls = mermaid_urls
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in _DROP_CONTENT_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0 or lower not in _ALLOWED_HTML_TAGS:
            return
        cleaned_attrs: list[str] = []
        image_attrs = dict(attrs) if lower == "img" else {}
        if "data-mermaid" in image_attrs:
            key = image_attrs["data-mermaid"] or ""
            if not re.fullmatch(r"[a-f0-9]{64}", key):
                raise ValueError("Mermaid 图片标记无效，请从 Markdown 重新生成排版")
            if self.mermaid_ids is not None:
                self.mermaid_ids.append(key)
            if self.mermaid_urls is None:
                cleaned_attrs.append(f'data-mermaid="{key}"')
            else:
                cleaned_attrs.append(f'src="{html.escape(self.mermaid_urls[key], quote=True)}"')
            attrs = [(name, val) for name, val in attrs if name != "src"]
        for attr_name, attr_val in attrs:
            name = attr_name.lower().strip()
            if name not in _ALLOWED_ATTRS or name.startswith("on"):
                continue
            val = "" if attr_val is None else attr_val.strip()
            if name in {"href", "src"}:
                lowered = re.sub(r"\s+", "", val).lower()
                if lowered.startswith(("javascript:", "vbscript:", "data:text/html")):
                    continue
            if name == "style":
                if re.search(r"expression\s*\(|javascript:|url\s*\(\s*['\"]?\s*javascript:", val, re.IGNORECASE):
                    continue
            cleaned_attrs.append(f'{name}="{html.escape(val, quote=True)}"')
        attr_str = f" {' '.join(cleaned_attrs)}" if cleaned_attrs else ""
        if lower in _VOID_TAGS:
            self.parts.append(f"<{lower}{attr_str} />")
        else:
            self.parts.append(f"<{lower}{attr_str}>")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in _DROP_CONTENT_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0 or lower not in _ALLOWED_HTML_TAGS or lower in _VOID_TAGS:
            return
        self.parts.append(f"</{lower}>")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        self.parts.append(html.escape(data, quote=False))

    def handle_entityref(self, name: str) -> None:
        if self._skip_depth > 0:
            return
        self.parts.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if self._skip_depth > 0:
            return
        self.parts.append(f"&#{name};")


def sanitize_wechat_html(
    html_text: str, *, mermaid_ids: list[str] | None = None, mermaid_urls: dict[str, str] | None = None
) -> str:
    """Strip unsafe tags/attributes so HTML submitted to WeChat is clean and safe."""

    sanitizer = _WechatHtmlSanitizer(mermaid_ids, mermaid_urls)
    sanitizer.feed(str(html_text or ""))
    sanitizer.close()
    return "".join(sanitizer.parts).strip()
