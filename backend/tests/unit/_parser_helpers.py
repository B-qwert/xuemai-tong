"""解析器测试辅助：动态生成安全的合成文件（不依赖仓库二进制样例）。"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from docx import Document


def build_pdf(pages: list[list[str]]) -> bytes:
    """生成一个可被 pypdf 提取文本的合成 PDF。

    Args:
        pages: 每页的行列表（字符串，按行写入）。
    """
    objects: dict[int, bytes] = {}

    def content_stream(lines: list[str]) -> bytes:
        operations: list[str] = []
        y = 800
        for line in lines:
            if line:
                encoded = line.encode("utf-16-be").hex().upper()
                operations.append(f"BT /F1 12 Tf 50 {y} Td <{encoded}> Tj ET")
            y -= 20
        return "\n".join(operations).encode("ascii")

    page_entries: list[tuple[int, int, bytes]] = []
    next_id = 5
    for lines in pages:
        content = content_stream(lines)
        page_id, content_id = next_id, next_id + 1
        next_id += 2
        page_entries.append((page_id, content_id, content))

    kids = " ".join(f"{page_id} 0 R" for page_id, _, _ in page_entries)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_entries)} >>".encode()
    objects[3] = (
        b"<< /Type /Font /Subtype /Type0 /BaseFont /SimSun "
        b"/Encoding /UniGB-UCS2-H /DescendantFonts [4 0 R] >>"
    )
    objects[4] = (
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /SimSun "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 4 >> /DW 1000 >>"
    )
    for page_id, content_id, content in page_entries:
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode()
        objects[content_id] = (
            b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for obj_id in range(1, max(objects) + 1):
        offsets[obj_id] = len(out)
        out += f"{obj_id} 0 obj\n".encode() + objects[obj_id] + b"\nendobj\n"
    xref_offset = len(out)
    count = max(objects) + 1
    out += f"xref\n0 {count}\n".encode()
    out += b"0000000000 65535 f \n"
    for obj_id in range(1, count):
        out += f"{offsets[obj_id]:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n").encode()
    return bytes(out)


def build_pdf_no_text() -> bytes:
    """生成不含任何文本层的空白页 PDF（模拟扫描件）。"""
    objects: dict[int, bytes] = {}
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[2] = b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
    objects[3] = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << >> >>"
    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for obj_id in range(1, 4):
        offsets[obj_id] = len(out)
        out += f"{obj_id} 0 obj\n".encode() + objects[obj_id] + b"\nendobj\n"
    xref_offset = len(out)
    out += b"xref\n0 4\n" + b"0000000000 65535 f \n"
    for obj_id in range(1, 4):
        out += f"{offsets[obj_id]:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n").encode()
    return bytes(out)


def build_encrypted_pdf() -> bytes:
    """生成用密码加密的 PDF（空密码无法解密）。"""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(build_pdf([["Secret page content"]])))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(user_password="owner-secret", owner_password="owner-secret")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def build_docx_bytes() -> bytes:
    """生成包含标题、段落、列表、表格的合成 DOCX。"""
    doc = Document()
    doc.add_heading("第3章 树", level=1)
    doc.add_paragraph("树是一种非线性的数据结构。")
    doc.add_heading("二叉树", level=2)
    doc.add_paragraph("二叉树每个节点最多有两个子树。")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "名称"
    table.cell(0, 1).text = "特点"
    table.cell(1, 0).text = "前序遍历"
    table.cell(1, 1).text = "根-左-右"
    doc.add_paragraph("列表项一", style="List Bullet")
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def write_file(path: Path, content: bytes) -> Path:
    """把字节写入临时文件并返回路径。"""
    path.write_bytes(content)
    return path


def build_zip_bytes() -> bytes:
    """一个普通 zip 文件（不是 DOCX）内容，用于魔数/损坏测试。"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("x.txt", "not a docx")
    return buffer.getvalue()
