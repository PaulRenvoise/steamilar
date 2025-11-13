import json

from flashback.formatting import parameterize

# Tags list from: https://github.com/xad1561/xad1562/blob/e2fa1d1f4b0c5ac4d9203bbbdf24ca5fa22d1175/data/steam_tags.json


mapping: dict[str, int] = {}
with open("tags.json", "r", encoding="utf-8") as f:
    mapping = json.load(f)


def resolve(tag_name: str) -> int:
    key = parameterize(tag_name.strip())
    if key not in mapping:
        raise ValueError(f"Unknown tag: '{tag_name}'")

    return mapping[key]
