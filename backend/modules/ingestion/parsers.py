import csv
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from docx import Document as DocxDocument
import pymupdf
import trafilatura


@dataclass(slots=True)
class ParsedBlock:
    content: str
    block_type: str = "text"  # text | table | code | code_symbol
    heading_path: list[str] = field(default_factory=list)
    page_number: int | None = None
    start_offset: int | None = None
    end_offset: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ParsedDocument:
    title: str
    page_count: int | None
    blocks: list[ParsedBlock]
    raw_text: str


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def parse_markdown(text: str, filename: str) -> ParsedDocument:
    lines = text.splitlines()
    heading_stack: list[tuple[int, str]] = []
    blocks: list[ParsedBlock] = []
    buf: list[str] = []
    in_code = False
    code_lang = ""
    code_buf: list[str] = []
    table_buf: list[str] = []
    doc_title = Path(filename).stem
    offset = 0
    block_start = 0

    def current_headings() -> list[str]:
        return [h[1] for h in heading_stack]

    def flush_text(end_off: int) -> None:
        nonlocal buf
        joined = "\n".join(buf).strip()
        if joined:
            blocks.append(
                ParsedBlock(
                    content=joined,
                    block_type="text",
                    heading_path=current_headings(),
                    start_offset=block_start,
                    end_offset=end_off,
                )
            )
        buf = []

    def flush_table(end_off: int) -> None:
        nonlocal table_buf
        joined = "\n".join(table_buf).strip()
        if joined:
            blocks.append(
                ParsedBlock(
                    content=joined,
                    block_type="table",
                    heading_path=current_headings(),
                    start_offset=block_start,
                    end_offset=end_off,
                )
            )
        table_buf = []

    for line in lines:
        line_len = len(line) + 1
        stripped = line.strip()

        if stripped.startswith("```"):
            if not in_code:
                flush_text(offset)
                flush_table(offset)
                in_code = True
                code_lang = stripped[3:].strip()
                code_buf = [line]
                block_start = offset
            else:
                code_buf.append(line)
                blocks.append(
                    ParsedBlock(
                        content="\n".join(code_buf),
                        block_type="code",
                        heading_path=current_headings(),
                        start_offset=block_start,
                        end_offset=offset + line_len,
                        metadata={"language": code_lang},
                    )
                )
                in_code = False
                code_buf = []
                block_start = offset + line_len
            offset += line_len
            continue

        if in_code:
            code_buf.append(line)
            offset += line_len
            continue

        m = _HEADING_RE.match(line)
        if m:
            flush_text(offset)
            flush_table(offset)
            level = len(m.group(1))
            title = m.group(2).strip()
            if level == 1 and doc_title == Path(filename).stem:
                doc_title = title
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            block_start = offset
            offset += line_len
            continue

        if stripped.startswith("|") and "|" in stripped[1:]:
            flush_text(offset)
            if not table_buf:
                block_start = offset
            table_buf.append(line)
            offset += line_len
            continue
        elif table_buf:
            flush_table(offset)
            block_start = offset

        if not stripped:
            flush_text(offset)
            block_start = offset + line_len
        else:
            if not buf:
                block_start = offset
            buf.append(line)
        offset += line_len

    flush_text(offset)
    flush_table(offset)
    if code_buf:
        blocks.append(
            ParsedBlock(
                content="\n".join(code_buf),
                block_type="code",
                heading_path=current_headings(),
                start_offset=block_start,
                end_offset=offset,
            )
        )

    return ParsedDocument(title=doc_title, page_count=None, blocks=blocks, raw_text=text)


def parse_pdf(data: bytes, filename: str) -> ParsedDocument:
    blocks: list[ParsedBlock] = []
    raw_parts: list[str] = []
    title = Path(filename).stem
    current_heading = title

    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        page_count = pdf.page_count
        for page_idx in range(page_count):
            page = pdf.load_page(page_idx)
            page_num = page_idx + 1
            page_dict = page.get_text("dict")
            page_lines: list[str] = []

            for blk in page_dict.get("blocks", []):
                if blk.get("type") != 0:
                    continue
                blk_text_parts: list[str] = []
                max_font = 0.0
                for ln in blk.get("lines", []):
                    spans = ln.get("spans", [])
                    ln_str = "".join(sp.get("text", "") for sp in spans).strip()
                    for sp in spans:
                        max_font = max(max_font, float(sp.get("size", 0.0)))
                    if ln_str:
                        blk_text_parts.append(ln_str)
                blk_text = "\n".join(blk_text_parts).strip()
                if not blk_text:
                    continue
                page_lines.append(blk_text)

                if max_font >= 14.5 and len(blk_text) < 160:
                    current_heading = blk_text.replace("\n", " ").strip()
                    if page_num == 1 and title == Path(filename).stem:
                        title = current_heading
                else:
                    blocks.append(
                        ParsedBlock(
                            content=blk_text,
                            block_type="text",
                            heading_path=[current_heading],
                            page_number=page_num,
                        )
                    )
            raw_parts.append("\n".join(page_lines))

    return ParsedDocument(
        title=title,
        page_count=page_count,
        blocks=blocks,
        raw_text="\n\n".join(raw_parts),
    )


