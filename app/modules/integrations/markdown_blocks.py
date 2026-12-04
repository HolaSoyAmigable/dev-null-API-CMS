"""Convert Markdown into the `canvas_blocks` the static site generator expects."""

import re
import uuid
from typing import Any

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_IMAGE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<url>[^)\s]+)(?:\s+\"[^\"]*\")?\)$")
_FENCE = re.compile(r"^(```|~~~)\s*([\w+-]*)")


def _block(namespace: uuid.UUID, index: int, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "block_id": str(uuid.uuid5(namespace, f"block:{index}")),
        "block_type": kind,
        "order_index": index,
        "content_payload": payload,
        "style_config": {},
    }


def markdown_to_blocks(markdown: str, namespace: uuid.UUID) -> list[dict[str, Any]]:
    """Split Markdown into HEADING, PARAGRAPH, CODE, IMAGE and QUOTE blocks."""
    blocks: list[tuple[str, dict[str, Any]]] = []
    paragraph: list[str] = []
    quote: list[str] = []
    code: list[str] | None = None
    fence = ""
    language = ""

    def flush() -> None:
        if paragraph:
            blocks.append(("PARAGRAPH", {"text": " ".join(paragraph)}))
            paragraph.clear()
        if quote:
            blocks.append(("QUOTE", {"text": " ".join(quote)}))
            quote.clear()

    for raw in markdown.splitlines():
        line = raw.rstrip()
        if code is not None:
            if line.strip().startswith(fence):
                blocks.append(("CODE", {"language": language, "code": "\n".join(code)}))
                code = None
            else:
                code.append(raw)
            continue
        if opening := _FENCE.match(line.strip()):
            flush()
            fence, language, code = opening.group(1), opening.group(2), []
        elif not line.strip():
            flush()
        elif heading := _HEADING.match(line):
            flush()
            blocks.append(("HEADING", {"level": len(heading.group(1)), "text": heading.group(2)}))
        elif image := _IMAGE.match(line.strip()):
            flush()
            blocks.append(
                (
                    "IMAGE",
                    {
                        "url": image.group("url"),
                        "alt": image.group("alt"),
                        "caption": image.group("alt"),
                    },
                )
            )
        elif line.lstrip().startswith(">"):
            if paragraph:
                flush()
            quote.append(line.lstrip().lstrip(">").strip())
        else:
            if quote:
                flush()
            paragraph.append(line.strip())
    if code is not None:  # bloque sin cerrar: se conserva lo escrito
        blocks.append(("CODE", {"language": language, "code": "\n".join(code)}))
    flush()
    return [_block(namespace, i, kind, payload) for i, (kind, payload) in enumerate(blocks)]
