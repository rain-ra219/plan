# 知识库对话

对话先调用 `knowledge.search`，经过Embedding召回和Rerank精排后，将最多5个来源片段与
最近8条消息交给用途为 `text`（或默认）的模型档案生成回答。

