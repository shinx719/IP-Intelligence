import ipaddress
import random

from openpyxl import Workbook

from app.parsers.file_import import decode_bytes, extract_from_files, load_file_text
from app.parsers.ip_extractor import extract_ips


def test_ipv4_ipv6_ports_and_brackets():
    text = "8.8.8.8:53 [2606:4700:4700::1111]:443 1.1.1.1 2606:4700:4700:0:0:0:0:1001"
    r = extract_ips(text)
    assert r.unique == ["8.8.8.8", "2606:4700:4700::1111", "1.1.1.1", "2606:4700:4700::1001"]


def test_ipv6_normalization_and_mapped_ipv4():
    r = extract_ips("2A00:1450:4001:0828:0000:0000:0000:200E ::ffff:9.9.9.9 9.9.9.9")
    assert r.unique == ["2a00:1450:4001:828::200e", "9.9.9.9"]
    assert r.duplicates == 1


def test_duplicates_removed_preserving_order():
    r = extract_ips("1.1.1.1\n8.8.8.8\n1.1.1.1\n8.8.8.8:80\n1.1.1.1")
    assert r.unique == ["1.1.1.1", "8.8.8.8"]
    assert r.total_found == 5
    assert r.duplicates == 3


def test_local_and_special_addresses_excluded():
    text = ("10.0.0.1 192.168.1.1 172.16.5.4 127.0.0.1 ::1 169.254.1.1 fe80::1%eth0 224.0.0.1 0.0.0.0 "
            "100.64.1.1 192.0.2.10 2001:db8::1 fc00::1 240.0.0.1 255.255.255.255 8.8.4.4")
    r = extract_ips(text)
    assert r.unique == ["8.8.4.4"]
    assert r.excluded_count == 15
    assert {"private", "loopback", "link_local", "multicast", "unspecified", "shared", "documentation",
            "reserved"} <= set(r.excluded)


def test_invalid_addresses_counted_not_checked():
    r = extract_ips("999.1.1.1 01.2.3.4 256.256.256.256 2001:zz::1 1.2.3.4.5 8.8.8.8")
    assert r.unique == ["8.8.8.8"]
    assert r.invalid_count == 3  # 999.1.1.1, 01.2.3.4 (ведущий ноль), 256.256.256.256
    assert "999.1.1.1" in r.invalid_samples


def test_extraction_from_log_text_ignores_times_and_versions():
    log = (
        "Dec  7 12:30:45 srv sshd[811]: Failed password for root from 45.33.32.156 port 22 ssh2\n"
        "2026-12-07T12:31:00Z nginx: 185.220.101.1 - - \"GET /wp-login.php HTTP/1.1\" 404 v1.2.3.4.5\n"
        "MAC aa:bb:cc:dd:ee:ff; src=203.0.113.9,dst=91.198.174.192\n"
    )
    r = extract_ips(log)
    assert r.unique == ["45.33.32.156", "185.220.101.1", "91.198.174.192"]
    assert r.invalid_count == 0


def test_import_1000_addresses_fast():
    rnd = random.Random(1)
    ips = set()
    while len(ips) < 1000:
        addr = ipaddress.IPv4Address(rnd.randint(0x01000000, 0xDF000000))
        if addr.is_global:
            ips.add(str(addr))
    text = "\n".join(ips) + "\n" + "\n".join(list(ips)[:100])  # + 100 дубликатов
    r = extract_ips(text)
    assert len(r.unique) == 1000
    assert r.duplicates == 100


def test_txt_cp1251_utf16_and_csv(tmp_path):
    (tmp_path / "a.txt").write_bytes("Адрес: 8.8.8.8\n".encode("cp1251"))
    (tmp_path / "b.log").write_bytes("от 1.1.1.1".encode("utf-16"))
    (tmp_path / "c.csv").write_text("ip;comment\n9.9.9.9;\"x, 2606:4700::1111\"\n", encoding="utf-8-sig")
    assert "8.8.8.8" in load_file_text(tmp_path / "a.txt")
    assert decode_bytes("тест".encode("utf-8")) == "тест"
    result, errors = extract_from_files([tmp_path / "a.txt", tmp_path / "b.log", tmp_path / "c.csv",
                                         tmp_path / "missing.txt"])
    assert result.unique == ["8.8.8.8", "1.1.1.1", "9.9.9.9", "2606:4700::1111"]
    assert len(errors) == 1


def test_xlsx_import(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["IP", "Порт"])
    ws.append(["45.33.32.156", 22])
    ws.append(["10.0.0.1", 80])
    wb.create_sheet("Второй").append(["лог: 185.220.101.1:9001"])
    wb.save(tmp_path / "list.xlsx")
    result, errors = extract_from_files([tmp_path / "list.xlsx"])
    assert errors == []
    assert result.unique == ["45.33.32.156", "185.220.101.1"]
    assert result.excluded_count == 1
