"""生成阶段六合成样例资料（全部为自编合成内容，可公开）。

用法（在仓库根目录）::

    cd backend
    uv run python ..\\sample-data\\generate_samples.py

脚本只使用标准库 + python-docx，输出到 ``sample-data/public/{pdf,docx,markdown,txt}``。
重复运行会产生字节一致的 PDF / DOCX（固定元数据与内容）。
"""

from __future__ import annotations

import datetime
import io
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parent / "public"
SYNTHETIC_NOTE = "【合成数据】本文件为学脉通项目阶段六自编合成学习资料，不含任何真实个人或课程信息。"
CREATED = (2026, 12, 20, 0, 0, 0)


def _pdf_pages(pages: list[list[str]]) -> bytes:
    """用 UniGB-UCS2-H 字体构造可被 pypdf 提取中文文本的 PDF（固定内容，无时间戳）。"""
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


def _save_docx(path: Path, build: object) -> None:
    doc = Document()  # type: ignore[operator]
    build(doc)  # type: ignore[misc]
    core = doc.core_properties
    core.author = "学脉通合成样例"
    core.created = datetime.datetime(*CREATED)
    core.modified = datetime.datetime(*CREATED)
    buffer = io.BytesIO()
    doc.save(buffer)
    path.write_bytes(buffer.getvalue())


def build_pdf_foundation() -> bytes:
    pages = [
        [
            SYNTHETIC_NOTE,
            "课程：程序设计基础（2024-2025-1 学期）",
            "第1章 程序与变量",
            "程序是告诉计算机执行任务的一组有序指令。变量是程序中用来保存数据的命名存储位置。",
            "常见基本数据类型包括整数、浮点数、字符和布尔类型，不同语言的具体名称可能不同。",
            "在 C 语言中，int 表示整数，float 表示单精度浮点数，char 表示字符；在 Python 中变量不需要显式声明类型。",
        ],
        [
            "第2章 控制结构",
            "顺序、选择和循环是结构化程序设计的三种基本控制结构。",
            "if 语句根据条件选择执行分支，while 与 for 循环用于重复执行一段代码，循环必须设置合理的终止条件。",
            "数组是一组连续存储的同类型元素，下标通常从 0 开始，越界访问会导致未定义行为。",
        ],
        [
            "第3章 函数与算法初步",
            "函数把一段可复用的逻辑封装起来，通过参数接收输入并返回结果，合理划分函数可以降低程序复杂度。",
            "排序是把一组数据按某个关键字重新排列的过程。冒泡排序通过相邻元素比较交换逐步把较大元素移到末尾，其平均时间复杂度为 O(n^2)。",
            "算法的时间复杂度描述输入规模增长时运行时间的增长趋势，常见量级有 O(1)、O(log n)、O(n)、O(n log n)、O(n^2)。",
            "学习排序算法是后续数据结构课程中高效排序与查找的基础。",
        ],
    ]
    return _pdf_pages(pages)


def build_pdf_data_structures() -> bytes:
    pages = [
        [
            SYNTHETIC_NOTE,
            "课程：数据结构（2024-2025-2 学期）",
            "第1章 线性表、栈与队列",
            "线性表是具有相同数据类型元素的有限序列，顺序表使用连续内存，链表使用指针把分散的节点连接起来。",
            "栈是只允许在一端插入和删除的线性表，遵循后进先出原则；队列允许在一端插入、在另一端删除，遵循先进先出原则。",
            "栈常用于表达式求值与函数调用管理，队列常用于广度优先搜索和任务调度。",
        ],
        [
            "第2章 树与二叉树",
            "树是 n 个节点的有限集合，除根节点外每个节点有且仅有一个父节点。二叉树每个节点最多有两棵子树，并且有左右之分。",
            "二叉树的遍历方式包括前序遍历、中序遍历、后序遍历和层次遍历。前序遍历顺序为根节点、左子树、右子树，中序遍历为左子树、根节点、右子树。",
            "二叉搜索树要求左子树所有节点的关键字小于根节点，右子树所有节点的关键字大于根节点，因此在平衡时查找、插入、删除的平均时间复杂度为 O(log n)。",
            "当二叉搜索树退化为链表时，查找时间复杂度会退化为 O(n)，因此后续课程会引入平衡树与 B+ 树。",
        ],
        [
            "第3章 排序、查找与复杂度",
            "常见的内部排序包括插入排序、冒泡排序、选择排序、快速排序、归并排序和堆排序。快速排序平均时间复杂度为 O(n log n)，最坏情况下为 O(n^2)。",
            "归并排序稳定且时间复杂度稳定为 O(n log n)，但需要额外的辅助空间。堆排序借助堆这种完全二叉树结构在数组上原地完成。",
            "顺序查找的时间复杂度为 O(n)，对有序表的二分查找时间复杂度为 O(log n)。哈希表通过哈希函数把关键字映射到存储位置，平均查找复杂度接近 O(1)。",
            "排序与查找是程序设计基础课程中算法的延伸，也是数据库索引与查询优化的知识基础。",
        ],
    ]
    return _pdf_pages(pages)


