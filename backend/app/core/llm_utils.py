import json
from typing import Any


def strip_code_fence(raw: str) -> str:
    """去除 LLM 输出外层可能包裹的 Markdown 代码块围栏。"""
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:]).strip()
    return text


def parse_llm_json(raw: str, *, error_context: str = "LLM") -> dict[str, Any]:
    """解析 LLM 返回的 JSON 对象（自动去除代码块围栏并校验类型为 dict）。"""
    parsed = json.loads(strip_code_fence(raw))
    if not isinstance(parsed, dict):
        raise ValueError(f"{error_context} 输出不是 JSON 对象")
    return parsed
