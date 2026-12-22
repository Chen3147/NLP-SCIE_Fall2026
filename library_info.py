"""Read-only, synthetic directory and collection. No seat or gate operations."""
from functools import lru_cache
from pathlib import Path
import json
import re
import unicodedata

from pypinyin import lazy_pinyin, Style
from smolagents import tool

DATA = Path(__file__).resolve().parent / "data"
BOOKS = json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))["books"]
FACILITIES = json.loads((DATA / "facilities.json").read_text(encoding="utf-8"))
ZONES = {(f["floor"], z["code"]): z["name"]
         for f in json.loads((DATA / "simulation_library.json").read_text(encoding="utf-8"))["floors"]
         for z in f["zones"]}
LEVELS = ["全馆","一楼","二楼","三楼","四楼","五楼"]
ALIASES = {
    "卫生间": ("洗手间","厕所","盥洗室","洗手間","卫生间","洗漱间","WC"),
    "饮水机": ("饮水机","饮水器","饮水处","饮水区","水房","接水处","打水","装水","接水","喝水","热水","茶水间","开水机","饮水点"),
    "还书点": ("自助还书机","还书处","还书点","还书机","还书","归还图书"),
    "借书点": ("自助借书机","借书处","借书点","借书机","借书"),
    "服务台": ("服务台","咨询台","总台"),
}
WORDS = ("座位","空位","位置","靠窗","过道","连座","隔间","包间","电源","插座","充电","走道",
         "卫生间","厕所","洗手间","饮水机","接水","借书机","还书机","查询","只查","有座","有位")

@lru_cache(maxsize=4096)
def sound(ch):
    return lazy_pinyin(ch, style=Style.NORMAL)[0]

def canonical(text):
    return re.sub(r"[\s·.，,、：:《》“”\-]", "", unicodedata.normalize("NFKC",text)).casefold().replace("钱钟书","钱锺书")

# Never join the end of a question/negation to the start of a correctable noun.
# The original markers also independently veto writes in SeatRequest.parse.
INQUIRY = re.compile(r"查询|查一下|查查|查|看看|看一下|只看|只问|推荐|询问|问下|想知道|有没有|还有没有|有多少|多少|几个|哪里|哪儿|在哪|是否|能否|可否|不分配|不要分配|不用分配|别分配|禁止分配")
BOUNDARY = re.compile(r"(" + INQUIRY.pattern + r"|不要|不用|不想|不需要|取消|别|不|[？?吗么呢])")

def normalize(text):
    text = unicodedata.normalize("NFKC",text).strip()
    return "".join(chunk if i % 2 else normalize_terms(chunk)
                   for i, chunk in enumerate(BOUNDARY.split(text)))

def normalize_terms(text):
    """A unique one-character homophone in a known expression. Leave ambiguity alone."""
    text = re.sub(r"(?<=[1-9一二三四五六七八九])(?:搂|喽|漏|娄)", "楼", text)
    words = sorted(WORDS, key=len, reverse=True)
    out, i = [], 0
    while i < len(text):
        exact = next((w for w in words if text.startswith(w, i)), None)
        if exact:
            out.append(exact)
            i += len(exact)
            continue
        candidates = []
        for word in words:
            part = text[i:i+len(word)]
            if len(part) != len(word) or not set(part).intersection(word):
                continue
            diff = [(a,b) for a,b in zip(part,word) if a != b]
            if len(diff) == 1 and sound(diff[0][0]) == sound(diff[0][1]):
                candidates.append(word)
        if len(candidates) == 1:
            out.append(candidates[0])
            i += len(candidates[0])
        else:
            out.append(text[i])
            i += 1
    return "".join(out)

def facility_name(text):
    for key, variants in ALIASES.items():
        if any(alias.lower() in text.lower() for alias in variants):
            return key
    return None

def near(a,b):
    if len(a)!=len(b) or len(a)<2:
        return False
    changes=[(x,y) for x,y in zip(a,b) if x!=y]
    return len(changes)==1 and (len(a)>=4 or sound(changes[0][0])==sound(changes[0][1]))

