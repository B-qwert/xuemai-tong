"""Build the AI-reviewed v2 candidate dataset without touching v1 versions.

The builder starts from v1-candidate, applies the documented q001/q003/q005/
q011/q012/q013 changes, enriches every query and qrel with source and review
metadata, marks the untrusted-origin review state, and writes only the
v2-candidate directory. v1 and v1-candidate are never modified.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
EVALUATION_ROOT = SCRIPT_DIR.parent
REPO_ROOT = EVALUATION_ROOT.parent
WORK7_ROOT = REPO_ROOT.parent
sys.path.insert(0, str(EVALUATION_ROOT))

from xuemai_eval.dataset import load_dataset, write_jsonl

REVIEWED_ON = "2026-12-22"
REVIEW_STATUS = "ai_reviewed_pending_human_confirmation"
REVIEW_METHOD = "ai_assisted"
REVIEWER_TYPE = "ai"
HUMAN_VERIFIED = False
DEFAULT_SOURCE = EVALUATION_ROOT / "datasets/v1-candidate"
DEFAULT_OUTPUT = EVALUATION_ROOT / "datasets/v2-candidate"
DEFAULT_INVENTORY = EVALUATION_ROOT / "reports/stage07-parser-inventory.json"
DEFAULT_AUDIT = EVALUATION_ROOT / "audit/stage07-dataset-ai-review-v2.json"

REVISE_IDS = ("q001", "q003", "q005", "q011", "q012", "q013")
PENDING_DECISION_IDS = ("q014", "q020", "q035")

REVIEW_NOTES: dict[str, str] = {
    "q001": (
        "原题干称数据结构介绍了“更高效”的排序算法，但 D02 p12 只对快速排序给出优于"
        "冒泡的平均复杂度；该段列出的是全部六种内部排序。改为询问第3章列出的内部排序，"
        "补充完整排序清单，并扩展 D02 p12 引文。"
    ),
    "q003": "删除未被 D02 p9 支持的“退化时 O(n)”；退化证据属于 q009 的 D02 p10。",
    "q005": (
        "题干原先把 D01 讲成“函数调用”，但 D01 p11 只讲函数封装、参数和返回；"
        "修订为由函数特征引向栈的调用管理，并补充函数特征要点。"
    ),
    "q007": "D02 p15 为非必要补充证据；D07 p17 直接支持两个要点。",
    "q011": (
        "D07 p15 扩为完整段并增加 D07 p17，把查找算法与索引/查询优化的联系纳入证据。"
    ),
    "q012": (
        "D09 与 D01 同属 2024-2025-1，原 cross_semester 分类不成立；改为 multi_hop "
        "对比题，删除无关的 D02 p13 和未受支持的第二要点。"
    ),
    "q013": (
        "D01 p8 替换 p7，D07 p4 替换未确认版本 D06 p4；补全循环/数组与 SQL 子句要点。"
    ),
    "q014": "题干依赖 D06/D07 为先后两版的关系；该关系仍为待确认候选。",
    "q015": "D06 p10/p11 已足够回答；D08 p7 仅补充，标为非必要证据。",
    "q020": "证据跨学期且需要多跳；保留测试集原有 multi_hop 标注，分类口径待队长确认。",
    "q035": "全文只出现“多版本并发控制”，无快照读实现细节；保留 no_answer，口径待确认。",
    "q038": "DOCX 9 段 + 1 表，无媒体/附件；资料仍未给出分解例题答案，保留 no_answer。",
    "q040": "问题本身故意歧义；补充多种排序复杂度证据，回答要求澄清或列出多种情况。",
}

QUERY_OVERRIDES: dict[str, dict[str, Any]] = {
    "q001": {
        "query": (
            "程序设计基础课程中冒泡排序的平均时间复杂度是多少？"
            "数据结构课程第3章列出了哪些内部排序算法？"
        ),
        "expected_answer_points": [
            "冒泡排序平均时间复杂度 O(n^2)",
            (
                "数据结构第3章列出的内部排序包括插入排序、冒泡排序、选择排序、"
                "快速排序、归并排序和堆排序"
            ),
        ],
        "expected_concepts": [
            "冒泡排序",
            "时间复杂度",
            "插入排序",
            "选择排序",
            "快速排序",
            "归并排序",
            "堆排序",
        ],
    },
    "q003": {
        "expected_answer_points": [
            "二叉搜索树平衡时 O(log n)",
            "B+ 树非叶节点存键和指针、叶子节点成有序链表，适合范围查询和排序",
        ],
    },
    "q005": {
        "query": (
            "程序设计基础中的函数有哪些特点？它与数据结构中的栈有什么关联？"
            "数据结构对栈的操作原则是如何定义的？"
        ),
        "expected_answer_points": [
            "函数把可复用逻辑封装，通过参数接收输入并返回结果",
            "栈常用于函数调用管理",
            "栈只在一端插入删除，遵循后进先出原则",
        ],
        "expected_concepts": [
            "函数封装",
            "参数",
            "返回结果",
            "栈",
            "函数调用",
            "后进先出",
        ],
        "notes": "跨学期：函数特性与栈的调用管理",
    },
    "q011": {},
    "q012": {
        "type": "multi_hop",
        "course": ["程序设计基础"],
        "semester": ["2024-2025-1"],
        "expected_answer_points": [
            "冒泡排序通过相邻元素交换逐步把较大元素移到末尾，平均时间复杂度 O(n^2)",
            "TXT 笔记与 PDF 讲义对冒泡排序的基本过程与平均复杂度描述一致",
        ],
        "expected_concepts": ["冒泡排序", "时间复杂度", "排序"],
        "notes": "同学期同概念在 TXT 与 PDF 复现（multi_hop 对比）",
    },
    "q013": {
        "expected_answer_points": [
            "程序设计基础的循环与数组是理解数据库查询执行过程的基础",
            (
                "SQL 是关系数据库的标准查询语言，常用查询由 SELECT、FROM、WHERE、"
                "GROUP BY、ORDER BY 等子句组成"
            ),
        ],
    },
}

QUOTE_EXTENSIONS: set[tuple[str, str, int]] = {
    ("q001", "D02", 12),
    ("q011", "D07", 15),
    ("q012", "D01", 12),
    ("q012", "D09", 4),
}
REMOVALS: set[tuple[str, str, int]] = {
    ("q012", "D02", 13),
    ("q013", "D01", 7),
    ("q013", "D06", 4),
}
ADDITIONS: tuple[tuple[str, str, int, int], ...] = (
    ("q011", "D07", 17, 2),
    ("q013", "D01", 8, 2),
    ("q013", "D07", 4, 2),
)
NON_ESSENTIAL: set[tuple[str, str, int]] = {
    ("q007", "D02", 15),
    ("q015", "D08", 7),
}
QREL_REVIEW_NOTES: dict[tuple[str, str, int], str] = {
    ("q001", "D02", 12): "扩展为完整段落，覆盖排序名称与复杂度上下文。",
    ("q007", "D02", 15): "非必要补充证据；D07 p17 已支持两个要点。",
    ("q011", "D07", 15): "扩展为完整段落，覆盖索引等优化手段。",
    ("q011", "D07", 17): "补入“树/排序/查找→索引与查询优化”的连接句。",
    ("q012", "D01", 12): "扩展为完整段落，便于与 TXT 笔记对照。",
    ("q012", "D09", 4): "扩展为完整段落，保留函数句与排序段落的原文语境。",
    ("q013", "D01", 8): "以完整循环句替换过于宽泛的 p7。",
    ("q013", "D07", 4): "以 D07 p4 替换未确认版本 D06 p4。",
    ("q015", "D08", 7): "仅重复 ACID 定义，非必要补充证据。",
}

PROBES: dict[str, list[str]] = {
    "q034": ["Dijkstra: 0", "最短路径: 0", "图论: 0"],
    "q035": [
        "快照读: 0",
        "MVCC: 0",
        "undo: 0",
        "ReadView: 0",
        "多版本并发控制: D06 p11、D07 p11（仅术语，无实现细节）",
    ],
    "q036": [
        "链表反转: 0",
        "反转: 0",
        "链表: D02 p3/p10、D03、D04 p3（无反转说明）",
    ],
    "q037": [
        "红黑树: 0",
        "旋转: 0",
        "平衡树: D02 p10、D03 p10（无红黑树或旋转步骤）",
    ],
    "q038": [
        "第三范式分解: 0",
        "分解例题: 0",
        "例题答案: 0",
        "DOCX: 9 段 + 1 表；zip 无 word/media；4 chunks；0 warnings",
    ],
    "q039": ["线性代数: 0", "特征值: 0", "矩阵: 0"],
}

TEST_IDS = ("q005", "q010", "q015", "q020", "q025", "q030", "q035", "q040")
TEST_SUMMARIES: dict[str, str] = {
    "q005": "题干原先把 D01 讲成“函数调用”，但 D01 p11 只讲函数封装、参数和返回；"
    "修订为由函数特征引向栈的调用管理并补充函数特征要点后，证据充分。",
    "q010": "D02 p9 支持平衡二叉搜索树 O(log n)，D02 p10 支持退化 O(n) 以及平衡和 B+ 树索引；"
    "答案要点与证据一致，建议保留。",
    "q015": "D06 p10/p11 完整支持 ACID 与并发问题；D08 p7 只是相同定义的补充，"
    "标为非必要证据，建议保留。",
    "q020": "平衡/退化复杂度与 B+ 范围查询的证据完整；题目同时跨学期并需要多跳，"
    "保留原测试集 multi_hop 标注，分类口径待确认。",
    "q025": "D02 p11 直接说明有序表二分查找 O(log n)，答案与证据一致，建议保留。",
    "q030": "D06 p6 支持第一、第二、第三范式的条件；D07 p7 给出规范化目的，"
    "答案要点一致，建议保留。",
    "q035": "全量探针只命中“多版本并发控制”术语（D06 p11、D07 p11），无快照读实现细节；"
    "保留 no_answer，口径待确认。",
    "q040": "问题本身故意歧义；D02 p12 提供多种排序及其复杂度，D02 p13 补充归并/堆排序，"
    "回答要求澄清或列出多种情况，建议保留。",
}

CHECK_OVERRIDES: dict[str, dict[str, str]] = {
    "q001": {
        "question": "原题干称数据结构介绍了“更高效”的排序算法，但 D02 p12 只给出快速排序的"
        "平均复杂度，未给出归并/堆排序的复杂度；该段实际列出六种内部排序。改为询问第3章"
        "列出的内部排序算法，题干与答案范围一致。",
        "answer_points": "两个答案要点都有对应的 D01 p12 / D02 p12；D02 p12 需引到完整段，"
        "否则快速排序复杂度上下文缺失。",
        "support": "D01 p12 支持冒泡平均 O(n^2)，D02 p12 完整段列出插入、冒泡、选择、快速、"
        "归并、堆六种内部排序并给出快速排序复杂度；扩展后覆盖完整清单。",
        "necessity": "D01 p12 支撑冒泡复杂度，D02 p12 支撑数据结构第3章列出的内部排序；两条均必要。",
        "conclusion": "建议修订：题干改为询问第3章列出的内部排序，答案补充完整六种排序清单，"
        "并把 D02 p12 的 qrel 引文扩展至完整段落。",
    },
    "q003": {
        "answer_points": "v1 的第一条要点含“退化时 O(n)”，但本 qrel 的 D02 p9 只支持平衡时 "
        "O(log n)；退化证据在 q009 的 D02 p10，本题不应写。",
        "support": "删除“退化时 O(n)”后，D02 p9 支持平衡复杂度，D07 p13 支持 B+ 树结构；"
        "两条要点均被覆盖。",
        "necessity": "D02 p9 支撑第一条，D07 p13 支撑第二条；两条均必要。",
        "conclusion": "建议修订：v1 的第一条要点改为“二叉搜索树平衡时 O(log n)”，删除退化表述。",
    },
    "q005": {
        "question": "原题干预设 D01 讲“函数调用”，但 D01 p11 只讲函数封装、参数和返回；"
        "改为询问函数特点并引向栈的调用管理，问题成立。",
        "answer_points": "补充“函数封装/参数/返回结果”要点，使 D01 p11 有对应答案；"
        "D02 p5 支持“栈用于函数调用管理”，D02 p4 支持后进先出。",
        "support": "修订后 D01 p11 + D02 p4/p5 覆盖全部要点，包括函数的三个特征与栈操作原则。",
        "ambiguity": "原题“函数调用与栈的关联”与 D01 证据不匹配；修订后歧义消除。",
        "necessity": "D01 p11 支撑函数特征；D02 p5 支撑调用管理；D02 p4 支撑后进先出；均必要。",
        "conclusion": "建议修订：采用新题干、三条答案要点，并把函数封装/参数/返回纳入 expected_concepts。",
    },
    "q007": {
        "necessity": "D07 p17 已同时支持“程序设计基础循环/数组”和“数据结构树/排序/查找”两个"
        "答案要点；D02 p15 只泛化说排序与查找是基础，不增加要点，标为非必要。",
        "conclusion": "建议保留，仅把 D02 p15 标为 necessary=false；题干中的课程/学期范围仍覆盖两条"
        "证据来源。",
    },
    "q011": {
        "answer_points": "D02 p14 支持二分查找 O(log n)；D07 p15 扩到完整段后支持查询优化器、统计信息"
        "与合理使用索引等要点；D07 p17 支撑“数据结构查找/索引联系”。",
        "support": "旧 D07 p15 quote 只截到优化器首句，“合理使用索引”落在未引用后文；扩引并新增"
        "D07 p17 后可覆盖全部要点。",
        "necessity": "D02 p14 是查找复杂度，D07 p15 是优化器/索引手段，D07 p17 是课程关联；三者各司其职。",
        "conclusion": "建议修订：扩展 D07 p15 引文并新增 D07 p17；题干与答案要点保持不变。",
    },
    "q012": {
        "category": "D09 与 D01 同属 2024-2025-1，原 cross_semester 标注不成立；"
        "题目要求比较两个来源，归为 multi_hop。",
        "answer_points": "原第二条要点“TXT 提到后续数据结构课程会介绍快速、归并、堆排序”"
        "既不受两个引文支持，也超出问题范围；改为“两者对冒泡基本过程与平均复杂度描述一致”。",
        "support": "删除无关的 D02 p13、扩展 D09 p4 与 D01 p12 到完整段后，两条要点均被覆盖。",
        "ambiguity": "问题本身不歧义；原有的类别、课程与学期元数据同证据来源不一致。",
        "necessity": "D09 p4 和 D01 p12 各支撑一个来源，比较题需要两者；D02 p13 与本问题无关。",
        "duplicates": "D09 与 D01 是不同文件，不是同段重复；题目明确要求比较，两边都是必要来源；"
        "未引用完全重复的 D10。",
        "locations": "D09 为 TXT（page=null）、D01 为 PDF p3；两个段落索引正确，课程与学期已按来源修正。",
        "conclusion": "建议修订：type→multi_hop、课程/学期改为程序设计基础 2024-2025-1、"
        "删除 D02 p13、扩展两条引文并改写第二条答案要点。",
    },
    "q013": {
        "answer_points": "原第二条“SELECT 语句用于从表中选择列”并非 D06 p4 的原文措辞，且 D06 "
        "版本待确认；改为 SQL 是标准查询语言并列出常用查询子句。",
        "support": "D07 p4 支持 SQL 定义与查询子句，D07 p17 支持基础课程关联；D01 p8 支持循环，"
        "D01 p9 支持数组；四条证据各覆盖一个子问题。",
        "ambiguity": "原题没有要求选择 D06 还是 D07；当前答案无法固定 SQL 版本。"
        "改用已确定的 D07 版本，D06/D07 版本关系仍列为待确认事项。",
        "necessity": "D01 p8 支撑循环、D01 p9 支撑数组、D07 p4 支撑 SQL 子句、D07 p17 支撑课程关联；均必要。",
        "duplicates": "未同时使用 D06/D07 同一内容；D01 p8 替换 p7 后不再使用过泛的“基本控制结构”句，"
        "无同段重复。",
        "locations": "D01 p8 为 PDF p2、D01 p9 为 PDF p2、D07 p4/p17 为 MD（page=null）；段落索引正确。",
        "conclusion": "建议修订：D01 p7→p8、D06 p4→D07 p4，保留 D01 p9 与 D07 p17；答案要点按"
        "循环/数组基础与 SQL 查询子句改写。",
    },
    "q014": {
        "question": "题干要求比较 D06“第1版”和 D07“第2版”，但两者的版本先后关系是"
        "version_candidate_pending_confirmation，尚未由队长确认。",
        "support": "D06 p13 支持索引种类及利弊；D07 p13 支持 B+ 树结构，D07 p14 支持联合索引"
        "最左前缀与覆盖索引，D07 p15 支持查询优化器；但“第1版→第2版”的前提未确认。",
        "ambiguity": "若 D06/D07 不能确认是先后版本，题干前提和“是否改善”的问法需要改写或排除。",
        "necessity": "比较题需要两版证据：D06 p13 支撑索引概览，D07 p13/p14/p15 分别支撑 B+ 树、"
        "联合/覆盖索引和查询优化器。",
        "duplicates": "D06 与 D07 是版本候选，不是完全重复；D02/D03、D09/D10 才是完全重复对。",
        "locations": "D06/D07 均为 MD（page=null）；段落索引与章节正确；version_relation 待确认。",
        "conclusion": "建议保留（待确认）：在队长确认 D06/D07 版本关系前，不作为正式实验题，"
        "也不得宣称“v1→v2 改进”已被证实。",
    },
    "q015": {
        "support": "D06 p10 支持 ACID，D06 p11 支持丢失修改/不可重复读/读脏数据；"
        "D08 p7 只是重复 ACID 定义，不增加要点。",
        "necessity": "D06 p10/p11 已足够回答；D08 p7 标为 necessary=false。",
        "conclusion": "建议保留：D08 p7 仅标非必要，题干、答案要点和 qrel 数量不变。",
    },
    "q020": {
        "category": "证据跨 D02（2024-2025-2）与 D07（2025-2026-1），题目又要求比较平衡/退化并"
        "解释 B+ 范围查询，属于跨学期与多跳的重叠情形；保留测试集原 multi_hop 标注，口径待队长确认。",
        "support": "D02 p9 支持平衡复杂度，D02 p10 支持退化与平衡/索引，D07 p13 支持 B+ 范围查询；"
        "三条证据覆盖全部要点。",
        "ambiguity": "题目内容本身不歧义；存在的是类别定义重叠，不是答案多解。",
        "necessity": "三条 qrel 分别覆盖平衡、退化/索引、B+ 范围查询，均必要。",
        "conclusion": "建议保留（待类别口径确认）：原 multi_hop 标注与测试划分不变，"
        "在实验报告中披露跨学期类别重叠。",
    },
    "q035": {
        "question": "题干询问事务隔离级别“快照读”的实现，术语在课程语境中并非标准表述；"
        "按“是否找到实现说明”判定为合理 no_answer 题，但“快照读”的措辞待队长确认。",
        "answer_points": "标准答案要求指出资料只提到多版本并发控制（MVCC），没有快照读实现细节；"
        "这与全文探针结果一致。",
        "evidence_exists": "无 qrel；探针结果：快照读=0、MVCC=0、undo=0、ReadView=0；"
        "“多版本并发控制”仅出现在 D06 p11、D07 p11，且没有快照读实现。",
        "support": "仅有术语命中，不能支撑实现方法；保留 no_answer 作为数据可用性边界题。",
        "ambiguity": "“快照读”可能被理解为非标准术语；需确认问题措辞，避免把术语争议误判为资料缺失。",
        "necessity": "无 qrel，不适用必要证据标注。",
        "duplicates": "无 qrel，不适用重复证据标注。",
        "locations": "无证据可定位；术语命中位置为 D06 p11、D07 p11（MD，page=null）。",
        "conclusion": "建议保留（待口径确认）：no_answer 判定与探针一致；确认“快照读”措辞前"
        "不得将本题用于对外结论。",
    },
    "q038": {
        "evidence_exists": "无 qrel；探针命中“第三范式分解/分解例题/例题答案”均为 0；"
        "D05 DOCX 包含 9 段 + 1 表，zip 无 word/media，解析 warnings 为空。",
        "support": "资料只给第三范式要求，没有分解步骤或答案，因此足以判定“无答案”边界，"
        "但不能生成分解答案。",
        "ambiguity": "题干“分解例题及答案”与资料范围不一致是本题要测的边界，不是资料缺页。",
        "necessity": "无 qrel，不适用必要证据标注。",
        "duplicates": "无 qrel，不适用重复证据标注。",
        "locations": "D05 DOCX 无页码；9 段、1 表与原文完整，未发现媒体/附件遗漏。",
        "conclusion": "建议保留：DOCX 完整性已核实，无答案判定成立。",
    },
    "q040": {
        "question": "题干故意不指定排序算法，问“时间复杂度”，属于设计好的歧义题；"
        "答案要求澄清算法或列出多种情况，问题设计合理。",
        "support": "D02 p12 给出快速排序平均/最坏复杂度和多种排序名称，D02 p13 给出归并稳定 O(n log n)"
        "和堆排序；足够支撑“需澄清或分情况”的回答。",
        "ambiguity": "不同算法复杂度不同，问题本身确有歧义；这是本题测试目标，不是缺陷。",
        "necessity": "两条证据分别覆盖快速/常见排序与归并/堆排序，均为必要。",
        "conclusion": "建议保留：维持 ambiguous 类型，不强行改成单一答案。",
    },
}


def _paragraph(
    documents: dict[str, dict[str, Any]], doc_id: str, para_index: int
) -> dict[str, Any]:
    try:
        return documents[doc_id]["paragraphs"][para_index]
    except (KeyError, IndexError) as exc:
        raise ValueError(f"找不到原文段落 {doc_id} p{para_index}") from exc


def _qrel_meta(
    documents: dict[str, dict[str, Any]], doc_id: str, para_index: int
) -> dict[str, Any]:
    doc = documents[doc_id]
    para = _paragraph(documents, doc_id, para_index)
    return {
        "course": doc["course"],
        "semester": doc["semester"],
        "page": para.get("page"),
        "section": para.get("section"),
        "logical_doc_id": doc.get("logical_doc_id"),
        "version_label": doc.get("version_label"),
        "version_relation": doc.get("version_relation"),
        "version_relation_to": doc.get("version_relation_to"),
    }


def _qrel_review_fields() -> dict[str, Any]:
    return {
        "review_method": REVIEW_METHOD,
        "reviewer_type": REVIEWER_TYPE,
        "human_verified": HUMAN_VERIFIED,
        "reviewed_on": REVIEWED_ON,
    }


def _add_qrel(
    documents: dict[str, dict[str, Any]],
    query_id: str,
    doc_id: str,
    para_index: int,
    grade: int,
) -> dict[str, Any]:
    doc = documents[doc_id]
    para = _paragraph(documents, doc_id, para_index)
    key = (query_id, doc_id, para_index)
    return {
        "query_id": query_id,
        "doc_id": doc_id,
        "file_name": doc["file_name"],
        "para_index": para_index,
        "grade": grade,
        "evidence_quote": para["text"],
        "chunk_id": None,
        "status": REVIEW_STATUS,
        "necessary": key not in NON_ESSENTIAL,
        **_qrel_meta(documents, doc_id, para_index),
        **_qrel_review_fields(),
    }


def _expected_evidence(
    documents: dict[str, dict[str, Any]], qrels_for_query: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for qrel in qrels_for_query:
        doc = documents[str(qrel["doc_id"])]
        para = _paragraph(documents, str(qrel["doc_id"]), int(qrel["para_index"]))
        rows.append(
            {
                "course": doc["course"],
                "doc_id": qrel["doc_id"],
                "file_name": qrel["file_name"],
                "grade": qrel["grade"],
                "page": para.get("page"),
                "para_index": qrel["para_index"],
                "quote": para["text"],
                "section": para.get("section"),
                "semester": doc["semester"],
                "logical_doc_id": doc.get("logical_doc_id"),
                "version_label": doc.get("version_label"),
                "version_relation": doc.get("version_relation"),
                "version_relation_to": doc.get("version_relation_to"),
                "necessary": qrel["necessary"],
                "status": qrel["status"],
                **_qrel_review_fields(),
            }
        )
    return rows


def _projection(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "grade": row.get("grade"),
        "evidence_quote": row.get("evidence_quote"),
        "necessary": row.get("necessary"),
    }


def _diff_changes(
    source_queries: dict[str, Any],
    source_qrels: dict[tuple[str, str, int], dict[str, Any]],
    queries: dict[str, Any],
    qrels: dict[tuple[str, str, int], dict[str, Any]],
) -> dict[str, Any]:
    changes: list[dict[str, Any]] = []
    fields = (
        "query",
        "type",
        "course",
        "semester",
        "expected_answer_points",
        "expected_concepts",
        "relevant_doc_ids",
        "notes",
    )
    all_ids = sorted(set(source_queries) | set(queries), key=lambda qid: int(qid[1:]))
    for query_id in all_ids:
        before_query = source_queries.get(query_id, {})
        after_query = queries.get(query_id, {})
        query_fields: dict[str, Any] = {}
        for field in fields:
            if before_query.get(field) != after_query.get(field):
                query_fields[field] = {
                    "before": before_query.get(field),
                    "after": after_query.get(field),
                }
        keys = {key for key in set(source_qrels) | set(qrels) if key[0] == query_id}
        qrel_changes: list[dict[str, Any]] = []
        for key in sorted(keys, key=lambda item: (item[1], item[2])):
            before = source_qrels.get(key)
            after = qrels.get(key)
            if before is None and after is not None:
                qrel_changes.append(
                    {"change": "added", "key": list(key), "after": _projection(after)}
                )
                continue
            if before is not None and after is None:
                qrel_changes.append(
                    {
                        "change": "removed",
                        "key": list(key),
                        "before": _projection(before),
                    }
                )
                continue
            if before is None or after is None:
                continue
            before_projection = _projection(before)
            after_projection = _projection(after)
            changed: dict[str, Any] = {}
            if before_projection["grade"] != after_projection["grade"]:
                changed["grade"] = {
                    "before": before_projection["grade"],
                    "after": after_projection["grade"],
                }
            if (
                before_projection["evidence_quote"]
                != after_projection["evidence_quote"]
            ):
                changed["evidence_quote"] = {
                    "before": before_projection["evidence_quote"],
                    "after": after_projection["evidence_quote"],
                }
            if (
                after_projection["necessary"] is False
                and before_projection["necessary"] is not False
            ):
                changed["necessary"] = {
                    "before": before_projection["necessary"],
                    "after": False,
                }
            if changed:
                qrel_changes.append(
                    {"change": "modified", "key": list(key), "fields": changed}
                )
        if query_fields or qrel_changes:
            qid = query_id
            changes.append(
                {
                    "query_id": qid,
                    "recommendation": "revise" if qid in REVISE_IDS else "keep",
                    "reason": REVIEW_NOTES.get(
                        qid, "证据/元数据补齐，题干与答案要点未改。"
                    ),
                    "query_fields": query_fields,
                    "qrel_changes": qrel_changes,
                }
            )
    return {
        "changed_query_ids": [item["query_id"] for item in changes],
        "queries": changes,
    }


def _review_audit(queries: list[dict[str, Any]]) -> dict[str, Any]:
    decisions = Counter(
        "revise" if query["id"] in REVISE_IDS else "keep" for query in queries
    )
    return {
        "schema_version": "stage07-dataset-ai-review-v2",
        "reviewed_on": REVIEWED_ON,
        "review_method": REVIEW_METHOD,
        "reviewer_type": REVIEWER_TYPE,
        "human_verified": HUMAN_VERIFIED,
        "dataset_version": "v2-candidate",
        "source_version": "v1-candidate",
        "split_unchanged": {"tune": 32, "test": 8},
        "recommendation_counts": {
            "keep": decisions["keep"],
            "revise": decisions["revise"],
            "exclude": 0,
        },
        "pending_decision_ids": list(PENDING_DECISION_IDS),
        "test_ids": list(TEST_IDS),
        "queries": [
            {
                "id": query["id"],
                "type": query["type"],
                "split": query["split"],
                "decision": "revise" if query["id"] in REVISE_IDS else "keep",
                "summary": TEST_SUMMARIES.get(query["id"])
                or REVIEW_NOTES.get(query["id"])
                or "逐项检查通过，建议保留。",
                "review_note": REVIEW_NOTES.get(query["id"], ""),
                "probes": PROBES.get(query["id"], []),
                "checks": CHECK_OVERRIDES.get(query["id"], {}),
            }
            for query in queries
        ],
    }


def _validate_output_target(output_dir: Path) -> None:
    resolved = output_dir.resolve()
    forbidden = {
        (EVALUATION_ROOT / "datasets/v1").resolve(),
        (EVALUATION_ROOT / "datasets/v1-draft").resolve(),
        (EVALUATION_ROOT / "datasets/v1-candidate").resolve(),
    }
    if resolved in forbidden:
        raise ValueError(
            "禁止覆盖 v1-draft 或 v1-candidate；输出必须是 v2-candidate 或更新版本"
        )
    if resolved != (EVALUATION_ROOT / "datasets/v2-candidate").resolve():
        raise ValueError("本轮只允许写入 evaluation/datasets/v2-candidate")


def _write_dataset(
    source_dir: Path,
    output_dir: Path,
    inventory_path: Path,
    audit_path: Path,
) -> None:
    _validate_output_target(output_dir)
    queries, source_qrels, source_meta = load_dataset(source_dir)
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    documents = {doc["file_id"]: doc for doc in inventory["documents"]}
    if len(documents) != 10:
        raise ValueError("盘点文档数不是 10，停止构建")

    qrels: list[dict[str, Any]] = []
    for source_qrel in source_qrels:
        key = (
            source_qrel["query_id"],
            source_qrel["doc_id"],
            source_qrel["para_index"],
        )
        if key in REMOVALS:
            continue
        para = _paragraph(
            documents, str(source_qrel["doc_id"]), int(source_qrel["para_index"])
        )
        qrel = dict(source_qrel)
        qrel.update(
            _qrel_meta(
                documents, str(source_qrel["doc_id"]), int(source_qrel["para_index"])
            )
        )
        if key in QUOTE_EXTENSIONS:
            qrel["evidence_quote"] = para["text"]
        qrel["necessary"] = key not in NON_ESSENTIAL
        qrel["status"] = REVIEW_STATUS
        qrel.update(_qrel_review_fields())
        action = "unchanged"
        if key in QUOTE_EXTENSIONS:
            action = "quote_extended"
        elif key in NON_ESSENTIAL:
            action = "necessary_marked_false"
        qrel["review_action"] = action
        if key in QREL_REVIEW_NOTES:
            qrel["review_note"] = QREL_REVIEW_NOTES[key]
        qrels.append(qrel)

    for query_id, doc_id, para_index, grade in ADDITIONS:
        key = (query_id, doc_id, para_index)
        qrel = _add_qrel(documents, query_id, doc_id, para_index, grade)
        qrel["review_action"] = "added"
        qrel["review_note"] = QREL_REVIEW_NOTES.get(key, "补入缺失的必要证据。")
        qrels.append(qrel)

    if len(qrels) != 71:
        raise ValueError(f"v2-candidate qrel 数量 {len(qrels)}，预期 71")

    qrels_by_query: dict[str, list[dict[str, Any]]] = {}
    for qrel in qrels:
        qrels_by_query.setdefault(str(qrel["query_id"]), []).append(qrel)

    new_queries: list[dict[str, Any]] = []
    for source_query in queries:
        query_id = str(source_query["id"])
        query = dict(source_query)
        query.update(QUERY_OVERRIDES.get(query_id, {}))
        query_qrels = qrels_by_query.get(query_id, [])
        query["expected_evidence"] = _expected_evidence(documents, query_qrels)
        query["relevant_doc_ids"] = sorted(
            {str(qrel["doc_id"]) for qrel in query_qrels}
        )
        query["status"] = REVIEW_STATUS
        query["review_method"] = REVIEW_METHOD
        query["reviewer_type"] = REVIEWER_TYPE
        query["human_verified"] = HUMAN_VERIFIED
        query["reviewed_on"] = REVIEWED_ON
        query["review_recommendation"] = "revise" if query_id in REVISE_IDS else "keep"
        if query_id in REVIEW_NOTES:
            query["review_note"] = REVIEW_NOTES[query_id]
        new_queries.append(query)

    if len(new_queries) != 40:
        raise ValueError(f"v2-candidate 题数 {len(new_queries)}，预期 40")

    type_counts = dict(
        sorted(Counter(str(query["type"]) for query in new_queries).items())
    )
    split_counts = dict(
        sorted(Counter(str(query["split"]) for query in new_queries).items())
    )
    if type_counts != {
        "ambiguous": 1,
        "cross_semester": 12,
        "multi_hop": 8,
        "no_answer": 6,
        "single_hop": 13,
    }:
        raise ValueError(f"v2-candidate 类型分布异常: {type_counts}")
    if split_counts != {"test": 8, "tune": 32}:
        raise ValueError(f"v2-candidate split 分布异常: {split_counts}")

    decision_counts = Counter(
        "revise" if query["id"] in REVISE_IDS else "keep" for query in new_queries
    )
    meta = dict(source_meta)
    meta.update(
        {
            "version": "v2-candidate",
            "status": REVIEW_STATUS,
            "derived_from": "v1-candidate",
            "created": REVIEWED_ON,
            "generated_on": REVIEWED_ON,
            "creator": "队员 B（AI助手生成候选；AI辅助全量审核，待队长确认）",
            "human_review_required": True,
            "human_verified": HUMAN_VERIFIED,
            "review_method": REVIEW_METHOD,
            "reviewer_type": REVIEWER_TYPE,
            "reviewed_on": REVIEWED_ON,
            "qrel_count": len(qrels),
            "query_count": len(new_queries),
            "type_counts": type_counts,
            "split_counts": split_counts,
            "cross_semester_ratio": round(
                type_counts["cross_semester"] / len(new_queries), 3
            ),
            "no_answer_ratio": round(type_counts["no_answer"] / len(new_queries), 3),
            "review_summary": {
                "keep": decision_counts["keep"],
                "revise": decision_counts["revise"],
                "exclude": 0,
                "pending_decision_ids": list(PENDING_DECISION_IDS),
            },
            "changes_file": "candidate_changes.json",
            "ai_review_report": "stage-07-dataset-ai-review.md",
            "human_confirmation_report": "stage-07-dataset-review-confirmation.md",
            "note": (
                "AI 辅助全量审核候选；未经真实人员（队长）确认前不得作为正式数据集、"
                "不得用于正式实验或对外报告正式指标。"
            ),
            "notes": [
                (
                    "审核方式为 ai_assisted；reviewer_type=ai；human_verified=false；"
                    "未进行双人独立人工标注，不计算 Kappa。"
                ),
                (
                    "全部 40 题和 71 条 qrel 已补齐 review_method、reviewer_type、human_verified、"
                    "reviewed_on；qrel 增加 necessary/page/section/课程/学期/版本元数据。"
                ),
                (
                    "q012 由 cross_semester 改为 multi_hop；测试集仍为 q005/q010/q015/q020/q025/"
                    "q030/q035/q040，tune/test=32/8。"
                ),
                "q014 的 D06/D07 版本关系、q020 的类别口径、q035 的无答案口径仍待队长明确决定。",
                "q007 D02 p15 与 q015 D08 p7 仅标为非必要证据，题干和答案要点未改。",
                (
                    "expected_evidence 为原文段落级（含完整 quote）；chunk_id 仍为 null、"
                    "relevant_chunk_ids 仍为空数组。"
                ),
                (
                    "D02/D03、D09/D10 为完全重复文件，未作为独立证据重复引用；D08 是"
                    "similar_not_version，不并入 D06/D07 版本比较。"
                ),
                "候选数据集必须等待队长确认后才能正式冻结；本文件不构成人工审核通过记录。",
            ],
        }
    )
    if meta["human_verified"] is not False:
        raise ValueError("human_verified 必须为 false")

    source_queries = {str(query["id"]): query for query in queries}
    source_qrel_map = {
        (str(qrel["query_id"]), str(qrel["doc_id"]), int(qrel["para_index"])): qrel
        for qrel in source_qrels
    }
    new_queries_map = {str(query["id"]): query for query in new_queries}
    new_qrel_map = {
        (str(qrel["query_id"]), str(qrel["doc_id"]), int(qrel["para_index"])): qrel
        for qrel in qrels
    }
    changes = _diff_changes(
        source_queries,
        source_qrel_map,
        new_queries_map,
        new_qrel_map,
    )
    change_document = {
        "schema_version": "stage07-candidate-changes-v2",
        "source_version": "v1-candidate",
        "candidate_version": "v2-candidate",
        "generated_on": REVIEWED_ON,
        "review_method": REVIEW_METHOD,
        "reviewer_type": REVIEWER_TYPE,
        "human_verified": HUMAN_VERIFIED,
        "recommendation_counts": {
            "keep": decision_counts["keep"],
            "revise": decision_counts["revise"],
            "exclude": 0,
        },
        "revised_query_ids": list(REVISE_IDS),
        "pending_decision_ids": list(PENDING_DECISION_IDS),
        "changed_query_ids": changes["changed_query_ids"],
        "content_changes": changes["queries"],
        "metadata_enrichment": {
            "applies_to_all": True,
            "query_fields": [
                "status",
                "review_method",
                "reviewer_type",
                "human_verified",
                "reviewed_on",
                "review_recommendation",
                "review_note",
            ],
            "qrel_fields": [
                "status",
                "necessary",
                "course",
                "semester",
                "page",
                "section",
                "logical_doc_id",
                "version_label",
                "version_relation",
                "version_relation_to",
                "review_method",
                "reviewer_type",
                "human_verified",
                "reviewed_on",
                "review_action",
                "review_note",
            ],
            "expected_evidence": "由原文段落重建，补齐完整 quote 与版本/复核元数据。",
            "qrel_count_before": len(source_qrels),
            "qrel_count_after": len(qrels),
        },
        "human_confirmation_required": True,
        "notes": [
            "本文件是 AI 辅助审核的变更记录，不是人工审核记录。",
            "candidate 必须经队长确认后才能冻结用于正式实验。",
        ],
    }
    audit = _review_audit(new_queries)

    output_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(output_dir / "queries.jsonl", new_queries)
    write_jsonl(output_dir / "qrels.jsonl", qrels)
    (output_dir / "META.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (output_dir / "candidate_changes.json").write_text(
        json.dumps(change_document, ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    audit_path.write_text(
        json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (output_dir / "README.md").write_text(
        _readme(meta, change_document),
        encoding="utf-8",
    )
    print(
        f"wrote {output_dir}: {len(new_queries)} queries, {len(qrels)} qrels, "
        f"type={type_counts}, review={dict(decision_counts)}, "
        f"changed={changes['changed_query_ids']}"
    )


def _readme(meta: dict[str, Any], changes: dict[str, Any]) -> str:
    return f"""# v2-candidate — AI 辅助审核候选评估数据集

