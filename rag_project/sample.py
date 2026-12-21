"""Build demo evidence from the team's concept notes, without the lecture PDFs."""
import json
from collections import defaultdict

from sources import PROJECT


def sample_chunks():
    catalog = json.loads((PROJECT / "lecture_concepts.json").read_text(encoding="utf-8"))
    notes = defaultdict(list)
    topics = defaultdict(list)

    def add(anchor, title, text):
        if title not in topics[anchor]:
            topics[anchor].append(title)
        if text and text not in notes[anchor]:
            notes[anchor].append(text)

    for node in catalog["nodes"]:
        for role, anchors in node["evidence"].items():
            for anchor in anchors:
                add(anchor, node["name"], node[role])
                if role == "definition":
                    add(anchor, node["name"], node.get("formula_or_figure"))
                    if "conditions" not in node["evidence"]:
                        add(anchor, node["name"], node["conditions"])
    names = {n["id"]: n["name"] for n in catalog["nodes"]}
    for edge in catalog["links"]:
        connection = edge["evidence"]["connection"]
        title = names[edge["prerequisite"]] + "与" + names[edge["next"]]
        add(connection, title, edge["reason"])

    # Extra anchors for the fixed-input tests and example questions.
    add("lecture-2:23:2", "电子浓度", "确定硅中电子浓度需知道温度、掺杂和载流子所处的状态。")
    add("lecture-3:60:1", "扩散电流", "一维电子扩散电流密度 J_n = q D_n dn/dx，q 为元电荷。")
    add("lecture-3:64:1", "扩散长度", "一维稳态、少子寿命和扩散系数为常数时，扩散长度 L = √(Dτ)。")
    chunks = []
    for key in sorted(notes):
        source, page, _ = key.split(":")
        title = "、".join(topics[key])
        quote = "\n".join(notes[key])
        chunks.append({
            "id": key, "source_id": source, "chapter": f"第{source[-1]}章（示例）",
            "page": int(page), "section": title, "quote": quote,
            "text": title + "\n" + quote, "part": 0, "page_parts": 1,
        })
    return chunks
