# 知识库

PDF/DOCX 上传后进入 `knowledge-document-ingest` 队列。Worker解析文字、切片，调用用途为
`embedding` 的模型档案生成向量并写入Qdrant。片段正文和切块参数保存在SQLite，
Qdrant只负责向量检索。检索时先向量召回，再调用用途为
`rerank` 的模型档案精排。

上传时可选择固定长度或按段落结构切块，也可以修改长度、重叠长度后重新索引。
旧文档首次查看片段时，会自动从Qdrant回填片段正文到SQLite。

模型Key不写在工具代码中，由配置中心的模型档案提供。
