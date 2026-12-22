"""重排序取 7 段的终端入口。"""
from pathlib import Path
from rag_core import CourseQA, answer

DEBUG = True  # 设为 False 可隐藏检索原文


def main():
    course = CourseQA(Path(__file__).resolve().parent)
    while True:
        question = input("\n请输入问题（直接按回车退出）：").strip()
        if not question:
            break
        refs = course.search(question)
        if DEBUG:
            for n, ref in enumerate(refs, 1):
                print(f"\n[{n}] {ref['source']} · 第 {ref['page']} 页（原排名 {ref['rank']}）")
                print(ref["text"])

        print("\n正在根据课件生成回答……")
        text, _ = answer(question, refs)
        print("\n机器人回答：")
        print(text)


if __name__ == "__main__":
    main()
