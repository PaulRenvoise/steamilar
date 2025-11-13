from pathlib import Path
from typing import Callable
import functools
import json
import time


def cached(ttl: float = 86400, subdir: str = "", key_fn: Callable | None = None):
    """
    Decorator caching string/bytes results on disk under ./cache/<subdir>/.
    TTL based on file modification time.
    key_fn(*args, **kwargs) -> str defines the filename (no extension logic inside).
    """
    cache_dir = Path("./cache") / subdir
    cache_dir.mkdir(parents=True, exist_ok=True)

    def wrapper(func: Callable):
        @functools.wraps(func)
        def inner(*args, **kwargs):
            # Build filename
            if key_fn:
                name = key_fn(*args, **kwargs)
            else:
                # Default: first positional argument as name (like appid)
                name = str(args[0])
            path = cache_dir / f"{name}.json"

            # Check freshness
            if path.exists() and (time.time() - path.stat().st_mtime) < ttl:
                return json.loads(path.read_text(encoding="utf-8"))

            # Miss → run function and store
            result = func(*args, **kwargs)

            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)

            return result

        return inner

    return wrapper
