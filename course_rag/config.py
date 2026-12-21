"""Environment loading and paths shared by CLI, UI and experiments."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault('HF_HOME', str(ROOT / 'data' / 'model_cache'))
load_dotenv(ROOT / '.env')


def project_path(value):
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


RESOURCE = project_path(os.getenv('RESOURCE_DIR', 'resource'))
INDEX = project_path(os.getenv('INDEX_DIR', 'data/index'))


def generation_config():
    """Non-secret settings also included in experiment cache identities."""
    max_tokens = int(os.getenv('MAX_OUTPUT_TOKENS', '2400'))
    repairs = int(os.getenv('ANSWER_REPAIR_ATTEMPTS', '1'))
    retries = int(os.getenv('MAX_RETRIES', '2'))
    timeout = float(os.getenv('REQUEST_TIMEOUT_SECONDS', '60'))
    if not 1 <= max_tokens <= 32768:
        raise ValueError('MAX_OUTPUT_TOKENS 必须在 1 到 32768 之间')
    if repairs not in (0, 1) or not 0 <= retries <= 5 or timeout <= 0:
        raise ValueError('请检查修复次数、请求重试次数和超时配置')
    return {'model': os.getenv('DEEPSEEK_MODEL', 'deepseek-flash'),
            'base_url': os.getenv('DEEPSEEK_BASE_URL', 'https://api.deepseek.com'),
            'max_output_tokens': max_tokens, 'repair_attempts': repairs,
            'max_retries': retries, 'timeout_seconds': timeout}
