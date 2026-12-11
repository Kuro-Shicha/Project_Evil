import json
import re
from typing import Any

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", flags=re.DOTALL | re.IGNORECASE)


def extract_text_content(content: Any) -> str:
    """从 LangChain AIMessage.content（str 或多模态块列表）中提取纯文本。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                btype = str(block.get("type") or "").lower()
                if btype in ("reasoning", "thinking"):
                    continue
                txt = block.get("text") or block.get("content")
                if isinstance(txt, str):
                    parts.append(txt)
        return "\n".join(parts)
    return str(content or "")


def strip_code_fence(raw: str) -> str:
    """去除思考标签 <think>...</think> 及 Markdown 代码块围栏，并提取首个合法 JSON 片段。"""
    text = _THINK_BLOCK_RE.sub("", extract_text_content(raw)).strip()
    if not text:
        return ""

    fence_match = _CODE_FENCE_RE.search(text)
    if fence_match:
        text = fence_match.group(1).strip()
    elif text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()

    # 若文本首尾夹杂解释性废话，尝试定位第一个 '{' 或 '[' 并用 raw_decode 提取完整 JSON
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(text):
        if ch in ("{", "["):
            try:
                _, end = decoder.raw_decode(text, idx)
                return text[idx:end].strip()
            except json.JSONDecodeError:
                continue
    return text


def parse_llm_json(raw: str, *, error_context: str = "LLM") -> dict[str, Any]:
    """解析 LLM 返回的 JSON 对象（自动去除思考块、代码块围栏与前后杂文并校验为 dict）。"""
    cleaned = strip_code_fence(raw)
    if not cleaned:
        raise ValueError(f"{error_context} 返回空内容（若使用推理/思考模型，请确认 max_tokens 足够）")
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError(f"{error_context} 输出不是 JSON 对象")
    return parsed