MD_NOTES_V1 = f"""# 数据库原理笔记（第1版）

> {SYNTHETIC_NOTE}
> 课程：数据库原理（2025-2026-1 学期）

## 1. 关系模型与 SQL

关系模型用二维表表示数据，表中的一行称为元组，一列称为属性。关系模式是对关系的结构描述，主键用于唯一标识一个元组，外键用于建立表与表之间的联系。

SQL 是关系数据库的标准查询语言，主要包括数据定义（DDL）、数据操纵（DML）和数据控制（DCL）。常用的查询语句由 SELECT、FROM、WHERE、GROUP BY、ORDER BY 等子句组成。

```sql
SELECT student_no, name
FROM students
WHERE major = '计算机';
```

## 2. 规范化与范式

函数依赖描述属性之间的决定关系。第一范式要求属性不可再分，第二范式要求非主属性完全依赖于候选键，第三范式要求非主属性不传递依赖于候选键。

范式化的目的是减少数据冗余、避免插入、更新和删除异常，但过度规范化会增加查询时的连接次数，因此数据库设计需要在冗余控制与查询效率之间权衡。

## 3. 事务与并发

事务是数据库操作的基本单位，需要满足原子性、一致性、隔离性和持久性四个特性，通常简称为 ACID。

并发执行的事务可能出现脏读、不可重复读和幻读等问题，数据库通过锁机制和多版本并发控制来保证隔离性，并允许应用根据业务需求选择不同的事务隔离级别。

## 4. 索引初步

索引是帮助数据库快速定位数据的辅助结构，常见的索引实现包括 B 树、B+ 树和哈希索引。在经常出现在查询条件中的列上建立索引可以加快查询，但会降低写入速度并占用额外存储空间。

## 5. 与其他课程的关联

程序设计基础中的循环与数组是理解数据库查询执行过程的基础；数据结构中的树与排序查找算法会直接应用到索引结构和查询优化中。
"""

MD_NOTES_V2 = f"""# 数据库原理笔记（第2版）

> {SYNTHETIC_NOTE}
> 课程：数据库原理（2025-2026-1 学期）

## 1. 关系模型与 SQL

关系模型用二维表表示数据，表中的一行称为元组，一列称为属性。关系模式是对关系的结构描述，主键用于唯一标识一个元组，外键用于建立表与表之间的联系。

SQL 是关系数据库的标准查询语言，主要包括数据定义（DDL）、数据操纵（DML）和数据控制（DCL）。常用的查询语句由 SELECT、FROM、WHERE、GROUP BY、ORDER BY 等子句组成。现代关系数据库还支持窗口函数和公用表表达式。

```sql
SELECT student_no, name, major
FROM students
WHERE major = '计算机'
ORDER BY student_no;
```

## 2. 规范化与范式

函数依赖描述属性之间的决定关系。第一范式要求属性不可再分，第二范式要求非主属性完全依赖于候选键，第三范式要求非主属性不传递依赖于候选键。

范式化的目的是减少数据冗余、避免插入、更新和删除异常，但过度规范化会增加查询时的连接次数，因此数据库设计需要在冗余控制与查询效率之间权衡。巴斯范式 BCNF 进一步要求每个非平凡函数依赖的决定因素必须是该关系模式的超键（Superkey）。也就是说，对于关系模式中的每一个非平凡函数依赖 X→Y，X 都必须是该关系模式的超键；候选键是最小超键，但超键不一定是候选键。

## 3. 事务与并发（补充隔离级别）

事务是数据库操作的基本单位，需要满足原子性、一致性、隔离性和持久性四个特性，通常简称为 ACID。

并发执行的事务可能出现脏读、不可重复读和幻读等问题，数据库通过锁机制和多版本并发控制来保证隔离性。读未提交允许脏读，读已提交只读取已提交的数据，可重复读在同一事务中多次读取结果一致，串行化提供最高隔离性但并发度最低。

## 4. 索引与查询优化（第2版扩展）

索引是帮助数据库快速定位数据的辅助结构，常见的索引实现包括 B 树、B+ 树和哈希索引。B+ 树的非叶子节点只存储键和指针，所有数据记录存储在叶子节点，叶子节点之间通过指针连接形成有序链表，因此适合范围查询和排序。

在经常出现在查询条件中的列上建立索引可以加快查询，但会降低写入速度并占用额外存储空间。联合索引遵循最左前缀匹配原则；覆盖索引可以直接从索引返回查询所需列，避免回表查询。

查询优化器根据统计信息估计不同执行计划的代价，选择连接顺序与访问方式。常见的优化手段包括合理使用索引、避免在索引列上使用函数、用 EXISTS 替代部分 IN 子查询以及减少不必要的排序。

## 5. 与其他课程的关联

程序设计基础中的循环与数组是理解数据库查询执行过程的基础；数据结构中的树、排序与查找算法会直接应用到索引结构和查询优化中。树形索引 B+ 树是对二叉树查找结构的一种工程化改进，这一点在数据结构课程的二叉搜索树章节中已有铺垫。
"""

