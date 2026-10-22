"""法规知识库：CRUD、上传解析、检索隔离、时效标记（Improvement.md §4）。"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from app import auth, db
from app.pipeline import kb_extract, rag
from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def other_user():
    salt, digest = auth.hash_password("other-password-1")
    user = db.create_user(username="kb-other", password_hash=digest, salt=salt, role="user")
    yield user
    if db.get_user(user["id"]):
        db.delete_user(user["id"])


def _upload(client, kb_id, content: bytes, filename="regs.txt", **meta):
    data = {k: v for k, v in meta.items() if v is not None}
    return client.post(f"/api/kb/{kb_id}/documents",
                       files={"file": (filename, io.BytesIO(content), "application/octet-stream")},
                       data=data)


def test_kb_crud_and_permissions(client, test_user, other_user):
    # 创建个人库
    res = client.post("/api/kb", json={"name": "欧盟法规库", "description": "EU regs"})
    assert res.status_code == 201
    kb = res.json()
    assert kb["scope"] == "personal" and kb["ownerId"] == test_user["id"]

    # 非 admin 不能建公共库（依赖注入换成普通用户身份验证）
    app.dependency_overrides[auth.current_user] = lambda: other_user
    try:
        assert client.post("/api/kb", json={"name": "pub", "scope": "public"}).status_code == 403
    finally:
        app.dependency_overrides[auth.current_user] = lambda: test_user
    pub = client.post("/api/kb", json={"name": "公共法规库", "scope": "public"})
    assert pub.status_code == 201 and pub.json()["ownerId"] is None

    # 列表只含自己 + 公共
    names = [k["name"] for k in client.get("/api/kb").json()]
    assert "欧盟法规库" in names and "公共法规库" in names

    # 他人不可见个人库
    other_kb = db.create_kb("他人私有库", "", "personal", other_user["id"])
    assert client.get(f"/api/kb/{other_kb['id']}/documents").status_code == 404
    db.delete_kb(other_kb["id"])

    # 更新与删除
    assert client.put(f"/api/kb/{kb['id']}", json={"description": "updated"}).status_code == 200
    assert client.delete(f"/api/kb/{kb['id']}").status_code == 200
    assert db.get_kb(kb["id"]) is None
    db.delete_kb(pub.json()["id"])


def test_document_upload_extract_index_search(client, test_user):
    kb = client.post("/api/kb", json={"name": "广告法库"}).json()
    text = ("中华人民共和国广告法\n\n第九条 广告不得使用『国家级』『最高级』『最佳』等用语。\n\n"
            "第二十八条 广告以虚假或者引人误解的内容欺骗、误导消费者的，构成虚假广告。") * 3
    res = _upload(client, kb["id"], text.encode("utf-8"), "ad-law.txt",
                  title="广告法", source="全国人大", market="CN", language="zh",
                  publishDate="2021-01-01", effectiveDate="2021-02-01",
                  sourceUrl="https://example.com/ad-law")
    assert res.status_code == 201, res.text
    doc = res.json()
    assert doc["status"] == "indexed"
    assert doc["chunkCount"] > 0
    assert doc["market"] == "CN" and doc["effectiveDate"] == "2021-02-01"

    docs = client.get(f"/api/kb/{kb['id']}/documents").json()
    assert len(docs) == 1 and docs[0]["status"] == "indexed"

    # 检索命中用户文档，带来源定位
    hits = client.get("/api/kb-search?q=" + "最高级 最佳 用语").json()["results"]
    assert any(h["source"] == "广告法" for h in hits)

    # 原文查看（人工核验）
    content = client.get(f"/api/kb/{kb['id']}/documents/{doc['id']}/content").json()
    assert "广告法" in content["content"]

    # 标记可能过期 → 检索结果带提示
    client.put(f"/api/kb/{kb['id']}/documents/{doc['id']}", json={"flaggedOutdated": True})
    hits = client.get("/api/kb-search?q=" + "最高级 最佳 用语").json()["results"]
    flagged = [h for h in hits if h["source"] == "广告法"]
    assert flagged and all(h["flaggedOutdated"] for h in flagged)
    assert any("待核验" in h["snippet"] for h in flagged)

    # 重新索引 + 删除清理索引
    assert client.post(f"/api/kb/{kb['id']}/documents/{doc['id']}/reindex").status_code == 200
    assert client.delete(f"/api/kb/{kb['id']}/documents/{doc['id']}").status_code == 200
    assert not db.kb_chunks_for_retrieval(test_user["id"], [kb["id"]])
    db.delete_kb(kb["id"])


def test_retrieval_isolated_between_users(client, other_user):
    kb = client.post("/api/kb", json={"name": "私有秘方库"}).json()
    secret = "内部代号蓝海豚计划的特殊合规条款，仅供本公司使用。" * 5
    _upload(client, kb["id"], secret.encode("utf-8"), "secret.txt", title="蓝海豚")

    # 属主可检索
    mine = rag.retrieve("蓝海豚 合规条款", k=5, owner_id=None, kb_ids=None)  # 内置库不应命中
    assert not any(h.get("source") == "蓝海豚" for h in mine)
    owner_hits = rag.retrieve("蓝海豚 合规条款", k=5, owner_id=db.get_user_by_name("tester")["id"])
    assert any(h.get("source") == "蓝海豚" for h in owner_hits)
    # 其他用户检索不到私有库（Improvement.md 4.2 越权防护）
    other_hits = rag.retrieve("蓝海豚 合规条款", k=5, owner_id=other_user["id"])
    assert not any(h.get("source") == "蓝海豚" for h in other_hits)
    db.delete_kb(kb["id"])


def test_upload_validation(client):
    kb = client.post("/api/kb", json={"name": "校验库"}).json()
    # 不支持的类型
    res = _upload(client, kb["id"], b"MZ\x90\x00", "evil.exe")
    assert res.status_code == 201 and res.json()["status"] == "failed"
    assert "unsupported file type" in res.json()["error"]
    # 内容嗅探：txt 外壳包 PDF
    res = _upload(client, kb["id"], b"%PDF-1.7 fake", "fake.txt")
    assert res.json()["status"] == "failed"
    # 损坏 docx
    res = _upload(client, kb["id"], b"not a zip", "broken.docx")
    assert res.json()["status"] == "failed"
    # 空文件
    res = _upload(client, kb["id"], b"", "empty.txt")
    assert res.json()["status"] == "failed"
    # 合法 markdown
    md = "## 第一节\n\n" + ("合规要求内容。" * 30)
    res = _upload(client, kb["id"], md.encode("utf-8"), "ok.md", title="MD文档")
    assert res.json()["status"] == "indexed"
    db.delete_kb(kb["id"])


def test_extract_docx_and_pdf_smoke():
    # DOCX：python-docx 生成 → 提取
    import docx

    buf = io.BytesIO()
    document = docx.Document()
    document.add_paragraph("欧盟 REACH 法规要求化学品注册。")
    document.save(buf)
    text = kb_extract.extract_text("reach.docx", buf.getvalue())
    assert "REACH" in text

    # PDF：pypdf 生成空白 PDF 无文本层 → 明确报错（不静默索引空文档）
    from pypdf import PdfWriter

    buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.write(buf)
    with pytest.raises(kb_extract.DocumentExtractError, match="no text layer"):
        kb_extract.extract_text("blank.pdf", buf.getvalue())
