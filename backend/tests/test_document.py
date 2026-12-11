from sefs.document import chunk_pages, clean_text, extract, sha256_file, summarize
from sefs.document.extract import Page

from conftest import DOCS, write_pdf


def test_clean_text_keeps_technical_tokens():
    raw = "Using C++ and node.js   with F1-score\x00 v2.1\r\n\r\n\r\n\r\nnext para-\ngraph"
    out = clean_text(raw)
    for token in ("C++", "node.js", "F1-score", "v2.1", "paragraph"):
        assert token in out
    assert "\x00" not in out and "\n\n\n" not in out


def test_summarize_cuts_at_sentence():
    text = "First sentence here. " * 30
    s = summarize(text, 100)
    assert len(s) <= 101 and s.endswith(".")


def test_chunks_overlap_and_cover_text():
    text = " ".join(f"word{i}." for i in range(1000))
    chunks = chunk_pages([Page(1, text)], size=300, overlap=50)
    assert len(chunks) > 5
    assert all(len(c.text) <= 300 for c in chunks)
    assert all(c.page == 1 for c in chunks)
    # consecutive chunks share text (overlap)
    assert chunks[0].text[-20:].split()[-1] in chunks[1].text


def test_chunks_never_cross_pages():
    chunks = chunk_pages([Page(1, "a " * 50), Page(2, "b " * 50)], size=1000, overlap=10)
    assert [c.page for c in chunks] == [1, 2]


def test_extract_txt_encodings(tmp_path):
    p = tmp_path / "u16.txt"
    p.write_bytes("héllo wörld".encode("utf-16"))
    assert extract(p).text == "héllo wörld"
    p2 = tmp_path / "cp.txt"
    p2.write_bytes("caf\xe9 cr\xe8me".encode("latin-1"))
    assert "caf" in extract(p2).text
    p3 = tmp_path / "empty.txt"
    p3.write_text("   \n ")
    assert extract(p3).status == "empty"


def test_extract_pdf_ok_corrupt_and_encrypted(tmp_path):
    good = tmp_path / "good.pdf"
    write_pdf(good, DOCS["scan_001"])
    doc = extract(good)
    assert doc.status == "ok" and "convolution" in doc.text.lower() and doc.page_count == 1

    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.4 this is not really a pdf")
    assert extract(bad).status in ("error", "empty")

    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    enc = tmp_path / "enc.pdf"
    d = fitz.open()
    d.new_page().insert_text((50, 50), "secret")
    d.save(enc, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
    d.close()
    assert extract(enc).status == "encrypted"


def test_extract_truncates(tmp_path):
    p = tmp_path / "big.txt"
    p.write_text("x" * 5000)
    doc = extract(p, max_chars=1000)
    assert doc.truncated and len(doc.text) == 1000


def test_sha256_streaming(tmp_path):
    p = tmp_path / "a.txt"
    p.write_bytes(b"abc")
    assert sha256_file(p) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
