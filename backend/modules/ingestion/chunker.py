import hashlib
from dataclasses import dataclass, field
from typing import Any

import tiktoken

from backend.core.config import get_settings
from backend.modules.ingestion.parsers import ParsedDocument

_ENCODER = tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_ENCODER.encode(text))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class ChunkDraft:
    temp_id: int
    parent_temp_id: int | None
    chunk_level: str  # summary | parent | child | code_symbol | table
    chunk_index: int
    content: str
    content_checksum: str
    token_count: int
    heading_path: list[str]
    page_number: int | None = None
    start_offset: int | None = None
    end_offset: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def _split_tokens_with_overlap(text: str, target_tokens: int, overlap_tokens: int) -> list[str]:
    tokens = _ENCODER.encode(text)
    if len(tokens) <= target_tokens:
        return [text]
    step = max(target_tokens - overlap_tokens, 64)
    chunks: list[str] = []
    for start in range(0, len(tokens), step):
        window = tokens[start : start + target_tokens]
        chunks.append(_ENCODER.decode(window))
        if start + target_tokens >= len(tokens):
            break
    return chunks


def build_hierarchical_chunks(
    parsed: ParsedDocument,
    *,
    summary_text: str,
    child_target_tokens: int | None = None,
    child_overlap_tokens: int | None = None,
    parent_target_tokens: int | None = None,
) -> list[ChunkDraft]:
    """Produce hierarchical summary -> parent -> child / code_symbol / table chunks."""
    settings = get_settings()
    child_target = child_target_tokens or settings.chunk_child_target_tokens
    child_overlap = child_overlap_tokens or settings.chunk_child_overlap_tokens
    parent_target = parent_target_tokens or settings.chunk_parent_target_tokens

    drafts: list[ChunkDraft] = []
    next_id = 0
    chunk_idx = 0

    def alloc_id() -> int:
        nonlocal next_id
        val = next_id
        next_id += 1
        return val

    # 1. Document-level summary chunk
    if summary_text.strip():
        s_content = f"# {parsed.title} — Summary\n\n{summary_text.strip()}"
        drafts.append(
            ChunkDraft(
                temp_id=alloc_id(),
                parent_temp_id=None,
                chunk_level="summary",
                chunk_index=chunk_idx,
                content=s_content,
                content_checksum=sha256_text(s_content),
                token_count=count_tokens(s_content),
                heading_path=[parsed.title, "Summary"],
                metadata={"document_title": parsed.title},
            )
        )
        chunk_idx += 1

    # 2. Group blocks by top-level heading section into Parent chunks
    groups: list[tuple[list[str], list]] = []
    for blk in parsed.blocks:
        section_key = blk.heading_path[:2] if blk.heading_path else [parsed.title]
        if groups and groups[-1][0] == section_key:
            groups[-1][1].append(blk)
        else:
            groups.append((section_key, [blk]))

    for heading_path, blks in groups:
        # Pack blocks into parent sections up to parent_target tokens
        parent_batches: list[list] = []
        cur_batch: list = []
        cur_tokens = 0
        for blk in blks:
            btok = count_tokens(blk.content)
            if cur_batch and cur_tokens + btok > parent_target:
                parent_batches.append(cur_batch)
                cur_batch = [blk]
                cur_tokens = btok
            else:
                cur_batch.append(blk)
                cur_tokens += btok
        if cur_batch:
            parent_batches.append(cur_batch)

        for batch in parent_batches:
            heading_prefix = " > ".join(heading_path)
            parent_body = "\n\n".join(b.content for b in batch)
            parent_content = f"[{heading_prefix}]\n{parent_body}" if heading_prefix else parent_body
            parent_id = alloc_id()
            first_page = next((b.page_number for b in batch if b.page_number is not None), None)
            drafts.append(
                ChunkDraft(
                    temp_id=parent_id,
                    parent_temp_id=None,
                    chunk_level="parent",
                    chunk_index=chunk_idx,
                    content=parent_content,
                    content_checksum=sha256_text(parent_content),
                    token_count=count_tokens(parent_content),
                    heading_path=heading_path,
                    page_number=first_page,
                )
            )
            chunk_idx += 1

            # Create child / table / code_symbol chunks under this parent
            text_acc: list[str] = []
            text_page: int | None = first_page
            text_heading = heading_path

            def flush_text_acc() -> None:
                nonlocal text_acc, chunk_idx
                if not text_acc:
                    return
                joined = "\n\n".join(text_acc)
                text_acc = []
                for piece in _split_tokens_with_overlap(joined, child_target, child_overlap):
                    p_str = f"[{ ' > '.join(text_heading) }]\n{piece}" if text_heading else piece
                    drafts.append(
                        ChunkDraft(
                            temp_id=alloc_id(),
                            parent_temp_id=parent_id,
                            chunk_level="child",
                            chunk_index=chunk_idx,
                            content=p_str,
                            content_checksum=sha256_text(p_str),
                            token_count=count_tokens(p_str),
                            heading_path=text_heading,
                            page_number=text_page,
                        )
                    )
                    chunk_idx += 1

            for blk in batch:
                if blk.block_type in {"code_symbol", "table", "code"}:
                    flush_text_acc()
                    level = blk.block_type if blk.block_type in {"code_symbol", "table"} else "child"
                    for piece in _split_tokens_with_overlap(blk.content, child_target, child_overlap):
                        p_str = (
                            f"[{' > '.join(blk.heading_path)}]\n{piece}"
                            if blk.heading_path
                            else piece
                        )
                        drafts.append(
                            ChunkDraft(
                                temp_id=alloc_id(),
                                parent_temp_id=parent_id,
                                chunk_level=level,
                                chunk_index=chunk_idx,
                                content=p_str,
                                content_checksum=sha256_text(p_str),
                                token_count=count_tokens(p_str),
                                heading_path=blk.heading_path or heading_path,
                                page_number=blk.page_number,
                                start_offset=blk.start_offset,
                                end_offset=blk.end_offset,
                                metadata=dict(blk.metadata),
                            )
                        )
                        chunk_idx += 1
                else:
                    text_heading = blk.heading_path or heading_path
                    if text_page is None:
                        text_page = blk.page_number
                    text_acc.append(blk.content)
                    if count_tokens("\n\n".join(text_acc)) >= child_target:
                        flush_text_acc()
            flush_text_acc()

    return drafts
