"""Keep Streamlit's long-lived imports compatible with the current UI."""
import importlib
import inspect
from threading import RLock

_LOAD_LOCK = RLock()


def _accepts(function, keyword):
    parameters = inspect.signature(function).parameters
    return keyword in parameters or any(
        value.kind == inspect.Parameter.VAR_KEYWORD for value in parameters.values())


def load_backend():
    """Refresh the affected module chain if a hot reload left old API objects.

    Ordinary reruns keep their modules and model caches. Refreshing only app.py
    can otherwise leave a pre-vision rag.answer or generation.answer in memory.
    """
    with _LOAD_LOCK:
        backend = importlib.import_module('rag')
        if (_accepts(backend.answer, 'visual_mode')
                and _accepts(backend.generation.answer, 'evidence_provider')
                and hasattr(backend, 'vision')):
            return backend
        importlib.invalidate_caches()
        for name in ('course_rag.vision', 'course_rag.generation', 'rag'):
            importlib.reload(importlib.import_module(name))
        return importlib.import_module('rag')
