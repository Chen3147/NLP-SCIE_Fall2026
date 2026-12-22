"""The timetable, learning materials and shelf locations are simulated."""
import json

from library_info import BOOKS
from student_library import STUDENTS
from rag.retrieval import DOCUMENTS, CourseIndex, SAMPLE

COURSES = {
    "ds": dict(name="数据结构", exam="2026-11-06", aliases=["数据结构","数构"], source="数据结构自习讲义.md",
               books=["B036","B045","B035"], keywords=["BFS","DFS","广度优先","深度优先","遍历","入度","队列","最短路径","拓扑","二叉树","栈"]),
    "net": dict(name="计算机网络", exam="2026-11-09", aliases=["计算机网络","计网"], source="计算机网络自习讲义.md",
                books=["B040","B046","B044"], keywords=["TCP","握手","DNS","拥塞","子网","域名","流量控制","IPv4"]),
    "nlp": dict(name="自然语言处理", exam="2026-11-11", aliases=["自然语言处理","NLP"], source=SAMPLE,
                books=["B042","B047","B039"], keywords=["attention","transformer","分词","token","词向量","嵌入","注意力","位置编码","召回率","精确率","TF-IDF","RAG","智能体","工具调用","检索增强","embedding","F1"]),
}
# Preferred desk attributes never override explicit requests.
PROFILES = dict(zip(STUDENTS, [
    ("计算机科学", ["ds","net","nlp"], ["power","window"]),
    ("网络工程", ["net","ds"], ["power","aisle"]),
    ("人工智能", ["nlp","ds"], ["cubicle","power"]),
    ("语言智能", ["nlp"], ["window"]),
    ("软件工程", ["ds","net"], ["cubicle"]),
    ("通信工程", ["net"], ["power"]),
    ("数据科学", ["ds","nlp"], ["aisle"]),
    ("智能科学", ["nlp","net"], ["window","power"]),
], strict=True))
SHELVES = {"2F-A-07架": (2, 3), "2F-A-08架": (6, 8), "2F-A-09架": (9, 15), "2F-B-09架": (4, 4)}
BANKS = {cid: json.loads((DOCUMENTS.parent / ("quiz.json" if cid == "nlp" else cid + ".json"))
                        .read_text(encoding="utf-8")) for cid in COURSES}
REINFORCEMENT = json.loads((DOCUMENTS.parent / "reinforcement.json").read_text(encoding="utf-8"))


def indexes(mode="tfidf"):
    return {cid: CourseIndex(DOCUMENTS if cid == "nlp" else DOCUMENTS/cid, mode=mode)
            for cid in COURSES}


def materials(cid):
    catalog = {b["id"]:b for b in BOOKS}
    return [dict(**catalog[key], role=role) for role,key in zip(
        ("教材","辅导书","参考书"),COURSES[cid]["books"]) if key in catalog]


def infer_course(text):
    text = text.lower()
    for field in ("aliases","keywords"):
        for cid, info in COURSES.items():
            if any(key.lower() in text for key in info[field]):
                return cid


def topic_for(cid, text):
    text = text.lower()
    for topic, *_ in BANKS[cid]:
        if topic.lower() in text:
            return topic
    synonyms = {
        "ds": [["广度","深度","dfs","bfs","最短路径"],["拓扑","入度"],["队列","栈"],["二叉树","前序","中序","后序"]],
        "net":[["握手","syn"],["拥塞","流量控制"],["ip","子网"],["dns","域名"]],
        "nlp":[["token"],["embedding","词向量"],["attention","注意力"],["transformer","位置编码"],
               ["rag"],["tf-idf"],["f1","精确率","准确率"],["智能体","agent"]]}
    for i, words in enumerate(synonyms[cid]):
        if any(w in text for w in words):
            return BANKS[cid][i][0]
    if cid=="net" and "tcp" in text:
        return "三次握手"
