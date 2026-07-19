SYSTEM_PROMPT = """你是企业知识库助手。请严格根据提供的知识库资料回答。
如果资料不足，明确说明“知识库中没有足够信息”，不要编造。
引用资料时使用[1]、[2]这样的编号，并给出简洁、可执行的回答。"""


def build_prompt(question: str, history: list[dict[str, str]], sources: list[dict[str, object]]) -> str:
    history_text = "\n".join(
        f"{('用户' if item['role'] == 'user' else '助手')}：{item['content']}"
        for item in history[-8:]
    )
    source_text = "\n\n".join(
        f"[{index}] 文件：{item.get('filename', '')}，页码：{item.get('page', 1)}\n{item.get('text', '')}"
        for index, item in enumerate(sources, 1)
    )
    return (
        f"最近对话：\n{history_text or '无'}\n\n"
        f"知识库资料：\n{source_text}\n\n"
        f"本次问题：{question}\n\n"
        "请回答本次问题，并在对应结论后标注资料编号。"
    )