> **不是正式版本，不是 final，不是人工审核通过。**
> 本目录从 `v1-candidate` 派生，完成 AI 辅助的全量逐题审核建议；尚未经过真实人员逐题核验。
> `human_verified=false`。在队长明确确认前，不得冻结为正式数据集，也不得用于正式调参、
> 对照实验或对外报告中的正式指标。

## 来源与状态

- 来源：`datasets/v1-candidate`，版本 `v1-candidate`。
- `review_method`: `ai_assisted`
- `reviewer_type`: `ai`
- `human_verified`: `false`
- 状态：`{meta["status"]}`
- 题目数：{meta["query_count"]}；qrel 数：{meta["qrel_count"]}。
- 划分：tune {meta["split_counts"]["tune"]} / test {meta["split_counts"]["test"]}（与 v1 相同）。
- 类型计数：`{meta["type_counts"]}`。
- 审核建议：保留 {meta["review_summary"]["keep"]}、修订 {meta["review_summary"]["revise"]}、排除 0。
- 待队长明确决定：q014（D06/D07 版本关系）、q020（类别口径）、q035（no_answer 口径）。

## 与 v1-candidate 的差异

- 修订题目：{", ".join(changes["revised_query_ids"])}。
- 变更题目总数（含非必要证据标注）：{len(changes["changed_query_ids"])}。
- q012 的分类由 cross_semester 改为 multi_hop；课程/学期同步为程序设计基础 / 2024-2025-1；
  删除无关的 D02 p13，扩展 D01 p12 与 D09 p4 引文，重写第二条答案要点。
