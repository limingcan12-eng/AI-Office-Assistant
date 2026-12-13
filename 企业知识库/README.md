# 企业知识库与问答 · 本地检索基线

显式传入已获准使用的 TXT 或 Markdown 文件。该命令只读本地文档，输出答案摘录和文件行号。检索基线使用中文二元词和英文词匹配。没有足够匹配时返回 `no_evidence`。当前结果可作为后续 Dify 知识检索节点和 LLM 引用验证的回测基线。

```powershell
python -X utf8 -B .\企业知识库\knowledge.py 'Word和Excel报告如何生成？' .\PROGRESS.md .\Python办公自动化API\README.md
```

已在本地 Dify 创建 [项目一办公助手知识库](http://localhost/datasets) 并为项目 README 建立经济型索引。现有 [知识库问答工作流](http://localhost/apps) 实测返回文档、片段 ID 与摘录，零召回时返回 no_evidence。

当前语料是项目文档，回答采用引用摘录。后续可用获准使用的企业文档验收语料权限，再决定是否启用嵌入和生成模型。