def parse_docx(data: bytes, filename: str) -> ParsedDocument:
    doc = DocxDocument(io.BytesIO(data))
    blocks: list[ParsedBlock] = []
    heading_stack: list[tuple[int, str]] = []
    raw_parts: list[str] = []
    title = Path(filename).stem

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        raw_parts.append(text)
        style_name = (para.style.name if para.style else "") or ""
        if style_name.startswith("Heading"):
            try:
                level = int(style_name.split()[-1])
            except ValueError:
                level = 1
            if level == 1 and title == Path(filename).stem:
                title = text
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, text))
        else:
            blocks.append(
                ParsedBlock(
                    content=text,
                    block_type="text",
                    heading_path=[h[1] for h in heading_stack] or [title],
                )
            )

    for table in doc.tables:
        rows: list[str] = []
        for idx, row in enumerate(table.rows):
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            rows.append("| " + " | ".join(cells) + " |")
            if idx == 0:
                rows.append("| " + " | ".join(["---"] * len(cells)) + " |")
        if rows:
            t_str = "\n".join(rows)
            raw_parts.append(t_str)
            blocks.append(
                ParsedBlock(
                    content=t_str,
                    block_type="table",
                    heading_path=[h[1] for h in heading_stack] or [title],
                )
            )

    return ParsedDocument(
        title=title,
        page_count=None,
        blocks=blocks,
        raw_text="\n\n".join(raw_parts),
    )


def parse_html(text: str, filename: str) -> ParsedDocument:
    soup = BeautifulSoup(text, "html.parser")
    title = soup.title.string.strip() if soup.title and soup.title.string else Path(filename).stem
    extracted = trafilatura.extract(text, include_tables=True, include_formatting=True)
    if extracted:
        parsed = parse_markdown(extracted, filename)
        parsed.title = title or parsed.title
        return parsed

    blocks: list[ParsedBlock] = []
    current_heading = title
    for elem in soup.find_all(["h1", "h2", "h3", "p", "pre", "table"]):
        txt = elem.get_text(" ", strip=True)
        if not txt:
            continue
        if elem.name in {"h1", "h2", "h3"}:
            current_heading = txt
        else:
            btype = "code" if elem.name == "pre" else "table" if elem.name == "table" else "text"
            blocks.append(ParsedBlock(content=txt, block_type=btype, heading_path=[current_heading]))
    return ParsedDocument(title=title, page_count=None, blocks=blocks, raw_text=soup.get_text("\n"))


def parse_json_or_csv(text: str, filename: str, ext: str) -> ParsedDocument:
    title = Path(filename).stem
    blocks: list[ParsedBlock] = []
    if ext == ".json":
        try:
            obj = json.loads(text)
            pretty = json.dumps(obj, indent=2)
            if isinstance(obj, dict):
                for key, val in obj.items():
                    blocks.append(
                        ParsedBlock(
                            content=f"{key}: {json.dumps(val, indent=2)}",
                            block_type="code",
                            heading_path=[title, str(key)],
                        )
                    )
            else:
                blocks.append(ParsedBlock(content=pretty, block_type="code", heading_path=[title]))
            return ParsedDocument(title=title, page_count=None, blocks=blocks, raw_text=pretty)
        except json.JSONDecodeError:
            pass
    elif ext == ".csv":
        reader = list(csv.reader(io.StringIO(text)))
        if reader:
            header = reader[0]
            md_rows = [
                "| " + " | ".join(header) + " |",
                "| " + " | ".join(["---"] * len(header)) + " |",
            ]
            for row in reader[1:]:
                md_rows.append("| " + " | ".join(row) + " |")
            table_str = "\n".join(md_rows)
            blocks.append(ParsedBlock(content=table_str, block_type="table", heading_path=[title]))
            return ParsedDocument(title=title, page_count=None, blocks=blocks, raw_text=table_str)

    blocks.append(ParsedBlock(content=text, block_type="text", heading_path=[title]))
    return ParsedDocument(title=title, page_count=None, blocks=blocks, raw_text=text)


