"""Export a Dify DSL for native knowledge retrieval and source-listed answers."""

import argparse
import json
from pathlib import Path


def graph(dataset):
    code = Path(__file__).with_name("dify_answer.py").read_text(encoding="utf-8")
    blocks = [
        ("1", "start", "输入问题", {"variables": [{"variable": "question", "label": "问题", "type": "paragraph",
                                               "required": True, "max_length": 1000, "options": []}]}),
        ("2", "knowledge-retrieval", "检索项目知识", {"dataset_ids": [dataset], "query_variable_selector": ["1", "question"],
            "retrieval_mode": "multiple", "multiple_retrieval_config": {"top_k": 3, "reranking_enable": False},
            "metadata_filtering_mode": "disabled"}),
        ("3", "code", "构建引用与兜底", {"code_language": "python3", "code": code,
            "variables": [{"variable": "result", "value_selector": ["2", "result"]}],
            "outputs": {name: {"type": "string", "children": None} for name in ("answer", "sources", "status")}}),
        ("4", "end", "输出", {"outputs": [{"variable": name, "value_selector": ["3", name], "value_type": "string"}
                                       for name in ("answer", "sources", "status")]}),
    ]
    nodes, edges = [], []
    for index, (node_id, kind, title, data) in enumerate(blocks):
        position = {"x": 100 + index * 300, "y": 160}
        nodes.append({"id": node_id, "type": "custom", "position": position, "positionAbsolute": position,
                      "width": 242, "height": 80, "data": dict(data, type=kind, title=title, desc="", selected=False)})
        if index:
            predecessor, predecessor_kind, *_ = blocks[index - 1]
            edges.append({"id": predecessor + "-" + node_id, "source": predecessor, "target": node_id,
                          "sourceHandle": "source", "targetHandle": "target", "type": "custom",
                          "data": {"sourceType": predecessor_kind, "targetType": kind, "isInIteration": False}})
    return {"version": "0.3.0", "kind": "app", "dependencies": [],
            "app": {"name": "项目一知识库问答", "mode": "workflow", "description": "有证据则引用，未找到则兜底",
                    "icon": "📚", "icon_background": "#E9F4FF", "use_icon_as_answer_icon": False},
            "workflow": {"features": {}, "environment_variables": [], "conversation_variables": [],
                         "graph": {"nodes": nodes, "edges": edges, "viewport": {"x": 0, "y": 0, "zoom": 1}}}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.output.open("x", encoding="utf-8") as target:
        json.dump(graph(args.dataset), target, ensure_ascii=False, indent=2)
