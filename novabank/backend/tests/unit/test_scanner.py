import struct
import zlib

import pytest

from novabank.errors import UploadRejected
from novabank.uploads.scanner import UploadScanner

S = UploadScanner.default(5 * 1024 * 1024)
GOOD_PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


def png(extra=b""):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
        + chunk(b"IEND", b"")
        + extra
    )


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 20 + b"\xff\xd9"


@pytest.mark.parametrize(
    "name,data", [("a.pdf", GOOD_PDF), ("a.png", png()), ("a.JPG", JPEG), ("my receipt (1).pdf", GOOD_PDF)]
)
def test_clean(name, data):
    assert S.scan(name, data).mime


def pdf_with(extra: bytes):
    return GOOD_PDF.replace(b"trailer", extra + b"\ntrailer")


@pytest.mark.parametrize(
    "name,data",
    [
        ("eicar.pdf", EICAR),
        ("js.pdf", pdf_with(b"<</S/JavaScript/JS(app.alert(1))>>")),
        ("obf.pdf", pdf_with(b"<</S/J#61vaScript>>")),
        ("obf2.pdf", pdf_with(b"<</S/#4aS>>")),
        ("open.pdf", pdf_with(b"<</OpenAction 3 0 R>>")),
        ("launch.pdf", pdf_with(b"<</S/Launch>>")),
        ("emb.pdf", pdf_with(b"<</Type/EmbeddedFile>>")),
        ("exe.pdf", b"MZ\x90\x00\x03" + b"\x00" * 200),
        ("a.pdf.exe", GOOD_PDF),
        ("a.exe", b"MZ"),
        ("a.html", b"<script>1</script>"),
        ("a.svg", b"<svg onload=1>"),
        ("poly.png", png(b"<?php system($_GET[0]); ?>")),
        ("tail.png", png(b"MZ\x90\x00")),
        ("fake.jpg", b"GIF89a...."),
        ("badcrc.png", png().replace(b"IDAT", b"IDAX")),
        ("empty.pdf", b""),
        ("noeof.pdf", b"%PDF-1.4\nhello"),
        (".hidden.pdf", GOOD_PDF),
        ("noext", GOOD_PDF),
        ("big.pdf", GOOD_PDF + b"0" * (5 * 1024 * 1024)),
        ("x.png", png()[:-5]),
    ],
)
def test_rejected(name, data):
    with pytest.raises(UploadRejected):
        S.scan(name, data)


def test_compressed_js_inside_pdf_stream_detected():
    body = zlib.compress(b"<</S/JavaScript/JS(evil)>>")
    pdf = b"%PDF-1.5\n4 0 obj<</Filter/FlateDecode>>stream\n" + body + b"\nendstream\nendobj\n%%EOF\n"
    with pytest.raises(UploadRejected):
        S.scan("z.pdf", pdf)


def test_decompression_bomb_rejected():
    body = zlib.compress(b"\x00" * (20 * 1024 * 1024))
    pdf = b"%PDF-1.5\n4 0 obj<</Filter/FlateDecode>>stream\n" + body + b"\nendstream\nendobj\n%%EOF\n"
    with pytest.raises(UploadRejected):
        S.scan("bomb.pdf", pdf)


def test_path_traversal_name_is_sanitised():
    assert S.scan("../../etc/passwd.pdf", GOOD_PDF).name == "passwd.pdf"


def test_clamav_fail_closed(monkeypatch):
    s = UploadScanner.default(1024 * 1024, clamd_host="127.0.0.1", clamd_port=1)  # nothing listens -> must refuse
    with pytest.raises(UploadRejected):
        s.scan("a.pdf", GOOD_PDF)
