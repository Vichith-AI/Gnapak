from backend.modules.ingestion.chunker import build_hierarchical_chunks, count_tokens
from backend.modules.ingestion.parsers import parse_document
from backend.modules.retrieval.planner import build_query_plan


def test_markdown_and_code_parsers_and_chunker():
    md = b"""# System Overview

This is an overview paragraph with enough detail to inspect chunking behavior.

## Table Spec

| Service | Port |
| --- | --- |
| API | 8000 |
| MCP | 8001 |
"""
    parsed_md = parse_document(md, "overview.md", "text/markdown")
    assert parsed_md.title == "System Overview"
    assert any(b.block_type == "table" for b in parsed_md.blocks)

    chunks = build_hierarchical_chunks(parsed_md, summary_text="Overview summary.")
    levels = {c.chunk_level for c in chunks}
    assert {"summary", "parent", "child", "table"}.issubset(levels)
    assert all(c.token_count == count_tokens(c.content) for c in chunks)

    ts_code = b"""export class ContextClient {
  async search(query: string): Promise<string> {
    return query;
  }
}
"""
    parsed_ts = parse_document(ts_code, "client.ts", "text/typescript")
    assert any(b.block_type == "code_symbol" for b in parsed_ts.blocks)


def test_query_planner_classification():
    p1 = build_query_plan("What changed in the previous version of VSE architecture?")
    assert p1.temporal_mode == "current_with_history"
    assert p1.intent == "architecture_comparison"
    assert "snapshot" in p1.retrieval_channels

    p2 = build_query_plan("Why did we choose FastAPI?")
    assert p2.intent == "decision_lookup"
    assert p2.temporal_mode == "current"
