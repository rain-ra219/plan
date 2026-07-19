# 知识库

PDF/DOCX 上传后进入 `knowledge-document-ingest` 队列。Worker解析文字、切片，调用用途为
`embedding` 的模型档案生成向量并写入Qdrant。检索时先向量召回，再调用用途为
`rerank` 的模型档案精排。

模型Key不写在工具代码中，由配置中心的模型档案提供。

