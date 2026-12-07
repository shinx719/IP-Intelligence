"""Ввод для SOC: обезвреженные IOC, форматы журналов (Syslog, CEF, LEEF, JSON, XML, URL, Windows, ASA),
поля Source/Destination без угадывания, автоанализ без расхода API, подсветка, исключение адресов,
«Оставить только IP», копирование, большие объёмы текста."""

import time
from pathlib import Path

from tests.ui_helpers import close_window, make_window  # noqa: I001  (offscreen)

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QApplication, QMessageBox

from app.api.client import AbuseIPDBClient
from app.api.demo import DemoClient
from app.core.paths import data_dir, db_path
from app.core.settings import Settings
from app.database.repository import Repository
from app.parsers.ip_extractor import extract_ips, iter_occurrences, refang
from app.parsers.log_fields import field_direction, key_direction
from app.services.import_service import summarize_text
from app.ui import check_page as cp
from app.ui import ip_preview as ipv
from tests.layout_audit import audit

SOC_LOGS = (Path(__file__).parent / "data" / "soc_logs.txt").read_text(encoding="utf-8")

# адрес -> явно указанное направление в tests/data/soc_logs.txt
EXPECTED_DIRECTIONS = {
    "185.220.101.34": {"src"}, "10.0.0.5": {"dst"},  # iptables / UFW (RFC 5424 syslog)
    "185.220.101.45": {"src"}, "10.1.2.3": {"dst"}, "91.198.174.192": {"src"},  # CEF + sourceTranslatedAddress
    "45.33.32.157": {"src"}, "10.0.0.10": {"dst"},  # LEEF (разделитель ^)
    "185.220.101.2": {"src"}, "8.8.8.8": {"dst"},  # FortiGate key=value
    "185.220.101.3": {"src"}, "1.1.1.1": {"dst"},  # JSON ECS, вложенные source.ip / destination.ip
    "2a0b:f4c2::1": {"src"}, "10.0.0.20": {"dst"},  # Suricata EVE JSON, IPv6
    "10.0.0.30": {"src"}, "104.16.249.249": {"dst"},  # Windows XML 5156 <Data Name="SourceAddress">
    "45.33.32.158": {"src"},  # Windows 4625 «Source Network Address:»
    "185.220.101.7": {"src"}, "9.9.9.9": {"dst"},  # URL-параметры
    "185.220.101.9": {"src"}, "10.0.0.40": {"dst"},  # Cisco ASA «src outside:… dst inside:…»
    "185.220.101.11": {"src"}, "185.220.101.12": {"src"},  # XML <Source><Ip>, <src_ip>
    "185.220.101.13": {"src"}, "172.16.0.5": {"dst"},  # тикет «Source IP: … Destination IP: …»
    "185.220.101.14": {"src"}, "185.220.101.15": {"src"},  # JSON-список src_ips
}
# направление явно не указано — не угадывается
NO_DIRECTION = ["45.33.32.156",  # sshd «from»
                "185.220.101.5",  # Windows 4625 IpAddress
                "185.220.101.6", "8.8.4.4",  # nginx access log, URL в параметре redirect
                "185.220.101.8", "45.33.32.159", "77.88.8.8",  # IOC из письма
                "185.220.101.10", "10.0.0.50",  # PAN-OS CSV (позиция колонки — не имя поля)
                "10.0.0.60", "198.51.100.7"]  # <Target><Ip>, «Reporter IP»


