"""Check the three web examples against the active sample index, without an API key."""
from demo import DemoIndex


CASES = [
    ("空间电荷区为什么会让 PN 结在光照下产生电压？", {"lecture-4:9:1", "lecture-5:33:1"}),
    ("硅的禁带宽度为 1.2 eV，求本征吸收长波限。", {"lecture-1:23:1", "lecture-5:3:1"}),
    ("陷阱效应怎样改变光电导弛豫？", {"lecture-3:44:1", "lecture-5:22:1"}),
]


def main():
    demo = DemoIndex()
    if not demo.index.sample:
        raise SystemExit("当前使用完整索引。要验证示例，请先运行 python ingest.py --sample。")
    for question, expected in CASES:
        result = demo.preview(question)
        found = {chunk["id"] for chunk in result["chunks"]}
        if expected - found:
            raise SystemExit(f"{question} 缺少证据 {sorted(expected - found)}")
        print(f"通过  {question}  {' / '.join(sorted(expected))}")


if __name__ == "__main__":
    main()
