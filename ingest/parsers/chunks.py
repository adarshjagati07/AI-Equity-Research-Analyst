"""Split page text into chunks that fit the embedding model. A chunk never leaves its page."""

import re
from bisect import bisect_left

SIZE = 400  # tokens; a starting point, the retrieval ablation (M10) decides
OVERLAP = 50


def split(
    text: str, token_starts: list[int], size: int = SIZE, overlap: int = OVERLAP
) -> list[str]:
    """Cut at spaces only, so a number is never cut in half.

    token_starts holds the position in the text where each of the model's tokens begins.
    """
    words = [match.span() for match in re.finditer(r"\S+", text)]
    # Tokens before word i; the difference of two entries is a token count.
    before = [bisect_left(token_starts, start) for start, _ in words] + [len(token_starts)]
    chunks, first = [], 0
    while first < len(words):
        last = first + 1
        while last < len(words) and before[last + 1] - before[first] <= size:
            last += 1
        chunks.append(text[words[first][0] : words[last - 1][1]])
        if last == len(words):
            break
        next_first = last
        while next_first - 1 > first and before[last] - before[next_first - 1] <= overlap:
            next_first -= 1
        first = next_first
    return chunks