# ====================================================================== разбор
@pytest.mark.parametrize("text, original", [
    ("IOC 8[.]8[.]8[.]8 seen", "8[.]8[.]8[.]8"),
    ("IOC 8(.)8(.)8(.)8 seen", "8(.)8(.)8(.)8"),
    ("c2=9{.}9.9[dot]9;", "9{.}9.9[dot]9"),
    ("hxxps://185[.]220[.]101[.]8:8443/x", "185[.]220[.]101[.]8"),
    ("1[.]1[.]1[.]1, 8.8.8.8 и 1(.)0(.)0(.)1", "1[.]1[.]1[.]1"),
    ("[2606:4700::1111]:443 и 9(.)9(.)9(.)9", "2606:4700::1111"),
])
def test_defanged_iocs_positions_in_source_text(text, original):
    occurrences = list(iter_occurrences(text))
    assert occurrences
    first = occurrences[0]
    assert text[first.start:first.end] == original  # подсветка точно по исходному тексту
    for occ in occurrences:
        assert occ.ip is not None
        assert occ.defanged == (text[occ.start:occ.end] != occ.candidate)


def test_defanged_extraction_and_counts():
    r = extract_ips("8[.]8[.]8[.]8 8(.)8(.)8(.)8 8.8.8.8 10[.]0[.]0[.]1 999[.]1[.]1[.]1 example[.]com")
    assert r.unique == ["8.8.8.8"] and r.duplicates == 2
    assert r.excluded_ips == ["10.0.0.1"] and r.invalid_count == 1
    assert r.defanged == 3  # некорректный адрес не считается обезвреженным вхождением
    text, marks, shifts = refang("a[.]b(.)c")
    assert text == "a.b.c" and shifts == [2, 4]


def test_soc_log_formats_extracted():
    r = extract_ips(SOC_LOGS)
    expected_global = {ip for ip in [*EXPECTED_DIRECTIONS, *NO_DIRECTION]
                       if not ip.startswith(("10.", "172.16.", "198.51.100."))}
    assert set(r.unique) == expected_global
    assert {"10.0.0.5", "10.1.2.3", "172.16.0.5", "198.51.100.7", "0.0.0.0"} <= set(r.excluded_ips)
    assert r.invalid_count == 0  # MAC-адреса, время, версии (7.2.5) — не адреса
    assert r.defanged == 2


def test_soc_log_directions_are_explicit_only():
    r = extract_ips(SOC_LOGS)
    assert {ip: dirs for ip, dirs in r.directions.items()} == EXPECTED_DIRECTIONS
    for ip in NO_DIRECTION:
        assert ip not in r.directions, ip


@pytest.mark.parametrize("key, direction", [
    ("src", "src"), ("SRC", "src"), ("src_ip", "src"), ("srcip", "src"), ("Source IP", "src"),
    ("source.ip", "src"), ("source.nat.ip", "src"), ("SourceAddress", "src"), ("sourceTranslatedAddress", "src"),
    ("srcPostNAT", "src"), ("Source Network Address", "src"), ("src_ips", "src"),
    ("dst", "dst"), ("dst_ip", "dst"), ("dest_ip", "dst"), ("DestAddress", "dst"), ("Destination IP", "dst"),
    ("destination.ip", "dst"), ("dstip", "dst"), ("destinationTranslatedAddress", "dst"),
    ("ip", None), ("IpAddress", None), ("client_ip", None), ("remote_addr", None), ("from", None),
    ("target", None), ("Reporter IP", None), ("srcport", None), ("source_port", None), ("spt", None),
])
def test_key_direction(key, direction):
    assert key_direction(key) == direction


@pytest.mark.parametrize("line, direction", [
    ('{"source": {\n  "address": "x",\n  "ip": "1.2.3.4"', "src"),  # ECS, многострочный JSON
    ('{"destination":{"nat":{"ip":"1.2.3.4"', "dst"),
    ('{"client":{"ip":"1.2.3.4"', None),
    ('<event src="1.2.3.4', "src"),
    ("Accepted publickey for user0042 from 1.2.3.4", None),
    ("1.2.3.4", None),
])
def test_field_direction_contexts(line, direction):
    start = line.index("1.2.3.4")
    assert field_direction(line, start) == direction