def book_fields(raw):
    """Extract what the reader supplied, retaining unknown authors to prevent wrong matches."""
    quoted = re.search(r"[《「“](.+?)[》」”]", raw)
    query = canonical(raw)
    if not quoted and re.search("退座|座位|位子|预约|我的座|归还位置", raw):
        return None
    explicit = bool(quoted or re.search(r"书名|作者|查书|找书|哪本书|这本书|馆藏|索书号",raw))
    query = re.sub(r"^(?:你好|请问|麻烦|请|帮我|我想|我要|我|想|查询|查一下|查查|找一下|找找|查书|找书|查下|找下|查|找|看一下|看看|看|阅读|这本书|借阅|借|取|归还|还|书名是?|图书馆|图书|馆藏|有没有|有一本|一本|叫做|一下)+", "", query)
    query = re.sub(r"(?:的书有哪些|有哪些书|有哪些作品|的作品|的书有哪几本|这本书|这本|的书|这书|一书|有吗|有么|在哪.*|在几楼.*|去?哪.*|放在.*|怎么.*|如何.*|还到.*|到哪.*|归还.*|还有.*|能借.*|有库存.*|有货.*|能取.*|有几本.*|能还.*|可以借.*|可借.*|吗|[?？。!！])+$","",query)
    query = re.sub(r"(?:是谁写的|谁写的|作者是谁|这本书|谁的书|在哪一层|在几层|去取书|如何归还)$","",query)
    query = re.sub(r"作者(?:是|为)?|书名(?:是|为)?|写的|著的|[()（）]", "",query).strip("的著")
    title = quoted[1].strip() if quoted else ""
    if not title:
        # Prefer the longest title, and avoid interpreting a single character in ordinary speech.
        for b in sorted(BOOKS,key=lambda b:-len(b["title"])):
            name = canonical(b["title"])
            if name in query and (len(name)>1 or query==name or canonical(b["author"]) in query):
                title = b["title"]
                break
    if title:
        rest = query.replace(canonical(title),"",1).strip("的著")
        rest = re.sub(r"^(?:有|是|图书馆有|图书馆|帮忙|阅读|书|借阅|归还|谁写|借书|还书)", "",rest)
        rest = re.sub(r"(?:这本书|取书位置|取书|借书|还书|书架位置|位置|作者是?谁|是谁写的|怎么还)$","",rest)
        return title, rest
    if not explicit and (not query or facility_name(raw)):
        return None
    for b in BOOKS:
        for author in b["author"].split("、"):
            if canonical(author) in query:
                return query.replace(canonical(author),"",1).strip("的著"), author
    if not explicit and not re.search(r"楼|层|座|窗|位|坐|退|换|过道|电源|插座|隔间|包间|查|馆|走了|我要|我想|离开|退出|喝水|吃饭|图书|天气",raw):
        pair = re.fullmatch(r"([\u4e00-\u9fff]{2,16})[，,\s]+([\u4e00-\u9fff]{2,4})",raw)
        if pair:
            return pair.groups()
    if explicit or any(near(query,canonical(b["title"])) for b in BOOKS):
        return query, ""
    return None

def lookup(title, author):
    name, who = canonical(title), canonical(author)
    def matches(b):
        return not who or who in [canonical(b["author"]), *map(canonical,b["author"].split("、"))]
    same = [b for b in BOOKS if canonical(b["title"])==name]
    found = [b for b in (same if name else BOOKS) if matches(b) and (name or who)]
    if found:
        mode = "exact" if len(found)==1 and name else "choose"
    elif same:
        hints = [b for b in same if any(near(who,canonical(a)) for a in b["author"].split("、"))]
        mode, found = ("suggest",hints) if hints else ("author_mismatch",same)
    else:
        found = [b for b in BOOKS if matches(b) and near(name, canonical(b["title"]))]
        mode = "suggest" if found else "missing"
    return dict(status=mode, title=title, author=author,
                records=[{k:b[k] for k in ("id","title","author")} for b in found[:8]])

