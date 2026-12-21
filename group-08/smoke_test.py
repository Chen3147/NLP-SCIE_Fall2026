"""仅使用样例 PDF 和本地检索模型，不访问生成 API。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copyfile
from rag_core import CourseQA, definition_answer

if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    with TemporaryDirectory(dir=root) as folder:
        sample = "示例课件.pdf"
        copyfile(root / sample, Path(folder) / sample)
        qa = CourseQA(Path(folder))
        q = "一棵二叉树要满足哪些条件才能称为完全二叉树？"
        refs = qa.search(q)
        result = definition_answer(q, refs)
        if len(refs) != 7 or not result or "第 1 页" not in result or "2. " not in result:
            raise RuntimeError("请核对样例 PDF 和提取结果")
        print(result)
        print("PASS")
