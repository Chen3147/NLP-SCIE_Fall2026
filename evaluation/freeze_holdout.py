"""Create a held-out set without importing the system under test. Never overwrite it."""
from pathlib import Path
import hashlib
import json
import random
import secrets

def generate(seed):
    rng = random.Random(seed)
    pick = rng.choice
    cases = []
    def level(i):
        return pick([str(i)+"楼", "一二三四五"[i-1]+"楼", str(i)+"F", "一二三四五"[i-1]+"层"])
    def add(q, kind, typo=False, **expected):
        cases.append(dict(question=q, kind=kind, typo=typo, **expected))
    for f in rng.sample(range(1,6), 5):
        add(level(f)+pick(["坐位","座为","做位","座未"]), "assign", True, floor=f, count=1)
        add(level(f)+pick(["有座吗","多少空位","还有位么","座位？"]), "status", floor=f)
        add(level(f)+pick(["剩几个空未","坐位还有吗","查查座为","有空为吗"]), "status", True, floor=f)
    for n in [2,3,2,3]:
        f=rng.randint(1,5)
        add(level(f)+pick([str(n),"一二三"[n-1]])+pick(["连坐","连座"]), "assign", floor=f, count=n)
    for feat,words in [("window",["靠创","靠床","靠疮"]),("aisle",["过到","过到边","过稻"]),("power",["电原","电源","冲电"])]:
        f=rng.randint(1,5)
        word=pick(words)
        add(level(f)+word, "assign", word!="电源", floor=f, count=1, feature=feat)
    for key, words, miss, location in [
        ("饮水机",["接水","饮水机","打水"],["饮水鸡","饮水基","引水机"],"电梯"),
        ("卫生间",["卫生间","洗手间","厕所"],["测所","厕锁","洗手间儿","卫生尖"],"中央过道")]:
        for i,f in enumerate(rng.sample(range(1,6),4)):
            q=level(f)+pick(miss if i%2 else words)+pick(["在哪儿","怎么走","在哪","位置",""])
            add(q, "facility", bool(i%2), floor=f, facility=key, landmark=location)
    books=[("活着","余华"),("三体","刘慈欣"),("围城","钱锺书"),("呐喊","鲁迅"),
           ("平凡的世界","路遥"),("红楼梦","曹雪芹"),("数据结构","邓俊辉"),("西游记","吴承恩")]
    for i,(title,author) in enumerate(rng.sample(books,6)):
        query=pick([f"《{title}》{author}",f"{author}的{title}",f"{title} {author}",f"{author}《{title}》"])
        add(query+pick(["在哪","哪里拿",""] if i%2==0 else ["去哪还","还到哪"]),"book",
            title=title, author=author, action="return" if i%2 else "pickup")
    add(pick(["查《数据结构》","数据结构在哪"]), "ambiguous")
    add("《"+pick(["云山航线","秋天的课桌","未收录的图书"])+"》在哪", "missing")
    add("《三体》"+pick(["鲁迅","余华","巴金"]), "mismatch")
    add("《平凡的世"+pick(["届","介","借"])+"》路遥", "suggest",True)
    rng.shuffle(cases)
    assert len(cases)==len({c["question"] for c in cases})==40
    return cases

if __name__=="__main__":
    seed=secrets.randbits(64)
    path=Path(__file__).with_name("holdout.json")
    rubric=("实名入馆，三人同行，10:00，每题重置。分配类核对楼层、人数、相邻性、属性、实际占座和座号。"
            "其他类不得调用写工具或改座。余位须与初始快照一致。设施须给楼层与地标。"
            "查书须匹配题名和作者，取书须给馆藏架号和状态，归还须给还书点。"
            "同名须澄清，未收录或作者不符拒绝给架号，错题名仅建议。调用错误和超限均计失败。")
    with path.open("x") as out:
        json.dump(dict(seed=seed, rubric=rubric, cases=generate(seed)),out,ensure_ascii=False,indent=2)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".sha256").write_text(digest+"\n")
    print(digest)
