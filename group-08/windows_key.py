"""用 Windows DPAPI 保护本机当前账户的课程答疑密钥。"""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import tempfile

PATH = Path(os.environ["LOCALAPPDATA"]) / "ZhixuCourseQA" / "openai.dpapi"


class Blob(c.Structure):
    _fields_ = [("size", w.DWORD), ("data", c.c_void_p)]


crypt = c.WinDLL("crypt32", use_last_error=True)
free = c.WinDLL("kernel32").LocalFree
free.argtypes = [c.c_void_p]
free.restype = c.c_void_p


def transform(raw, protect):
    buf = c.create_string_buffer(raw)
    source, result = Blob(len(raw), c.addressof(buf)), Blob()
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    # 禁用交互提示，不启用跨账户解密。
    if not fn(c.byref(source), None, None, None, None, 1, c.byref(result)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(result.data, result.size)
    finally:
        c.memset(result.data, 0, result.size)
        free(result.data)


def load():
    try:
        raw = PATH.read_bytes()
    except FileNotFoundError:
        return ""
    return transform(raw, False).decode("utf8")


def save(value):
    encrypted = transform(value.encode("utf8"), True)
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=PATH.parent, delete=False)
    try:
        with tmp:
            tmp.write(encrypted)
        os.replace(tmp.name, PATH)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def clear():
    PATH.unlink(missing_ok=True)