def info_tools(req):
    def emit(**data):
        return json.dumps(dict(simulated=True, **data), ensure_ascii=False)

    @tool
    def locate_facility(facility: str, floor: int = 0) -> str:
        """查询模拟图书馆内设施的位置和地标，查设施不占座。

        Args:
            facility: 设施中文名，饮水机、卫生间、服务台、借书点或还书点。
            floor: 1 到 5，未指定时用 0。
        """
        if not req.place or not isinstance(facility,str):
            return emit(error="invalid_facility", message="请说明要找的设施。")
        requested = facility_name(facility)
        key = requested if requested == req.place else req.place
        levels = req.floors or [0]
        points = FACILITIES[key]
        selected = {i:p for i,p in points.items() if not levels[0] or int(i) in levels}
        return emit(corrected=requested != key or floor != levels[0], facility=key, requested_floors=levels, locations=selected or points, other_floor=not selected)

    @tool
    def search_catalog(title: str, author: str = "") -> str:
        """按书名和作者检索模拟书目。同名或近似命中需要读者进一步确认。

        Args:
            title: 用户输入的书名，不含书名号。
            author: 用户提供的作者，没提供时留空。
        """
        if req.book_query is None:
            return emit(error="invalid_book",message="请输入书名和作者。")
        # Preserve the query including conflicting/unknown author even if the model omitted it.
        provided = canonical(title or ''), canonical(author or '')
        expected = tuple(map(canonical, req.book_query))
        return emit(corrected=provided != expected, **lookup(*(req.book_query if provided != expected else (title, author))))

    @tool
    def locate_book(record_id: str) -> str:
        """查询上一步唯一匹配书目的在架状态、取书位置和归还点。

        Args:
            record_id: search_catalog 返回的唯一精确匹配编号。
        """
        if not req.record_id or record_id != req.record_id:
            return emit(error="invalid_record",message="书目编号不匹配，请核对书名和作者。")
        b = next(b for b in BOOKS if b["id"] == record_id)
        return emit(**b, area=ZONES[b["floor"],b["zone"]], checkout=FACILITIES["借书点"]["1"],
                    dropoff=FACILITIES["还书点"]["1"])
    return [locate_facility, search_catalog, locate_book]

def info_answer(req, results):
    for data in reversed(list(results)):
        if "error" in data:
            return data.get("message","查询失败，请稍后再试。")
        if "locations" in data:
            key = data["facility"]
            places = data["locations"]
            if data["requested_floors"] == [0] and len(set(places.values()))==1 and len(places)==5:
                return f"每层的{key}都在{next(iter(places.values()))}。"
            rows = [p if p.startswith(LEVELS[int(f)]) else LEVELS[int(f)]+p for f,p in places.items()]
            prefix = "指定楼层未设该设施。" if data["other_floor"] else ""
            return prefix + key + "在" + "；".join(rows) + "。"
        if "shelf" in data:
            heading = f"《{data['title']}》 · {data['author']}。"
            back = f"还书请到{data['dropoff']}。"
            if req.return_book and not re.search(r"取|拿|借|放在|书架", req.original):
                return heading + back
            if data["available"]:
                pickup = (f"在架 {data['available']} 本，到{LEVELS[data['floor']]}{data['area']} "
                          f"{data['shelf']}第 {data['tier']} 层取书。借阅请到{data['checkout']}。")
            else:
                pickup = "当前全部借出，暂无可取副本。"
            return heading + pickup + back
        if "records" in data:
            options = "、".join(f"《{b['title']}》（{b['author']}）" for b in data["records"])
            if data["status"]=="suggest":
                return f"没有完全匹配的书目。你要找的是{options}吗？请核对书名和作者。"
            if data["status"]=="choose":
                return f"请补充书名或作者以确认版本。可选 {options}。"
            if data["status"]=="author_mismatch":
                return f"书名与作者不匹配。模拟馆藏中有{options}，请核对作者。"
            if data["status"]=="missing":
                return "模拟馆藏未收录这本书，请核对书名和作者。"
    return "暂时无法确认位置，请重新查询。"