MD_SIMILAR_NOT_VERSION = f"""# 数据库原理易混概念辨析（习题课）

> {SYNTHETIC_NOTE}
> 课程：数据库原理（2025-2026-1 学期）

本文件用于区分数据库原理中容易混淆的概念，不是笔记的另一版本，内容侧重概念对比与练习。

关系模型用二维表表示数据，表中的一行称为元组，一列称为属性。关系模式是对关系的结构描述，主键用于唯一标识一个元组，外键用于建立表与表之间的联系。

SQL 是关系数据库的标准查询语言，主要包括数据定义（DDL）、数据操纵（DML）和数据控制（DCL）。常见的查询语句由 SELECT、FROM、WHERE、GROUP BY、ORDER BY 等子句组成。

容易混淆点一：主键与外键。主键保证本表元组的唯一性，外键保证引用完整性，外键的值可以为空，也可以引用另一表的候选键或主键。

容易混淆点二：第二范式与第三范式。第一范式要求属性不可再分，第二范式要求非主属性完全依赖于候选键，第三范式要求非主属性不传递依赖于候选键，范式化的目的是减少数据冗余、避免插入、更新和删除异常。

容易混淆点三：事务的原子性与一致性。原子性强调事务内操作要么全部提交要么全部回滚，一致性强调事务执行前后数据库都满足完整性约束，隔离性强调并发事务互不干扰，持久性强调提交后的结果不会丢失。
"""

TXT_FOUNDATION_NOTES = f"""{SYNTHETIC_NOTE}
课程：程序设计基础（2024-2025-1 学期）

第1章 变量与控制结构

变量是程序中用来保存数据的命名存储位置。基本数据类型包括整数、浮点数、字符和布尔类型。
使用 if 语句可以实现选择结构，使用 while 与 for 循环可以实现重复执行，循环必须设置合理的终止条件。
数组是一组连续存储的同类型元素，下标通常从 0 开始，越界访问会导致未定义行为。

第2章 函数与数组

函数把可复用的逻辑封装起来，通过参数接收输入并返回结果，合理划分函数可以降低程序复杂度。
排序是把一组数据按某个关键字重新排列的过程。冒泡排序通过相邻元素比较交换逐步把较大元素移到末尾，平均时间复杂度为 O(n^2)。

第3章 算法初步与后续课程衔接

算法的时间复杂度描述输入规模增长时运行时间的增长趋势，常见量级有 O(1)、O(log n)、O(n)、O(n log n)、O(n^2)。
学习排序算法是后续数据结构课程中高效排序与查找的基础；数据结构课程会进一步介绍快速排序、归并排序和堆排序及其适用场景。
"""


def _build_foundation_docx(doc: Document) -> None:
    doc.add_paragraph(SYNTHETIC_NOTE)
    doc.add_heading("2024-2025-2 数据结构实验指导", level=1)
    doc.add_heading("实验一 线性表、栈与队列", level=2)
    doc.add_paragraph("线性表是具有相同数据类型元素的有限序列，顺序表使用连续内存，链表使用指针把分散的节点连接起来。")
    doc.add_paragraph("栈遵循后进先出原则，队列遵循先进先出原则。请分别用数组和链表实现栈与队列，并分析入栈、出栈、入队、出队操作的时间复杂度。")
    doc.add_paragraph("栈的基本操作与复杂度", style="List Bullet")
    doc.add_paragraph("队列的基本操作与复杂度", style="List Bullet")
    table = doc.add_table(rows=4, cols=3)
    rows = [
        ["结构", "入队/入栈", "出队/出栈"],
        ["数组栈", "O(1) 均摊", "O(1)"],
        ["链栈", "O(1)", "O(1)"],
        ["循环队列", "O(1)", "O(1)"],
    ]
    for r, values in enumerate(rows):
        for c, value in enumerate(values):
            table.cell(r, c).text = value
    doc.add_heading("实验二 二叉树的遍历", level=2)
    doc.add_paragraph("二叉树每个节点最多有两棵子树。请实现前序、中序、后序与层次遍历，并输出给定二叉树的遍历序列。")
    doc.add_paragraph("前序遍历顺序为根节点、左子树、右子树，中序遍历为左子树、根节点、右子树。")