- q005 的题干改为函数特点与栈的调用管理，答案要点补充函数封装/参数/返回结果。
- q013 用 D01 p8 替换 p7、用 D07 p4 替换 D06 p4，并重写 SQL 子句答案要点。
- q001 的题干改为询问第3章内部排序、答案补充六种排序清单，并把 D02 p12 引文扩到完整段；
  q003 删除未支持的“退化时 O(n)”；q011 扩展 D07 p15 并新增 D07 p17；详见
  `candidate_changes.json`。
- 所有 query 与 qrel 增加 review 元数据；qrel 增加 necessary/page/section/course/semester/
  version 元数据；`expected_evidence` 由盘点中的原文段落重建。
- q007 D02 p15、q015 D08 p7 标为 `necessary=false`，题干与答案要点不变。

## 文件

- `queries.jsonl` / `qrels.jsonl`：候选数据。
- `META.json`：版本、来源、状态、计数、审核方式。
- `candidate_changes.json`：逐题前后对照与变更原因。
- `README.md`：本文件。

## 限制与使用边界

- 审核方式为 AI 辅助审核；不存在人工逐题核验记录，不计算 Cohen's Kappa，也不得宣称
  “双人独立人工标注”或“人工审核通过”。
- DOCX 的完整性已通过 zip 包检查（D05 为 9 段 + 1 表，无 word/media）；但这不等于人工审阅。
- D06/D07 的版本关系、D02/D03 与 D09/D10 的完全重复关系已记录在盘点/报告中；
  未确认的版本关系不用于 D06→D07 改进结论。
- `chunk_id` 仍为 null，`relevant_chunk_ids` 仍为空数组；这不是运行时数据库 chunk。
- 候选数据集必须等待队长确认后才能冻结。实验结果与结论必须说明数据集仍待批准。
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--inventory", type=Path, default=DEFAULT_INVENTORY)
    parser.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    args = parser.parse_args()
    _write_dataset(args.source, args.output, args.inventory, args.audit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