def parse_code_ast(text: str, filename: str, ext: str) -> ParsedDocument:
    """Parse Python / JS / TS source files via Tree-sitter AST into symbol blocks."""
    from tree_sitter import Language, Parser

    lang_obj = None
    target_types: set[str] = set()
    if ext == ".py":
        import tree_sitter_python as tspython

        lang_obj = Language(tspython.language())
        target_types = {"function_definition", "class_definition", "decorated_definition"}
    elif ext in {".js", ".jsx", ".mjs"}:
        import tree_sitter_javascript as tsjs

        lang_obj = Language(tsjs.language())
        target_types = {"function_declaration", "class_declaration", "export_statement"}
    elif ext in {".ts", ".tsx"}:
        import tree_sitter_typescript as tsts

        lang_fn = tsts.language_tsx() if ext == ".tsx" else tsts.language_typescript()
        lang_obj = Language(lang_fn)
        target_types = {
            "function_declaration",
            "class_declaration",
            "interface_declaration",
            "type_alias_declaration",
            "export_statement",
        }

    if lang_obj is None:
        return ParsedDocument(
            title=filename,
            page_count=None,
            blocks=[ParsedBlock(content=text, block_type="code", heading_path=[filename])],
            raw_text=text,
        )

    parser = Parser(lang_obj)
    src_bytes = text.encode("utf-8")
    tree = parser.parse(src_bytes)
    root = tree.root_node

    blocks: list[ParsedBlock] = []
    preamble_lines: list[str] = []

    for child in root.children:
        snippet = src_bytes[child.start_byte : child.end_byte].decode("utf-8", errors="replace")
        if child.type in target_types:
            name_node = child.child_by_field_name("name")
            if name_node is None and child.type in {"decorated_definition", "export_statement"}:
                for sub in child.children:
                    sub_name = sub.child_by_field_name("name")
                    if sub_name is not None:
                        name_node = sub_name
                        break
            symbol_name = (
                src_bytes[name_node.start_byte : name_node.end_byte].decode("utf-8", errors="replace")
                if name_node
                else child.type
            )
            blocks.append(
                ParsedBlock(
                    content=snippet,
                    block_type="code_symbol",
                    heading_path=[filename, symbol_name],
                    start_offset=child.start_point[0] + 1,
                    end_offset=child.end_point[0] + 1,
                    metadata={
                        "symbol_name": symbol_name,
                        "node_type": child.type,
                        "file_path": filename,
                        "line_start": child.start_point[0] + 1,
                        "line_end": child.end_point[0] + 1,
                    },
                )
            )
        else:
            if snippet.strip():
                preamble_lines.append(snippet)

    if preamble_lines:
        blocks.insert(
            0,
            ParsedBlock(
                content="\n".join(preamble_lines),
                block_type="code",
                heading_path=[filename, "module_preamble"],
                metadata={"file_path": filename},
            ),
        )

    if not blocks:
        blocks.append(ParsedBlock(content=text, block_type="code", heading_path=[filename]))

    return ParsedDocument(title=filename, page_count=None, blocks=blocks, raw_text=text)


def parse_document(data: bytes, filename: str, mime_type: str = "") -> ParsedDocument:
    """Dispatch document bytes to the appropriate structure-preserving parser."""
    ext = Path(filename).suffix.lower()
    if ext == ".pdf" or mime_type == "application/pdf":
        return parse_pdf(data, filename)
    if ext == ".docx" or "wordprocessingml" in mime_type:
        return parse_docx(data, filename)

    text = data.decode("utf-8", errors="replace")
    if ext in {".md", ".markdown", ".mdx"} or mime_type in {"text/markdown", "text/x-markdown"}:
        return parse_markdown(text, filename)
    if ext in {".html", ".htm"} or mime_type == "text/html":
        return parse_html(text, filename)
    if ext in {".json", ".csv"} or mime_type in {"application/json", "text/csv"}:
        return parse_json_or_csv(text, filename, ext or ".json")
    if ext in {".py", ".js", ".jsx", ".mjs", ".ts", ".tsx"}:
        return parse_code_ast(text, filename, ext)

    # Plain text / other source code fallback
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    blocks = [
        ParsedBlock(content=p, block_type="text", heading_path=[Path(filename).stem])
        for p in paragraphs
    ] or [ParsedBlock(content=text, block_type="text", heading_path=[Path(filename).stem])]
    return ParsedDocument(title=Path(filename).stem, page_count=None, blocks=blocks, raw_text=text)
