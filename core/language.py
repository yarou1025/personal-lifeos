"""Normalize generated prose only; never call this on stored input/source spans."""
import re
from functools import lru_cache

# Preserve fenced/inline code, URLs, quoted source text and Markdown quote lines.
PROTECTED = re.compile(r'(```[\s\S]*?```|`[^`\n]*`|https?://[^\s<>]+|「[^」]*」|『[^』]*』|“[^”]*”|^>[^\n]*$)', re.M)


@lru_cache(maxsize=1)
def converter():
    from opencc import OpenCC
    return OpenCC('s2twp')


def generated_prose(text):
    parts = PROTECTED.split(text)
    return ''.join(part if i % 2 else converter().convert(part) for i, part in enumerate(parts))