def test_selection_filter_exclusions_and_cache(isolated_home):
    repo = Repository.open(db_path())
    repo.close()
    summary = summarize_text(SOC_LOGS, db_path(), max_age_days=90, verbose=True, ttl_hours=24, use_cache=False)
    summary.cached = ["185.220.101.34", "8.8.4.4"]
    everything = summary.select()
    assert everything.ips == summary.extraction.unique and everything.cached == 2
    assert everything.to_request == len(everything.ips) - 2
    src = summary.select("src")
    assert set(src.ips) == {ip for ip in summary.extraction.unique if EXPECTED_DIRECTIONS.get(ip) == {"src"}}
    assert "45.33.32.156" in src.filtered  # направление не указано — не считается источником
    dst = summary.select("dst", user_excluded={"8.8.8.8"})
    assert dst.ips == ["1.1.1.1", "104.16.249.249", "9.9.9.9"] and dst.user_excluded == ["8.8.8.8"]
    assert "исключено: " in summary.describe(dst) and "к запросу в API: 3" in summary.describe(dst)
    details = summary.exclusion_details(dst)
    assert "исключены вручную: 1" in details and "не указаны в выбранном поле" in details


def test_large_log_extraction_is_linear():
    lines = [line for line in SOC_LOGS.splitlines() if not line.startswith("#")]
    big = "\n".join(lines[i % len(lines)].replace("185.220.101.", f"185.{i % 200}.{(i // 200) % 250}.")
                    for i in range(20000))
    started = time.perf_counter()
    r = extract_ips(big)
    elapsed = time.perf_counter() - started
    assert len(r.unique) > 10000 and r.directions
    assert elapsed < 15, elapsed  # ≈1,5 с на машине разработки; запас для медленных CI


# ====================================================================== раздел «Проверка IP»
def wait_analysis(page, qtbot, timeout=20000):
    qtbot.waitUntil(lambda: page.analysis_ready, timeout=timeout)
    QApplication.processEvents()


def formats_by_text(page) -> dict[str, QTextCharFormat]:
    selections = page.input.extraSelections()
    return {s.cursor.selectedText(): QTextCharFormat(s.format) for s in selections}


@pytest.fixture
def window(qtbot):
    win = make_window(qtbot, Settings(demo_mode=True), size=(1366, 768))
    win.navigate(0)
    yield win
    if win.state.is_running:
        win.state.stop()
        win.state.worker.wait(10000)
    close_window(win)


