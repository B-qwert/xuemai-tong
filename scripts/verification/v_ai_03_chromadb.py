"""V-AI-03：ChromaDB 最小技术验证。

★ 本脚本只在**临时目录**中操作，不污染正式业务数据库。
★ 使用 Ollama 提供的真实向量，**不让 ChromaDB 隐式下载默认模型**。
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.rag.embedding import get_embedding_provider


def cos_sim(a: list[float], b: list[float]) -> float:
    """计算余弦相似度（输入应已归一化）。"""
    return sum(x * y for x, y in zip(a, b))


def main() -> None:  # noqa: C901, PLR0915 - 验证脚本允许较长
    """执行 ChromaDB 验证。"""
    print("=" * 72)
    print("V-AI-03 ChromaDB 验证")
    print("=" * 72)

    print(f"\nChromaDB 版本: {chromadb.__version__}")

    corpus = json.loads(
        Path("../evaluation/fixtures/synthetic-corpus.json").read_text(encoding="utf-8")
    )
    docs = corpus["documents"]
    print(f"语料: {len(docs)} 条文档")

    provider = get_embedding_provider()

    # ---------- 1. 临时目录 + PersistentClient ----------
    # ★ 临时目录放在项目内被 Git 忽略的位置，不放 C 盘
    base = Path(__file__).resolve().parent.parent.parent / "_tmp_verify"
    base.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="chroma_", dir=str(base)))
    print(f"\n临时目录: {tmpdir}")

    try:
        client = chromadb.PersistentClient(
            path=str(tmpdir),
            settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True),
        )
        print("  ✅ PersistentClient 创建成功")

        # ---------- 2. 创建集合（显式 Cosine） ----------
        collection = client.create_collection(
            name="verify_chunks",
            metadata={"hnsw:space": "cosine"},
            embedding_function=None,  # ★ 禁止隐式下载模型
        )
        print(f"  ✅ Collection 创建成功: {collection.name}")
        print(f"     距离度量: {collection.metadata}")

        # ---------- 3. 写入（显式传 embedding） ----------
        texts = [d["text"] for d in docs]
        emb = provider.embed_documents(texts)
        print(f"  ✅ 向量化完成: {emb.count} 条, 维度 {emb.dim}, 归一化={emb.normalized}")

        ids = [d["doc_id"] for d in docs]
        metadatas: list[dict[str, Any]] = [
            {
                "user_id": "user_default",
                "semester_id": d["semester"],
                "course_id": d["course"],
                "document_id": d["doc_id"],
                "document_version_id": f"{d['doc_id']}_v1",
                "chunk_id": f"{d['doc_id']}_c0",
                "source_type": "synthetic",
                "page_number": 1,
                "indexing_status": "ready",
            }
            for d in docs
        ]
        collection.add(ids=ids, embeddings=emb.vectors, documents=texts, metadatas=metadatas)
        print(f"  ✅ 写入完成，集合计数: {collection.count()}")

        # ---------- 4. 向量检索 ----------
        q = "梯度下降怎么优化参数"
        qv = provider.embed_query(q)
        res = collection.query(query_embeddings=[qv], n_results=3)
        print(f"\n  [检索] 查询: {q}")
        for i, (doc_id, dist, doc) in enumerate(
            zip(
                res["ids"][0],
                res["distances"][0],
                res["documents"][0],
                strict=True,
            )
        ):
            sim = 1 - dist
            print(f"    {i + 1}. {doc_id}  distance={dist:.4f}  similarity={sim:.4f}")
            print(f"       {doc[:40]}...")

        # ---------- 5. Cosine 距离定义验证 ----------
        print("\n  [验证] Cosine 距离定义（1 - distance = similarity）")
        # 用已知向量自检：同一向量距离应为 0
        self_res = collection.query(query_embeddings=[emb.vectors[0]], n_results=1)
        self_dist = self_res["distances"][0][0]
        print(f"    同一向量自查询 distance = {self_dist:.6f}（应 ≈ 0）")
        # 用余弦相似度手工验证
        got_sim = 1 - res["distances"][0][0]
        manual_sim = cos_sim(qv, emb.vectors[ids.index(res["ids"][0][0])])
        print(f"    ChromaDB similarity = {got_sim:.6f}")
        print(f"    手工 cos(query, doc) = {manual_sim:.6f}")
        print(f"    差值 = {abs(got_sim - manual_sim):.8f}（应 ≈ 0）")

        # ---------- 6. 元数据过滤 ----------
        print("\n  [验证] 元数据过滤")
        tests: list[tuple[str, dict[str, Any], int]] = [
            ("user_id=user_default", {"user_id": "user_default"}, len(docs)),
            ("course_id=高等数学", {"course_id": "高等数学"}, 3),
            ("semester_id=大二下", {"semester_id": "大二下"}, 5),
            ("indexing_status=ready", {"indexing_status": "ready"}, len(docs)),
            (
                "组合: 高等数学+ready",
                {"$and": [{"course_id": "高等数学"}, {"indexing_status": "ready"}]},
                3,
            ),
            ("user_id=other_user", {"user_id": "other_user"}, 0),
        ]
        for label, where, expect in tests:
            r = collection.get(where=where)
            n = len(r["ids"])
            ok = "✅" if n == expect else "❌"
            print(f"    {ok} {label}: 返回 {n} 条（预期 {expect}）")

        # ---------- 7. 用户隔离检索 ----------
        print("\n  [验证] 用户隔离检索")
        r_ok = collection.query(
            query_embeddings=[qv], n_results=5, where={"user_id": "user_default"}
        )
        r_bad = collection.query(
            query_embeddings=[qv], n_results=5, where={"user_id": "other_user"}
        )
        print(f"    默认用户: {len(r_bad['ids'][0]) if r_bad['ids'] else 0} vs 默认用户 {len(r_ok['ids'][0])} 条")
        print(f"    other_user 检索结果数: {len(r_bad['ids'][0]) if r_bad['ids'] else 0}（应为 0）")

        # ---------- 8. 非 ready 数据不进入结果 ----------
        print("\n  [验证] 非 ready 数据过滤")
        collection.add(
            ids=["D_PENDING"],
            embeddings=[provider.embed_documents(["这是一条待处理的文档内容"]).vectors[0]],
            documents=["这是一条待处理的文档内容"],
            metadatas=[
                {
                    "user_id": "user_default",
                    "course_id": "机器学习",
                    "indexing_status": "pending",
                }
            ],
        )
        r_ready = collection.query(
            query_embeddings=[qv], n_results=20, where={"indexing_status": "ready"}
        )
        pending_in_result = "D_PENDING" in r_ready["ids"][0]
        print(f"    ready 过滤后是否含 D_PENDING: {pending_in_result}（应为 False）")

        # ---------- 9. Upsert ----------
        print("\n  [验证] Upsert")
        collection.upsert(
            ids=["D01"],
            embeddings=[provider.embed_documents(["导数的定义（已更新版本）"]).vectors[0]],
            documents=["导数的定义（已更新版本）"],
            metadatas=[
                {
                    "user_id": "user_default",
                    "course_id": "高等数学",
                    "indexing_status": "ready",
                    "revision": 2,
                }
            ],
        )
        got = collection.get(ids=["D01"])
        print(f"    更新后内容: {got['documents'][0][:30]}")
        print(f"    更新后 metadata.revision: {got['metadatas'][0].get('revision')}")
        print(f"    集合总数（应仍为 {len(docs) + 1}）: {collection.count()}")

        # ---------- 10. 删除 ----------
        print("\n  [验证] 删除")
        collection.delete(ids=["D14"])
        r_after = collection.query(query_embeddings=[qv], n_results=30)
        still_there = "D14" in r_after["ids"][0]
        print(f"    删除 D14 后仍被检索到: {still_there}（应为 False）")
        print(f"    删除后计数: {collection.count()}")

        # ---------- 11. 持久化：关闭后重新打开 ----------
        print("\n  [验证] 持久化")
        count_before = collection.count()
        del collection
        del client

        client2 = chromadb.PersistentClient(
            path=str(tmpdir),
            settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True),
        )
        col2 = client2.get_collection(name="verify_chunks", embedding_function=None)
        count_after = col2.count()
        print(f"    重新打开前 {count_before} 条，后 {count_after} 条")
        print(f"    {'✅ 一致' if count_before == count_after else '❌ 不一致'}")

        r2 = col2.query(query_embeddings=[qv], n_results=3)
        print(f"    重新打开后检索 Top-1: {r2['ids'][0][0]}")

        # ---------- 12. 维度不一致行为 ----------
        print("\n  [验证] 维度不一致行为")
        try:
            col2.add(
                ids=["DIM_BAD"],
                embeddings=[[0.1] * 512],  # 错误维度
                documents=["维度错误的向量"],
                metadatas=[{"user_id": "user_default"}],
            )
            print("    ⚠️ 未拒绝错误维度（需记录实际行为）")
        except Exception as exc:  # noqa: BLE001 - 记录真实异常类型
            print(f"    ✅ 拒绝错误维度: {type(exc).__name__}")
            print(f"       消息摘要: {str(exc)[:80]}")

        # ---------- 13. 集合列表 ----------
        print(f"\n  最终集合列表: {client2.list_collections()}")

    finally:
        # 清理临时目录
        try:
            shutil.rmtree(tmpdir, ignore_errors=True)
            print(f"\n  已清理临时目录: {tmpdir}")
        except Exception as exc:  # noqa: BLE001
            print(f"  ⚠️ 清理失败: {exc}")

    print("\n" + "=" * 72)
    print("ChromaDB 验证完成")
    print("=" * 72)


if __name__ == "__main__":
    main()
