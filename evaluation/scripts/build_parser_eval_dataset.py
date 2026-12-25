"""构建阶段六「解析模块评估问题样例」（datasets/v1，草案，待双人标注）。

背景：evaluation/README.md 规定正式数据集必须双人独立标注后冻结。
本脚本只生成**查询草案与段落级证据**（expected evidence 指向样例原文段落），
不生成任何检索/引用实验结果，也不覆盖阶段五结果文件。

用法（在仓库根目录）::

    cd backend
    uv run python ..\\evaluation\\scripts\\build_parser_eval_dataset.py
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from app.parsers.base import ParsedDocument
from app.parsers.registry import parse_file

PUBLIC = REPO / "sample-data" / "public"
OUT = REPO / "evaluation" / "datasets" / "v1"

#: 样例文档编号 → (相对 sample-data 的路径, 课程, 学期)
DOCUMENTS: dict[str, tuple[str, str, str]] = {
    "D01": ("pdf/2024-2025-1_程序设计基础_讲义_01.pdf", "程序设计基础", "2024-2025-1"),
    "D02": ("pdf/2024-2025-2_数据结构_课件_01.pdf", "数据结构", "2024-2025-2"),
    "D03": ("pdf/2024-2025-2_数据结构_课件_02.pdf", "数据结构", "2024-2025-2"),
    "D04": ("docx/2024-2025-2_数据结构_实验指导_01.docx", "数据结构", "2024-2025-2"),
    "D05": (
        "docx/2025-2026-1_数据库原理_作业说明_01.docx",
        "数据库原理",
        "2025-2026-1",
    ),
    "D06": ("markdown/2025-2026-1_数据库原理_笔记_01.md", "数据库原理", "2025-2026-1"),
    "D07": ("markdown/2025-2026-1_数据库原理_笔记_02.md", "数据库原理", "2025-2026-1"),
    "D08": (
        "markdown/2025-2026-1_数据库原理_易混概念辨析_01.md",
        "数据库原理",
        "2025-2026-1",
    ),
    "D09": ("txt/2024-2025-1_程序设计基础_笔记_01.txt", "程序设计基础", "2024-2025-1"),
    "D10": ("txt/2024-2025-1_程序设计基础_笔记_02.txt", "程序设计基础", "2024-2025-1"),
}


@dataclass
class Evidence:
    doc_id: str
    quote: str
    grade: int = 2


@dataclass
class QueryDraft:
    id: str
    query: str
    type: str
    course: list[str]
    semester: list[str]
    expected_concepts: list[str] = field(default_factory=list)
    expected_answer_points: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    notes: str = ""


def _q(
    qid: str,
    query: str,
    qtype: str,
    courses: list[str],
    semesters: list[str],
    concepts: list[str],
    points: list[str],
    evidence: list[Evidence],
    notes: str = "",
) -> QueryDraft:
    return QueryDraft(
        id=qid,
        query=query,
        type=qtype,
        course=courses,
        semester=semesters,
        expected_concepts=concepts,
        expected_answer_points=points,
        evidence=evidence,
        notes=notes,
    )


QUERIES: list[QueryDraft] = [
    # ---------------- cross_semester (13) ----------------
    _q(
        "q001",
        "程序设计基础课程中的冒泡排序平均时间复杂度是多少？数据结构课程又介绍了哪些更高效的排序算法？",
        "cross_semester",
        ["程序设计基础", "数据结构"],
        ["2024-2025-1", "2024-2025-2"],
        ["冒泡排序", "时间复杂度", "快速排序", "归并排序", "堆排序"],
        ["冒泡排序平均时间复杂度 O(n^2)", "数据结构课程介绍快速排序、归并排序、堆排序"],
        [
            Evidence(
                "D01",
                "冒泡排序通过相邻元素比较交换逐步把较大元素移到末尾，其平均时间复杂度为 O(n^2)。",
            ),
            Evidence(
                "D02",
                "常见的内部排序包括插入排序、冒泡排序、选择排序、快速排序、归并排序和堆排序。",
            ),
        ],
        "跨学期：程序设计基础 → 数据结构",
    ),
    _q(
        "q002",
        "程序设计基础里数组是怎么描述的？数据结构课程中的线性表又分为哪两种存储方式？",
        "cross_semester",
        ["程序设计基础", "数据结构"],
        ["2024-2025-1", "2024-2025-2"],
        ["数组", "线性表", "顺序表", "链表"],
        [
            "数组是连续存储的同类型元素，下标从 0 开始",
            "线性表分顺序表与链表，顺序表连续内存、链表用指针连接",
        ],
        [
            Evidence(
                "D01",
                "数组是一组连续存储的同类型元素，下标通常从 0 开始，越界访问会导致未定义行为。",
            ),
            Evidence(
                "D02",
                "线性表是具有相同数据类型元素的有限序列，顺序表使用连续内存，链表使用指针把分散的节点连接起来。",
            ),
        ],
        "跨学期：数组概念延伸到线性表",
    ),
    _q(
        "q003",
        "数据结构中二叉搜索树在平衡时的查找复杂度是多少？数据库索引为什么更青睐 B+ 树这种结构？",
        "cross_semester",
        ["数据结构", "数据库原理"],
        ["2024-2025-2", "2025-2026-1"],
        ["二叉搜索树", "B+ 树", "索引", "范围查询"],
        [
            "二叉搜索树平衡时 O(log n)、退化时 O(n)",
            "B+ 树非叶节点存键和指针、叶子节点成有序链表，适合范围查询和排序",
        ],
        [
            Evidence(
                "D02",
                "二叉搜索树要求左子树所有节点的关键字小于根节点，右子树所有节点的关键字大于根节点，因此在平衡时查找、插入、删除的平均时间复杂度为 O(log n)。",
            ),
            Evidence(
                "D07",
                "B+ 树的非叶子节点只存储键和指针，所有数据记录存储在叶子节点，叶子节点之间通过指针连接形成有序链表，因此适合范围查询和排序。",
            ),
        ],
        "跨学期：数据结构 → 数据库索引",
    ),
    _q(
        "q004",
        "时间复杂度这个概念在程序设计基础里描述的是什么？在数据结构课程里又用来分析哪些算法的效率？",
        "cross_semester",
        ["程序设计基础", "数据结构"],
        ["2024-2025-1", "2024-2025-2"],
        ["时间复杂度", "排序算法", "查找"],
        [
            "时间复杂度描述输入规模增长时运行时间的增长趋势",
            "用于分析排序与查找算法的效率（快排 O(n log n)、二分查找 O(log n) 等）",
        ],
        [
            Evidence(
                "D01",
                "算法的时间复杂度描述输入规模增长时运行时间的增长趋势，常见量级有 O(1)、O(log n)、O(n)、O(n log n)、O(n^2)。",
            ),
            Evidence(
                "D02", "快速排序平均时间复杂度为 O(n log n)，最坏情况下为 O(n^2)。"
            ),
        ],
        "跨学期：复杂度概念贯穿两门课",
    ),
    _q(
        "q005",
        "程序设计基础里的函数调用与数据结构中的栈有什么关联？数据结构对栈的操作原则是如何定义的？",
        "cross_semester",
        ["程序设计基础", "数据结构"],
        ["2024-2025-1", "2024-2025-2"],
        ["栈", "后进先出", "函数调用"],
        ["栈常用于函数调用管理", "栈只在一端插入删除，遵循后进先出原则"],
        [
            Evidence(
                "D02",
                "栈常用于表达式求值与函数调用管理，队列常用于广度优先搜索和任务调度。",
            ),
            Evidence(
                "D02",
                "栈是只允许在一端插入和删除的线性表，遵循后进先出原则；队列允许在一端插入、在另一端删除，遵循先进先出原则。",
            ),
            Evidence(
                "D01",
                "函数把一段可复用的逻辑封装起来，通过参数接收输入并返回结果，合理划分函数可以降低程序复杂度。",
                grade=1,
            ),
        ],
        "跨学期：函数与栈的调用管理",
    ),
    _q(
        "q006",
        "程序设计基础讲义为什么说学习排序算法是后续数据结构课程的基础？数据结构课程第3章具体讲了什么？",
        "cross_semester",
        ["程序设计基础", "数据结构"],
        ["2024-2025-1", "2024-2025-2"],
        ["排序", "快速排序", "归并排序", "堆排序", "二分查找"],
        [
            "排序算法是数据结构课程中高效排序与查找的基础",
            "数据结构第3章讲排序、查找与复杂度",
        ],
        [
            Evidence("D01", "学习排序算法是后续数据结构课程中高效排序与查找的基础。"),
            Evidence("D02", "第3章 排序、查找与复杂度"),
        ],
        "跨学期：课程衔接的原话依据",
    ),
    _q(
        "q007",
        "数据库原理笔记提到哪些先前课程的知识是数据库索引与查询优化的基础？",
        "cross_semester",
        ["程序设计基础", "数据结构", "数据库原理"],
        ["2024-2025-1", "2024-2025-2", "2025-2026-1"],
        ["循环", "数组", "树", "排序", "查找", "查询优化"],
        [
            "程序设计基础的循环与数组是理解查询执行过程的基础",
            "数据结构的树、排序与查找算法应用到索引结构和查询优化",
        ],
        [
            Evidence(
                "D07",
                "程序设计基础中的循环与数组是理解数据库查询执行过程的基础；数据结构中的树、排序与查找算法会直接应用到索引结构和查询优化中。",
            ),
            Evidence(
                "D02",
                "排序与查找是程序设计基础课程中算法的延伸，也是数据库索引与查询优化的知识基础。",
                grade=1,
            ),
        ],
        "跨学期：三门课知识脉络",
    ),
    _q(
        "q008",
        "从程序设计基础到数据结构，排序与查找相关的时间复杂度都有哪些量级？",
        "cross_semester",
        ["程序设计基础", "数据结构"],
        ["2024-2025-1", "2024-2025-2"],
        ["时间复杂度", "快速排序", "二分查找"],
        [
            "常见量级 O(1)、O(log n)、O(n)、O(n log n)、O(n^2)",
            "快速排序平均 O(n log n)、二分查找 O(log n)",
        ],
        [
            Evidence("D01", "常见量级有 O(1)、O(log n)、O(n)、O(n log n)、O(n^2)。"),
            Evidence(
                "D02",
                "顺序查找的时间复杂度为 O(n)，对有序表的二分查找时间复杂度为 O(log n)。",
            ),
        ],
        "跨学期：复杂度量级复现",
    ),
    _q(
        "q009",
        "数据库笔记第2版中 B+ 树的结构特征，与数据结构课程中的二叉搜索树有什么异同？",
        "cross_semester",
        ["数据结构", "数据库原理"],
        ["2024-2025-2", "2025-2026-1"],
        ["B+ 树", "二叉搜索树", "索引"],
        [
            "二叉搜索树每个节点最多两棵子树",
            "B+ 树非叶节点只存键和指针、叶子节点形成有序链表",
        ],
        [
            Evidence("D02", "二叉树每个节点最多有两棵子树，并且有左右之分。"),
            Evidence(
                "D07",
                "B+ 树的非叶子节点只存储键和指针，所有数据记录存储在叶子节点，叶子节点之间通过指针连接形成有序链表，因此适合范围查询和排序。",
            ),
        ],
        "跨学期：树结构演化为索引结构",
    ),
    _q(
        "q010",
        "数据结构中二叉搜索树退化为链表后查找复杂度会怎样？数据库课程为何要引入平衡树与 B+ 树？",
        "cross_semester",
        ["数据结构", "数据库原理"],
        ["2024-2025-2", "2025-2026-1"],
        ["二叉搜索树", "B+ 树", "时间复杂度"],
        ["退化时查找复杂度 O(n)", "后续课程引入平衡树与 B+ 树以避免退化"],
        [
            Evidence(
                "D02",
                "当二叉搜索树退化为链表时，查找时间复杂度会退化为 O(n)，因此后续课程会引入平衡树与 B+ 树。",
            ),
            Evidence("D07", "常见的索引实现包括 B 树、B+ 树和哈希索引。"),
        ],
        "跨学期：退化问题与索引结构",
    ),
    _q(
        "q011",
        "数据结构课程中的二分查找与数据库笔记第2版讲到的索引查询优化之间有什么联系？",
        "cross_semester",
        ["数据结构", "数据库原理"],
        ["2024-2025-2", "2025-2026-1"],
        ["二分查找", "索引", "查询优化"],
        [
            "二分查找对有序表时间复杂度 O(log n)",
            "查询优化器根据统计信息选择执行计划，合理使用索引",
        ],
        [
            Evidence(
                "D02",
                "顺序查找的时间复杂度为 O(n)，对有序表的二分查找时间复杂度为 O(log n)。",
            ),
            Evidence(
                "D07",
                "查询优化器根据统计信息估计不同执行计划的代价，选择连接顺序与访问方式。",
            ),
        ],
        "跨学期：有序查找 → 索引优化",
    ),
    _q(
        "q012",
        "程序设计基础笔记（TXT）与 PDF 讲义中都讲了冒泡排序，二者对冒泡排序的描述是否一致？",
        "cross_semester",
        ["程序设计基础", "数据结构"],
        ["2024-2025-1", "2024-2025-2"],
        ["冒泡排序", "时间复杂度", "归并排序"],
        ["冒泡排序平均 O(n^2)", "TXT 笔记提到后续数据结构课程会介绍快速、归并、堆排序"],
        [
            Evidence(
                "D09",
                "冒泡排序通过相邻元素比较交换逐步把较大元素移到末尾，平均时间复杂度为 O(n^2)。",
            ),
            Evidence(
                "D01",
                "冒泡排序通过相邻元素比较交换逐步把较大元素移到末尾，其平均时间复杂度为 O(n^2)。",
            ),
            Evidence(
                "D02",
                "归并排序稳定且时间复杂度稳定为 O(n log n)，但需要额外的辅助空间。",
                grade=1,
            ),
        ],
        "跨学期：同上概念在 PDF 与 TXT 复现",
    ),
    _q(
        "q013",
        "数据库原理 SQL 查询与程序设计基础中的循环、数组有什么关系？",
        "cross_semester",
        ["程序设计基础", "数据库原理"],
        ["2024-2025-1", "2025-2026-1"],
        ["SQL", "循环", "数组", "查询执行"],
        [
            "程序设计基础的循环与数组是理解数据库查询执行过程的基础",
            "SELECT 语句用于从表中选择列",
        ],
        [
            Evidence(
                "D07",
                "程序设计基础中的循环与数组是理解数据库查询执行过程的基础；数据结构中的树、排序与查找算法会直接应用到索引结构和查询优化中。",
            ),
            Evidence(
                "D06",
                "常用的查询语句由 SELECT、FROM、WHERE、GROUP BY、ORDER BY 等子句组成。",
            ),
        ],
        "跨学期：程序设计基础 → 数据库",
    ),
    # ---------------- multi_hop (7) ----------------
    _q(
        "q014",
        "数据库原理笔记第1版与第2版在索引章节分别讲了什么？第2版新增了哪些内容？",
        "multi_hop",
        ["数据库原理"],
        ["2025-2026-1"],
        ["索引", "B+ 树", "覆盖索引", "最左前缀"],
        [
            "第1版介绍 B 树/B+ 树/哈希索引及索引的利弊",
            "第2版扩展 B+ 树结构、联合索引最左前缀、覆盖索引、查询优化器",
        ],
        [
            Evidence(
                "D06",
                "索引是帮助数据库快速定位数据的辅助结构，常见的索引实现包括 B 树、B+ 树和哈希索引。",
            ),
            Evidence(
                "D07",
                "联合索引遵循最左前缀匹配原则；覆盖索引可以直接从索引返回查询所需列，避免回表查询。",
            ),
        ],
        "需要区分笔记 v1 与 v2",
    ),
    _q(
        "q015",
        "事务需要满足哪四个特性？并发执行的事务可能出现哪些问题？",
        "multi_hop",
        ["数据库原理"],
        ["2025-2026-1"],
        ["事务", "ACID", "脏读", "不可重复读", "幻读"],
        ["原子性、一致性、隔离性、持久性", "脏读、不可重复读、幻读"],
        [
            Evidence(
                "D06",
                "事务是数据库操作的基本单位，需要满足原子性、一致性、隔离性和持久性四个特性，通常简称为 ACID。",
            ),
            Evidence(
                "D06",
                "并发执行的事务可能出现脏读、不可重复读和幻读等问题，数据库通过锁机制和多版本并发控制来保证隔离性，并允许应用根据业务需求选择不同的事务隔离级别。",
            ),
            Evidence("D08", "容易混淆点三：事务的原子性与一致性。", grade=1),
        ],
        "跨段落：ACID + 并发问题",
    ),
    _q(
        "q016",
        "范式化的目的是什么？过度规范化会带来什么代价？",
        "multi_hop",
        ["数据库原理"],
        ["2025-2026-1"],
        ["范式", "函数依赖", "数据冗余"],
        ["减少数据冗余、避免插入/更新/删除异常", "过度规范化增加查询时连接次数"],
        [
            Evidence(
                "D06",
                "范式化的目的是减少数据冗余、避免插入、更新和删除异常，但过度规范化会增加查询时的连接次数，因此数据库设计需要在冗余控制与查询效率之间权衡。",
            ),
        ],
        "同一段落包含目的与代价",
    ),
    _q(
        "q017",
        "数据库原理作业要求学生完成哪些 SQL 查询？涉及哪些数据表？",
        "multi_hop",
        ["数据库原理"],
        ["2025-2026-1"],
        ["SQL", "SELECT", "students", "courses"],
        [
            "按专业统计学生人数；查询选修数据库课程的学生姓名",
            "涉及 students 与 courses 表",
        ],
        [
            Evidence(
                "D05",
                "使用 SELECT 语句完成以下查询：按专业统计学生人数；查询选修了数据库课程的学生姓名。",
            ),
            Evidence("D05", "students"),
            Evidence("D05", "courses"),
        ],
        "DOCX 表格定位（students/courses）",
    ),
    _q(
        "q018",
        "数据库笔记第2版在查询优化方面给出了哪些具体建议？",
        "multi_hop",
        ["数据库原理"],
        ["2025-2026-1"],
        ["查询优化器", "索引", "EXISTS", "排序"],
        [
            "合理使用索引、避免在索引列上使用函数、用 EXISTS 替代部分 IN 子查询、减少不必要排序",
            "覆盖索引避免回表、联合索引最左前缀",
        ],
        [
            Evidence(
                "D07",
                "常见的优化手段包括合理使用索引、避免在索引列上使用函数、用 EXISTS 替代部分 IN 子查询以及减少不必要的排序。",
            ),
            Evidence(
                "D07",
                "联合索引遵循最左前缀匹配原则；覆盖索引可以直接从索引返回查询所需列，避免回表查询。",
                grade=1,
            ),
        ],
        "多段合并",
    ),
    _q(
        "q019",
        "数据结构实验指导中的复杂度表格比较了哪些结构的入队/入栈与出队/出栈复杂度？",
        "multi_hop",
        ["数据结构"],
        ["2024-2025-2"],
        ["数组栈", "链栈", "循环队列", "复杂度"],
        [
            "数组栈、链栈、循环队列三类结构的入队/入栈与出队/出栈复杂度均为 O(1)（数组栈入栈 O(1) 均摊）"
        ],
        [
            Evidence("D04", "结构"),
            Evidence("D04", "数组栈"),
            Evidence("D04", "链栈"),
            Evidence("D04", "循环队列"),
        ],
        "表格单元格定位",
    ),
    _q(
        "q020",
        "二叉搜索树在平衡时和退化时查找复杂度分别是多少？B+ 树为什么适合范围查询？",
        "multi_hop",
        ["数据结构", "数据库原理"],
        ["2024-2025-2", "2025-2026-1"],
        ["二叉搜索树", "B+ 树", "时间复杂度", "范围查询"],
        ["平衡 O(log n)、退化 O(n)", "B+ 树叶子节点成有序链表，适合范围查询和排序"],
        [
            Evidence(
                "D02", "因此在平衡时查找、插入、删除的平均时间复杂度为 O(log n)。"
            ),
            Evidence("D02", "当二叉搜索树退化为链表时，查找时间复杂度会退化为 O(n)"),
            Evidence(
                "D07", "叶子节点之间通过指针连接形成有序链表，因此适合范围查询和排序。"
            ),
        ],
        "跨文档多段",
    ),
    # ---------------- single_hop (13) ----------------
    _q(
        "q021",
        "程序设计基础讲义第3页讲了哪些内容？",
        "single_hop",
        ["程序设计基础"],
        ["2024-2025-1"],
        ["函数", "排序", "时间复杂度"],
        [
            "第3页包含第3章 函数与算法初步、函数封装、冒泡排序 O(n^2)、复杂度量级、排序是数据结构基础"
        ],
        [
            Evidence("D01", "第3章 函数与算法初步"),
            Evidence(
                "D01",
                "函数把一段可复用的逻辑封装起来，通过参数接收输入并返回结果，合理划分函数可以降低程序复杂度。",
                grade=1,
            ),
        ],
        "来源定位：PDF 第3页",
    ),
    _q(
        "q022",
        "数据结构课件中栈和队列分别遵循什么原则？",
        "single_hop",
        ["数据结构"],
        ["2024-2025-2"],
        ["栈", "队列", "后进先出", "先进先出"],
        ["栈后进先出，队列先进先出"],
        [
            Evidence(
                "D02",
                "栈是只允许在一端插入和删除的线性表，遵循后进先出原则；队列允许在一端插入、在另一端删除，遵循先进先出原则。",
            ),
        ],
    ),
    _q(
        "q023",
        "快速排序的平均时间复杂度和最坏时间复杂度分别是多少？",
        "single_hop",
        ["数据结构"],
        ["2024-2025-2"],
        ["快速排序", "时间复杂度"],
        ["平均 O(n log n)，最坏 O(n^2)"],
        [
            Evidence(
                "D02", "快速排序平均时间复杂度为 O(n log n)，最坏情况下为 O(n^2)。"
            ),
        ],
    ),
    _q(
        "q024",
        "二叉树前序遍历的顺序是什么？",
        "single_hop",
        ["数据结构"],
        ["2024-2025-2"],
        ["二叉树", "前序遍历"],
        ["根节点、左子树、右子树"],
        [
            Evidence(
                "D02",
                "前序遍历顺序为根节点、左子树、右子树，中序遍历为左子树、根节点、右子树。",
            ),
        ],
    ),
    _q(
        "q025",
        "对有序表进行二分查找的时间复杂度是多少？",
        "single_hop",
        ["数据结构"],
        ["2024-2025-2"],
        ["二分查找", "时间复杂度"],
        ["O(log n)"],
        [
            Evidence(
                "D02",
                "顺序查找的时间复杂度为 O(n)，对有序表的二分查找时间复杂度为 O(log n)。",
            ),
        ],
    ),
    _q(
        "q026",
        "哈希表的平均查找复杂度接近多少？",
        "single_hop",
        ["数据结构"],
        ["2024-2025-2"],
        ["哈希表", "查找复杂度"],
        ["O(1)"],
        [
            Evidence(
                "D02",
                "哈希表通过哈希函数把关键字映射到存储位置，平均查找复杂度接近 O(1)。",
            ),
        ],
    ),
    _q(
        "q027",
        "程序设计基础讲义中 int、float、char 分别表示什么类型？Python 中变量需要显式声明类型吗？",
        "single_hop",
        ["程序设计基础"],
        ["2024-2025-1"],
        ["int", "float", "char", "Python"],
        ["int 整数、float 单精度浮点数、char 字符；Python 变量不需要显式声明类型"],
        [
            Evidence(
                "D01",
                "在 C 语言中，int 表示整数，float 表示单精度浮点数，char 表示字符；在 Python 中变量不需要显式声明类型。",
            ),
        ],
    ),
    _q(
        "q028",
        "数据库原理笔记第1版第4节「索引初步」对索引的描述是什么？",
        "single_hop",
        ["数据库原理"],
        ["2025-2026-1"],
        ["索引", "B 树", "B+ 树", "哈希索引"],
        [
            "索引是帮助数据库快速定位数据的辅助结构，常见 B 树、B+ 树、哈希索引；加速查询但降低写入速度、占存储"
        ],
        [
            Evidence(
                "D06",
                "索引是帮助数据库快速定位数据的辅助结构，常见的索引实现包括 B 树、B+ 树和哈希索引。",
            ),
        ],
        "考察版本区分：应命中 v1 笔记",
    ),
    _q(
        "q029",
        "事务的 ACID 分别指哪四个特性？",
        "single_hop",
        ["数据库原理"],
        ["2025-2026-1"],
        ["事务", "ACID"],
        ["原子性、一致性、隔离性、持久性"],
        [
            Evidence(
                "D06",
                "事务是数据库操作的基本单位，需要满足原子性、一致性、隔离性和持久性四个特性，通常简称为 ACID。",
            ),
        ],
    ),
    _q(
        "q030",
        "第一范式、第二范式、第三范式分别有什么要求？",
        "single_hop",
        ["数据库原理"],
        ["2025-2026-1"],
        ["第一范式", "第二范式", "第三范式"],
        ["1NF 属性不可再分；2NF 非主属性完全依赖候选键；3NF 非主属性不传递依赖候选键"],
        [
            Evidence(
                "D06",
                "第一范式要求属性不可再分，第二范式要求非主属性完全依赖于候选键，第三范式要求非主属性不传递依赖于候选键。",
            ),
        ],
    ),
    _q(
        "q031",
        "数据库笔记第2版中，哪种事务隔离级别允许脏读？",
        "single_hop",
        ["数据库原理"],
        ["2025-2026-1"],
        ["事务隔离级别", "脏读"],
        ["读未提交（允许脏读）"],
        [
            Evidence(
                "D07",
                "读未提交允许脏读，读已提交只读取已提交的数据，可重复读在同一事务中多次读取结果一致，串行化提供最高隔离性但并发度最低。",
            ),
        ],
        "考察 v2 笔记新增的隔离级别内容",
    ),
    _q(
        "q032",
        "B+ 树为什么适合范围查询和排序？",
        "single_hop",
        ["数据库原理"],
        ["2025-2026-1"],
        ["B+ 树", "范围查询"],
        ["非叶子节点只存键和指针，数据在叶子节点，叶子节点间通过指针连接形成有序链表"],
        [
            Evidence(
                "D07",
                "B+ 树的非叶子节点只存储键和指针，所有数据记录存储在叶子节点，叶子节点之间通过指针连接形成有序链表，因此适合范围查询和排序。",
            ),
        ],
    ),
    _q(
        "q033",
        "数据结构实验指导的表格中，数组栈、链栈、循环队列的出队/出栈复杂度分别是多少？",
        "single_hop",
        ["数据结构"],
        ["2024-2025-2"],
        ["数组栈", "链栈", "循环队列", "复杂度"],
        ["三者出队/出栈复杂度均为 O(1)"],
        [
            Evidence("D04", "数组栈"),
            Evidence("D04", "循环队列"),
        ],
        "DOCX 表格定位",
    ),
    # ---------------- no_answer (6) ----------------
    _q(
        "q034",
        "这些资料里 Dijkstra 最短路径算法的复杂度是多少？",
        "no_answer",
        ["数据结构"],
        ["2024-2025-2"],
        ["Dijkstra", "最短路径"],
        ["资料中未涉及图的最短路径算法，应明确说明无相关证据"],
        [],
        "样例课程只覆盖线性表、树、排序查找，无图论章节",
    ),
    _q(
        "q035",
        "数据库原理笔记中事务隔离级别「快照读」在 MVCC 下的具体实现细节是什么？",
        "no_answer",
        ["数据库原理"],
        ["2025-2026-1"],
        ["快照读", "MVCC"],
        ["资料只提到多版本并发控制保证隔离性，未给出快照读实现细节，应说明无相关证据"],
        [],
        "笔记未展开 MVCC 内部实现",
    ),
    _q(
        "q036",
        "程序设计基础讲义中链表反转的完整代码是什么？",
        "no_answer",
        ["程序设计基础"],
        ["2024-2025-1"],
        ["链表反转", "代码"],
        ["讲义未讲链表，更未给出链表反转代码，应说明无相关证据"],
        [],
        "讲义只有变量/控制结构/函数/排序初步",
    ),
    _q(
        "q037",
        "数据结构课件中红黑树的插入旋转规则是什么？",
        "no_answer",
        ["数据结构"],
        ["2024-2025-2"],
        ["红黑树", "旋转"],
        ["课件未涉及红黑树，应说明无相关证据"],
        [],
        "课件只提到二叉搜索树退化后后续课程引入平衡树与 B+ 树",
    ),
    _q(
        "q038",
        "数据库原理作业说明里要求的第三范式分解例题答案是什么？",
        "no_answer",
        ["数据库原理"],
        ["2025-2026-1"],
        ["第三范式", "分解"],
        ["作业说明只描述范式要求，未给出分解例题及答案，应说明无相关证据"],
        [],
        "作业说明没有答案",
    ),
    _q(
        "q039",
        "这些资料中线性代数课程对矩阵特征值是如何定义的？",
        "no_answer",
        ["线性代数"],
        ["2024-2025-1"],
        ["特征值", "矩阵"],
        ["样例资料没有线性代数课程内容，应说明无相关证据"],
        [],
        "未提供线性代数课程样例",
    ),
    # ---------------- ambiguous (1) ----------------
    _q(
        "q040",
        "排序的复杂度是多少？",
        "ambiguous",
        ["数据结构"],
        ["2024-2025-2"],
        ["排序", "时间复杂度"],
        [
            "问题未指明排序算法、时间/空间复杂度；资料给出了多种排序的复杂度，回答应先澄清或列出多种情况"
        ],
        [
            Evidence(
                "D02",
                "快速排序平均时间复杂度为 O(n log n)，最坏情况下为 O(n^2)。",
                grade=1,
            ),
        ],
        "歧义问题：需澄清算法与复杂度类型",
    ),
]


def _resolve(document: ParsedDocument, quote: str) -> int:
    for index, paragraph in enumerate(document.paragraphs):
        if quote in paragraph.text:
            return index
    raise ValueError(f"未在 {document.file_name} 中找到证据片段：{quote!r}")


def _stable_split(query_id: str) -> str:
    # 每 5 条取 1 条作为最终测试集（20% test / 80% tune），确定性、可复现
    number = int(query_id[1:])
    return "test" if number % 5 == 0 else "tune"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    documents: dict[str, ParsedDocument] = {
        doc_id: parse_file(PUBLIC / rel) for doc_id, (rel, _, _) in DOCUMENTS.items()
    }

    query_lines: list[str] = []
    qrel_lines: list[str] = []
    type_counts: dict[str, int] = {}
    for draft in QUERIES:
        type_counts[draft.type] = type_counts.get(draft.type, 0) + 1
        evidence_payload: list[dict[str, object]] = []
        doc_ids: list[str] = []
        for item in draft.evidence:
            _, course, semester = DOCUMENTS[item.doc_id]
            parsed = documents[item.doc_id]
            para_index = _resolve(parsed, item.quote)
            paragraph = parsed.paragraphs[para_index]
            evidence_payload.append(
                {
                    "doc_id": item.doc_id,
                    "file_name": parsed.file_name,
                    "course": course,
                    "semester": semester,
                    "para_index": para_index,
                    "page": paragraph.page,
                    "section": paragraph.section,
                    "quote": item.quote,
                    "grade": item.grade,
                }
            )
            if item.doc_id not in doc_ids:
                doc_ids.append(item.doc_id)
            qrel_lines.append(
                json.dumps(
                    {
                        "query_id": draft.id,
                        "doc_id": item.doc_id,
                        "file_name": parsed.file_name,
                        "para_index": para_index,
                        "grade": item.grade,
                        "evidence_quote": item.quote,
                        "chunk_id": None,
                        "status": "draft_pending_human_annotation",
                    },
                    ensure_ascii=False,
                )
            )

        query_lines.append(
            json.dumps(
                {
                    "id": draft.id,
                    "query": draft.query,
                    "type": draft.type,
                    "split": _stable_split(draft.id),
                    "course": draft.course,
                    "semester": draft.semester,
                    "relevant_chunk_ids": [],
                    "relevant_doc_ids": doc_ids,
                    "expected_concepts": draft.expected_concepts,
                    "expected_answer_points": draft.expected_answer_points,
                    "expected_evidence": evidence_payload,
                    "notes": draft.notes,
                    "status": "draft_pending_human_annotation",
                },
                ensure_ascii=False,
            )
        )

    (OUT / "queries.jsonl").write_text("\n".join(query_lines) + "\n", encoding="utf-8")
    (OUT / "qrels.jsonl").write_text("\n".join(qrel_lines) + "\n", encoding="utf-8")

    split_counts = {"tune": 0, "test": 0}
    for draft in QUERIES:
        split_counts[_stable_split(draft.id)] += 1
    meta = {
        "version": "v1-draft",
        "created": "2026-12-20",
        "creator": "队员 B（AI 助手生成草案，待人工核验与双人标注）",
        "sample_source": "sample-data/public（全部为合成资料）",
        "query_count": len(QUERIES),
        "type_counts": type_counts,
        "split_counts": split_counts,
        "no_answer_ratio": round(type_counts.get("no_answer", 0) / len(QUERIES), 4),
        "cross_semester_ratio": round(
            type_counts.get("cross_semester", 0) / len(QUERIES), 4
        ),
        "status": "draft",
        "notes": [
            "标注尚未完成双人独立标注与 Kappa 计算，不得作为正式实验数据集使用",
            "expected_evidence 为原文段落级证据（doc_id + para_index + quote），chunk_id 待正式入库后生成，qrels 中暂为 null",
            "relevant_chunk_ids 目前为空数组，待切分完成后按段落映射回填",
            "split 规则：id 数字为 5 的倍数划入 test（20%），其余 tune",
            "双人标注规范见 evaluation/README.md §3 与 dataset README",
        ],
    }
    (OUT / "META.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(QUERIES)} queries, {len(qrel_lines)} evidence rows to {OUT}")


if __name__ == "__main__":
    main()