def _build_database_docx(doc: Document) -> None:
    doc.add_paragraph(SYNTHETIC_NOTE)
    doc.add_heading("2025-2026-1 数据库原理作业说明", level=1)
    doc.add_heading("作业一 关系模型与 SQL", level=2)
    doc.add_paragraph("关系模型用二维表表示数据，表中的一行称为元组，一列称为属性。请根据给定的学生选课需求设计关系模式，写出主键与外键。")
    doc.add_paragraph("使用 SELECT 语句完成以下查询：按专业统计学生人数；查询选修了数据库课程的学生姓名。")
    table = doc.add_table(rows=3, cols=2)
    rows = [["表名", "说明"], ["students", "学生信息表"], ["courses", "课程信息表"]]
    for r, values in enumerate(rows):
        for c, value in enumerate(values):
            table.cell(r, c).text = value
    doc.add_heading("作业二 范式与事务", level=2)
    doc.add_paragraph("第一范式要求属性不可再分，第二范式要求非主属性完全依赖于候选键，第三范式要求非主属性不传递依赖于候选键。")
    doc.add_paragraph("事务需要满足原子性、一致性、隔离性和持久性，请结合实际场景说明并发事务可能出现的脏读、不可重复读与幻读问题。")


def _write_utf8_lf(path: Path, text: str) -> None:
    """Write deterministic UTF-8/LF bytes on every platform.

    ``Path.write_text`` uses the platform newline default and turns LF into
    CRLF on Windows, changing the frozen text fingerprints. The text constants
    already contain their intended single trailing newline; write their UTF-8
    bytes directly so no newline translation takes place.
    """
    path.write_bytes(text.encode("utf-8"))


def main(root: Path | None = None) -> None:
    target_root = Path(root) if root is not None else ROOT
    for sub in ("pdf", "docx", "markdown", "txt"):
        (target_root / sub).mkdir(parents=True, exist_ok=True)

    (target_root / "pdf" / "2024-2025-1_程序设计基础_讲义_01.pdf").write_bytes(build_pdf_foundation())
    (target_root / "pdf" / "2024-2025-2_数据结构_课件_01.pdf").write_bytes(
        build_pdf_data_structures()
    )
    # 完全重复文件：与上一文件字节一致、文件名不同（序列 02），用于精确重复识别测试
    duplicate_pdf = build_pdf_data_structures()
    (target_root / "pdf" / "2024-2025-2_数据结构_课件_02.pdf").write_bytes(duplicate_pdf)

    _save_docx(
        target_root / "docx" / "2024-2025-2_数据结构_实验指导_01.docx",
        _build_foundation_docx,
    )
    _save_docx(
        target_root / "docx" / "2025-2026-1_数据库原理_作业说明_01.docx",
        _build_database_docx,
    )

    _write_utf8_lf(
        target_root / "markdown" / "2025-2026-1_数据库原理_笔记_01.md", MD_NOTES_V1
    )
    _write_utf8_lf(
        target_root / "markdown" / "2025-2026-1_数据库原理_笔记_02.md", MD_NOTES_V2
    )
    _write_utf8_lf(
        target_root / "markdown" / "2025-2026-1_数据库原理_易混概念辨析_01.md",
        MD_SIMILAR_NOT_VERSION,
    )

    _write_utf8_lf(
        target_root / "txt" / "2024-2025-1_程序设计基础_笔记_01.txt",
        TXT_FOUNDATION_NOTES,
    )
    # 完全重复文件：字节一致、文件名不同（序列 02）
    _write_utf8_lf(
        target_root / "txt" / "2024-2025-1_程序设计基础_笔记_02.txt",
        TXT_FOUNDATION_NOTES,
    )

    print("sample-data generated under", target_root)


if __name__ == "__main__":
    main()
