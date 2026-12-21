import json

from sources import PROJECT, compact


class LectureConcepts:
    def __init__(self, by_id):
        catalog = json.loads((PROJECT / "lecture_concepts.json").read_text(encoding="utf-8"))
        self.nodes = {node["id"]: node for node in catalog["nodes"]}
        self.links = catalog["links"]
        self.aliases = {
            compact(alias): node["id"]
            for node in catalog["nodes"]
            for alias in (node["name"], *node["aliases"])
        }
        referenced = {
            chunk_id for node in self.nodes.values()
            for anchors in node["evidence"].values() for chunk_id in anchors
        }
        referenced.update(chunk_id for link in self.links for chunk_id in link["evidence"].values())
        if missing := referenced - by_id.keys():
            raise ValueError(f"知识树引用的讲义片段缺失，请复核索引：{', '.join(sorted(missing))}")

    def match(self, question):
        query = compact(question)
        occurrences = []
        for alias, concept in self.aliases.items():
            start = query.find(alias)
            while start >= 0:
                occurrences.append((start, start + len(alias), concept))
                start = query.find(alias, start + len(alias))
        claimed = set()
        matches = {}
        for start, end, concept in sorted(occurrences, key=lambda span: (span[0] - span[1], span[0])):
            positions = set(range(start, end))
            if not positions & claimed:
                claimed.update(positions)
                matches[concept] = min(start, matches.get(concept, start))
        return sorted(matches, key=matches.get)

    def required_chunks(self, question, limit):
        matched = self.match(question)
        sections = {}
        for link in self.links:
            if link["prerequisite"] not in matched or link["next"] not in matched:
                continue
            anchors = dict.fromkeys(link["evidence"].values())
            if len(sections | anchors) <= limit:
                sections.update(anchors)
        for concept in matched if sections else matched[:1]:
            for chunk_ids in self.nodes[concept]["evidence"].values():
                sections.update(dict.fromkeys(chunk_ids))
        return list(sections)[:limit]