@pytest.mark.ui
def test_auto_analysis_is_debounced_and_local(window, qtbot, monkeypatch):
    calls = []

    async def forbidden(*args, **kwargs):
        calls.append(args)
        raise AssertionError("API не должен вызываться при анализе")

    monkeypatch.setattr(AbuseIPDBClient, "check", forbidden)
    monkeypatch.setattr(DemoClient, "check", forbidden)
    page = window.check_page
    sessions_before = len(window.state.repo.list_sessions())
    page.input.setPlainText("Failed password from 45.33.32.156 port 22")
    assert not page.analysis_ready  # анализ — после паузы, а не на каждое изменение
    assert cp.ANALYSIS_DELAY_MS in range(250, 401)
    qtbot.wait(cp.ANALYSIS_DELAY_MS // 2)
    page.input.moveCursor(QTextCursor.MoveOperation.End)
    page.input.insertPlainText("\nsrc=8[.]8[.]8[.]8")
    assert page._debounce.isActive()
    wait_analysis(page, qtbot)
    assert page.preview_model.ips() == ["45.33.32.156", "8.8.8.8"]
    assert "к запросу в API: 2" in page.summary_label.text()
    assert "Ожидаемый расход лимита API: 2" in page.summary_details.text()
    assert "Обезвреженных записей" in page.summary_details.text()
    assert calls == [] and len(window.state.repo.list_sessions()) == sessions_before
    assert not window.state.is_running


@pytest.mark.ui
def test_highlighting_marks_states_not_only_by_color(window, qtbot):
    page = window.check_page
    page.input.setPlainText("45.33.32.156 10.0.0.1 999.1.1.1 8(.)8(.)8(.)8 src=1.1.1.1")
    wait_analysis(page, qtbot)
    page.preview_model.setData(page.preview_model.index(page.preview_model.ips().index("1.1.1.1")), 0, 10)
    page.highlighter.refresh()
    fmt = formats_by_text(page)
    assert set(fmt) == {"45.33.32.156", "10.0.0.1", "999.1.1.1", "8(.)8(.)8(.)8", "1.1.1.1"}
    assert fmt["45.33.32.156"].background().color().alpha() > 0
    assert fmt["8(.)8(.)8(.)8"].background() == fmt["45.33.32.156"].background()
    assert fmt["10.0.0.1"].underlineStyle() == QTextCharFormat.UnderlineStyle.DotLine
    assert fmt["999.1.1.1"].underlineStyle() == QTextCharFormat.UnderlineStyle.WaveUnderline
    assert fmt["1.1.1.1"].fontStrikeOut()  # исключён вручную
    # тема меняется — цвета подсветки берутся из новой темы
    window.apply_theme("light")
    page.highlighter.refresh()
    accent = window.state.themes.saved().colors["accent"]
    assert formats_by_text(page)["45.33.32.156"].background().color().name() == accent


@pytest.mark.ui
def test_exclusion_filter_and_start_use_selected_addresses(window, qtbot):
    page = window.check_page
    page.input.setPlainText(SOC_LOGS)
    wait_analysis(page, qtbot)
    model = page.preview_model
    index = model.index(model.ips().index("185.220.101.2"))
    model.setData(index, 0, 10)  # снять флажок
    assert model.state_of(index.row()) == ipv.MANUAL
    assert "185.220.101.2" not in page.selection().ips
    page.field_filter.setCurrentIndex(page.field_filter.findData("src"))
    sel = page.selection()
    assert "185.220.101.2" in sel.user_excluded and "45.33.32.156" in sel.filtered
    assert all(EXPECTED_DIRECTIONS.get(ip) == {"src"} for ip in sel.ips)
    assert page.input.toPlainText() == SOC_LOGS  # исходный текст не изменился
    page.btn_start.click()
    qtbot.waitUntil(lambda: window.state.current_session_id is not None, timeout=10000)
    assert window.state.repo.session_ips(window.state.current_session_id) == sel.ips
    qtbot.waitUntil(lambda: not window.state.is_running, timeout=60000)
    page.btn_include_all.click()
    assert page.selection().user_excluded == []


@pytest.mark.ui
def test_keep_only_ips_is_explicit_and_undoable(window, qtbot):
    page = window.check_page
    page.input.setPlainText(SOC_LOGS)
    page.btn_only_ips.click()  # анализ ещё не готов — действие выполнится сразу после него
    wait_analysis(page, qtbot)
    expected = page._summary.extraction.unique if page._summary else []
    qtbot.waitUntil(lambda: page.input.toPlainText() == "\n".join(expected), timeout=5000)
    wait_analysis(page, qtbot)
    assert page.preview_model.ips() == expected  # частные/служебные адреса в текст не возвращаются
    page.input.undo()
    assert page.input.toPlainText() == SOC_LOGS


@pytest.mark.ui
def test_copy_extracted_ips(window, qtbot):
    page = window.check_page
    page.input.setPlainText("IOC: 185[.]220[.]101[.]8, 10.0.0.1, 45(.)33(.)32(.)159\n185.220.101.8")
    page.btn_copy_ips.click()
    wait_analysis(page, qtbot)
    qtbot.waitUntil(lambda: QApplication.clipboard().text() == "185.220.101.8\n45.33.32.159", timeout=5000)


@pytest.mark.ui
def test_empty_and_fully_excluded_input(window, qtbot, monkeypatch):
    page = window.check_page
    page.input.setPlainText("   ")
    wait_analysis(page, qtbot)
    assert "Поле ввода пустое" in page.summary_label.text() and page.preview_model.rowCount() == 0
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    page.input.setPlainText("8.8.8.8")
    wait_analysis(page, qtbot)
    page.preview_model.setData(page.preview_model.index(0), 0, 10)
    page.btn_start.click()
    assert shown and "исключены" in shown[0] and not window.state.is_running
    page.btn_only_ips.click()
    assert page.input.toPlainText() == "8.8.8.8"


@pytest.mark.ui
def test_large_paste_keeps_ui_responsive(window, qtbot):
    page = window.check_page
    lines = [line for line in SOC_LOGS.splitlines() if not line.startswith("#")]
    big = "\n".join(lines[i % len(lines)].replace("185.220.101.", f"185.{i % 200}.{(i // 200) % 250}.")
                    for i in range(20000))
    page.input.setPlainText(big)
    gaps, last = [], [time.perf_counter()]

    def tick():
        now = time.perf_counter()
        gaps.append(now - last[0])
        last[0] = now

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(10)
    wait_analysis(page, qtbot, timeout=60000)
    timer.stop()
    assert page.preview_model.rowCount() > 10000
    assert max(gaps) < 0.5, max(gaps)  # интерфейс не «зависает» во время анализа
    page.input.verticalScrollBar().setValue(page.input.verticalScrollBar().maximum() // 2)
    started = time.perf_counter()
    page.highlighter.refresh()
    assert time.perf_counter() - started < 0.2  # подсвечивается только видимая часть
    assert 0 < len(page.input.extraSelections()) < 500


@pytest.mark.ui
def test_source_logs_are_not_written_to_disk(window, qtbot):
    marker = "CONFIDENTIAL-user0042-incident-4711"
    page = window.check_page
    page.input.setPlainText(f"{marker} src=185.220.101.2 dst=10.0.0.5\n{SOC_LOGS}")
    wait_analysis(page, qtbot)
    page.btn_start.click()
    qtbot.waitUntil(lambda: window.state.current_session_id is not None, timeout=10000)
    qtbot.waitUntil(lambda: not window.state.is_running, timeout=60000)
    close_window(window)
    for path in data_dir().rglob("*"):
        if path.is_file():
            assert marker.encode() not in path.read_bytes(), path
            assert b"sshd[811]" not in path.read_bytes(), path


@pytest.mark.ui
@pytest.mark.parametrize("size", [(1366, 768), (1024, 768), (640, 480)], ids=str)
def test_check_page_layout_with_logs(qtbot, size):
    win = make_window(qtbot, Settings(demo_mode=True), size=size)
    win.navigate(0)
    page = win.check_page
    page.input.setPlainText(SOC_LOGS)
    wait_analysis(page, qtbot)
    assert page.split.side_by_side == (page.split.width() >= cp.SPLIT_BREAKPOINT)
    assert audit(win) == []
    for theme in ("light", "dracula"):
        win.apply_theme(theme)
        QApplication.processEvents()
        assert audit(win) == []
        assert page.preview_model.rowCount() and page.input.toPlainText() == SOC_LOGS
    close_window(win)


@pytest.mark.ui
def test_analysis_finishing_after_shutdown_is_ignored(qtbot):
    """Анализ, завершившийся после закрытия приложения (БД закрыта), не вызывает ошибок."""
    win = make_window(qtbot, Settings(demo_mode=True))
    page = win.check_page
    page.input.setPlainText(SOC_LOGS)
    page._run_analysis()
    win.state.shutdown()
    qtbot.wait(cp.ANALYSIS_DELAY_MS + 500)  # pytest-qt провалит тест при исключении в обработчике
    page.input.setPlainText("8.8.8.8")
    qtbot.wait(cp.ANALYSIS_DELAY_MS + 200)
    assert not page.analysis_ready
