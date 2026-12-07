"""Темы оформления 1.3: схема и проверка файлов, хранилище, совместимость настроек, редактор «Оформление»,
все встроенные темы во всех разделах, смена темы во время проверки, шрифты/плотность при 640×480."""

import json
import re
from pathlib import Path

from tests.ui_helpers import DialogRecorder, close_window, make_window, synthetic_results  # noqa: I001  (offscreen)

import pytest
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from app.core import themes as T
from app.core.paths import settings_path
from app.core.risk import RISK_LEVELS, UNKNOWN_LEVEL
from app.core.settings import Settings
from app.ui import main_window as mw
from app.ui import theme as th
from app.ui.scrollbar import H_HITBOX, V_HITBOX
from app.ui.state import AppState
from tests.layout_audit import audit, sections

BUILTIN_IDS = [tid for tid in T.BUILTIN_ORDER if tid != T.SYSTEM_ID]
SETTINGS_PAGE = 4


def theme_json(**fields) -> dict:
    return {"format": T.FORMAT, "version": T.SCHEMA_VERSION, "name": "Тест", **fields}


# ====================================================================== ядро (без окон)
def test_builtin_themes_complete_and_readable():
    assert T.BUILTIN_ORDER[0] == T.DEFAULT_ID and T.SYSTEM_ID in T.BUILTIN_ORDER
    assert set(BUILTIN_IDS) == set(T.BUILTIN_THEMES)
    names = {T.builtin(tid).name for tid in BUILTIN_IDS}
    assert {"Original Dark", "AMOLED", "Midnight Blue", "Graphite", "Nord", "Dracula", "Light", "Rosé Pine"} <= names
    for tid in BUILTIN_IDS:
        theme = T.builtin(tid)
        assert set(theme.colors) == set(T.COLOR_TOKENS), tid
        assert all(T.parse_color(v) == v for v in theme.colors.values()), tid
        assert T.contrast_issues(theme) == [], (tid, [str(i) for i in T.contrast_issues(theme)])


def test_builtin_is_a_copy():
    theme = T.builtin("nord")
    theme.colors["bg"] = "#000000"
    assert T.builtin("nord").colors["bg"] != "#000000"


@pytest.mark.parametrize("value, expected", [
    ("#abc", "#aabbcc"), ("#A1B2C3", "#a1b2c3"), ("a1b2c3", "#a1b2c3"), ("rgb(255, 0, 16)", "#ff0010"),
    ("10,20,30", "#0a141e"), (" #ffffff ", "#ffffff"),
    ("#12345", None), ("rgb(256,0,0)", None), ("red", None), ("", None), (None, None), (123, None),
    ("url(http://x/y.png)", None), ("#fff; background: red", None),
])
def test_parse_color(value, expected):
    assert T.parse_color(value) == expected


def test_contrast_math_and_warnings():
    assert T.contrast("#000000", "#ffffff") == pytest.approx(21.0, abs=0.01)
    assert T.contrast("#777777", "#777777") == pytest.approx(1.0)
    assert T.readable_on("#000000") != T.readable_on("#ffffff")
    bad = T.builtin("dark").copy()
    bad.colors["text"] = bad.colors["bg"]
    issues = T.contrast_issues(bad)
    assert issues and all(i.ratio < i.required for i in issues)


def test_schema_roundtrip_and_same_look():
    theme = T.builtin("dracula").copy(id="user-x-1", name="Копия", builtin=False, base="dracula",
                                      font_size=12, density="compact", radius=3, scrollbar_width=11,
                                      animations=False)
    data = json.loads(json.dumps(theme.to_dict()))
    assert data["format"] == T.FORMAT and data["version"] == T.SCHEMA_VERSION
    restored, warnings = T.theme_from_dict(data, theme_id="user-x-1")
    assert warnings == []
    assert restored.same_look(theme) and restored.name == "Копия" and not restored.builtin


@pytest.mark.parametrize("data, message", [
    ([], "JSON-объект"), ("text", "JSON-объект"), ({"version": 1}, "не файл темы"),
    (theme_json(version=99), "более новой"), (theme_json(version=0), "версия"), (theme_json(version=True), "версия"),
    (theme_json(version="1"), "версия"),
])
def test_structural_errors_rejected(data, message):
    with pytest.raises(T.ThemeError, match=message):
        T.theme_from_dict(data, theme_id="user-t-1")


def test_invalid_values_fall_back_with_warnings():
    data = theme_json(base="nord", colors={"bg": "zzz", "accent": "#ff0000", "evil": "#000000"},
                      font={"family": 'Arial"; } * { background: url(http://evil/)', "size": 99},
                      density="huge", radius=-5, scrollbar_width="7", animations="yes")
    theme, warnings = T.theme_from_dict(data, theme_id="user-t-1")
    nord = T.builtin("nord")
    assert theme.colors["bg"] == nord.colors["bg"]  # ошибочный цвет → значение базовой темы
    assert theme.colors["accent"] == "#ff0000"
    assert "evil" not in theme.colors
    assert theme.font_family == nord.font_family and theme.font_size == nord.font_size
    assert (theme.density, theme.radius, theme.scrollbar_width, theme.animations) == (
        nord.density, nord.radius, nord.scrollbar_width, nord.animations)
    assert len(warnings) >= 7


def test_qss_code_and_external_resources_ignored():
    data = theme_json(qss="QWidget { background: url(C:/x.png) }", stylesheet="*{}", script="import os",
                      image="http://example.com/a.png", colors={"bg": "#101010"})
    theme, warnings = T.theme_from_dict(data, theme_id="user-t-1")
    assert any("неподдерживаемые поля" in w for w in warnings)
    dumped = json.dumps(theme.to_dict())
    assert "url(" not in dumped and "import" not in dumped and "http" not in dumped
    qss = th.build_stylesheet(theme)
    assert "url(" not in qss and "http" not in qss


@pytest.mark.parametrize("name", ["Segoe UI", "Cascadia Mono", "Times New Roman", "PT Sans-Caption", "Шрифт 1"])
def test_valid_font_names(name):
    assert T.valid_font_family(name)


@pytest.mark.parametrize("name", ['A"; } *{', "a{b}", "x" * 65, "", "url(x)", 12, None, "a;b", "a/b"])
def test_invalid_font_names(name):
    assert not T.valid_font_family(name)


@pytest.mark.parametrize("theme_id", BUILTIN_IDS)
@pytest.mark.parametrize("density", T.DENSITIES)
def test_stylesheet_has_no_unresolved_tokens(theme_id, density):
    qss = th.build_stylesheet(T.builtin(theme_id).copy(density=density, font_size=14, radius=0))
    assert re.findall(r"@\w+", re.sub(r"/\*.*?\*/", "", qss, flags=re.S)) == []
    assert T.builtin(theme_id).colors["bg"] in qss


def test_overrides_roundtrip():
    base = T.builtin("graphite")
    edited = base.copy(font_size=13, radius=2)
    edited.colors["accent"] = "#123456"
    diff = T.overrides_of(edited, base)
    assert diff == {"font": {"family": base.font_family, "size": 13}, "radius": 2, "colors": {"accent": "#123456"}}
    restored = T.apply_overrides(base, json.loads(json.dumps(diff)))
    assert restored.same_look(edited) and restored.builtin and restored.name == base.name
    assert T.overrides_of(base, base) == {}
    # повреждённые изменения встроенной темы не ломают тему
    assert T.apply_overrides(base, {"colors": {"bg": "zzz"}, "radius": 1000}).same_look(base)


def test_store_create_rename_duplicate_delete(tmp_path):
    store = T.ThemeStore(tmp_path / "themes")
    a = store.create(T.builtin("nord"), "Моя")
    b = store.create(T.builtin("nord"), "Моя")
    assert T.USER_ID.match(a.id) and a.id != b.id
    assert (a.name, b.name) == ("Моя", "Моя (2)")
    assert store.create(T.builtin("light"), "Nord").name == "Nord (2)"  # имя встроенной темы занято
    assert store.rename(a.id, "  Рабочая   тема ").name == "Рабочая тема"
    assert store.get(a.id).name == "Рабочая тема"
    assert [t.name for t in store.list()] == ["Nord (2)", "Моя (2)", "Рабочая тема"]
    store.delete(a.id)
    assert store.get(a.id) is None and len(store.list()) == 2
    for bad in ("../settings", "user-../../x", "dark", "user-A"):
        with pytest.raises(T.ThemeError):
            store._path(bad)


def test_store_skips_corrupted_and_oversized_files(tmp_path):
    store = T.ThemeStore(tmp_path / "themes")
    good = store.create(T.builtin("dark"), "Хорошая")
    (store.dir / "user-broken-1.json").write_text("{not json", encoding="utf-8")
    (store.dir / "user-cp1251-1.json").write_bytes('{"name": "Тема"}'.encode("cp1251"))
    (store.dir / "user-other-1.json").write_text(json.dumps({"format": "x"}), encoding="utf-8")
    (store.dir / "user-huge-1.json").write_text(" " * (T.MAX_FILE_BYTES + 1), encoding="utf-8")
    (store.dir / "user-list-1.json").write_text("[1, 2]", encoding="utf-8")
    assert [t.id for t in store.list()] == [good.id]
    assert store.get("user-broken-1") is None
    for name, message in (("user-broken-1", "повреждён"), ("user-cp1251-1", "UTF-8"),
                          ("user-huge-1", "большой"), ("user-other-1", "не файл темы")):
        with pytest.raises(T.ThemeError, match=message):
            T.ThemeStore.read_file(store.dir / f"{name}.json", name)


def test_import_export(tmp_path):
    store = T.ThemeStore(tmp_path / "themes")
    source = T.builtin("rose-pine").copy(font_size=11)
    out = tmp_path / "export" / "theme.json"
    out.parent.mkdir()
    T.ThemeStore.export_file(source, out)
    assert json.loads(out.read_text(encoding="utf-8"))["format"] == T.FORMAT
    imported, warnings = store.import_file(out)
    assert warnings == [] and imported.same_look(source) and not imported.builtin
    assert imported.name == "Rosé Pine (2)"
    assert (store.dir / f"{imported.id}.json").is_file()
    with pytest.raises(T.ThemeError):
        store.import_file(tmp_path / "missing.json")


def test_settings_compatibility(isolated_home):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"theme": "light", "concurrency": 3}), encoding="utf-8")  # настройки 1.2
    assert Settings.load(path).theme == "light" and Settings.load(path).theme_overrides == {}
    for bad in ("../../evil", "user-", 5, None):
        path.write_text(json.dumps({"theme": bad, "theme_overrides": "x"}), encoding="utf-8")
        loaded = Settings.load(path)
        assert loaded.theme == "dark" and loaded.theme_overrides == {}
    path.write_text(json.dumps({"theme": "nord", "theme_overrides": {"colors": {"x": "y" * 20000}}}), encoding="utf-8")
    assert Settings.load(path).theme_overrides == {}


def test_risk_levels_have_text_labels():
    """Цвет — не единственный признак уровня риска."""
    assert all(level.short for level in RISK_LEVELS)
    assert len({level.short for level in RISK_LEVELS}) == len(RISK_LEVELS)
    assert UNKNOWN_LEVEL.short == ""
    assert set(T.RISK_TOKENS) == {level.key for level in (*RISK_LEVELS, UNKNOWN_LEVEL)}


# ====================================================================== интерфейс
pytestmark_ui = pytest.mark.ui  # только для оконных тестов (ядро — быстрые тесты)


def open_appearance(win):
    win.navigate(SETTINGS_PAGE)
    win.settings_page.tabs.setCurrentIndex(1)
    QApplication.processEvents()
    return win.settings_page.appearance


def flush_live(editor):
    """Дожидаться таймера живого применения не нужно — вызываем его сразу."""
    if editor._live.isActive():
        editor._live.stop()
        editor._apply_live()
    QApplication.processEvents()


def applied_bg() -> str:
    return th.token("bg")


@pytestmark_ui
def test_every_builtin_theme_in_every_section(qtbot):
    win = make_window(qtbot, size=(1366, 768))
    win.results_page.model.set_results(synthetic_results(60))
    win.results_page.refresh_now()
    for tid in [*BUILTIN_IDS, T.SYSTEM_ID]:
        win.apply_theme(tid)
        theme = th.current_theme()
        assert win.state.settings.theme == tid
        assert QApplication.instance().styleSheet() == th.build_stylesheet(theme)
        assert QApplication.palette().window().color().name() == theme.colors["bg"]
        for name in sections(win):
            assert audit(win) == [], f"{tid} {name}"
            assert not win.grab().isNull()
        bar = win.results_page.table.verticalScrollBar()
        assert bar.width() == V_HITBOX
    close_window(win)


@pytestmark_ui
def test_active_theme_persists_across_restart(qtbot):
    win = make_window(qtbot)
    win.apply_theme("midnight-blue")
    close_window(win)
    assert Settings.load(settings_path()).theme == "midnight-blue"
    th.apply_theme(QApplication.instance(), "dark")
    win2 = make_window(qtbot, Settings.load(settings_path()))
    assert th.current_theme().id == "midnight-blue"
    assert applied_bg() == T.builtin("midnight-blue").colors["bg"]
    assert win2.settings_page.theme.currentData() == "midnight-blue"
    editor = open_appearance(win2)
    assert editor.selected_id() == "midnight-blue"
    win2.apply_theme("rose-pine")  # смена темы в другом месте: список и образец редактора следуют за ней
    assert editor.selected_id() == "rose-pine" and editor.preview.theme.id == "rose-pine"
    assert editor.draft.id == "rose-pine" and not editor.dirty
    close_window(win2)


@pytestmark_ui
def test_editor_live_preview_cancel_apply_and_restore(qtbot, monkeypatch):
    win = make_window(qtbot, size=(1280, 720))
    win.apply_theme("nord")
    editor = open_appearance(win)
    field = editor.fields["bg"]
    original = T.builtin("nord").colors["bg"]

    # некорректный ввод не меняет тему и подсвечивается
    assert not field.apply_text("#12")
    assert field.edit.property("invalid") is True
    assert editor.draft.colors["bg"] == original and not editor.dirty

    # живой предпросмотр без сохранения
    assert field.apply_text("rgb(1, 2, 3)")
    assert field.edit.property("invalid") is False
    flush_live(editor)
    assert applied_bg() == "#010203" and editor.dirty
    assert Settings.load(settings_path()).theme_overrides == {}

    # «Отменить» возвращает прежнее оформление
    editor.cancel_changes()
    assert applied_bg() == original and not editor.dirty and editor.fields["bg"].color() == original

    # «Применить» сохраняет изменения встроенной темы и переживает перезапуск
    editor.font_size.setValue(12)
    editor.density.setCurrentIndex(editor.density.findData("compact"))
    field.apply_text("#0b0c0d")
    editor.apply_changes()
    saved = Settings.load(settings_path())
    assert saved.theme == "nord" and saved.theme_overrides["colors"] == {"bg": "#0b0c0d"}
    assert saved.theme_overrides["density"] == "compact" and saved.theme_overrides["font"]["size"] == 12
    assert th.table_row_height() == th.DENSITY["compact"]["row"]
    assert win.results_page.table.verticalHeader().defaultSectionSize() == th.DENSITY["compact"]["row"]
    close_window(win)

    win2 = make_window(qtbot, Settings.load(settings_path()))
    assert applied_bg() == "#0b0c0d" and th.current_theme().font_size == 12
    editor2 = open_appearance(win2)
    assert editor2.fields["bg"].color() == "#0b0c0d"

    # «Восстановить стандартные настройки» — с подтверждением, отказ ничего не меняет
    DialogRecorder(monkeypatch, answer=QMessageBox.StandardButton.No)
    editor2.restore_defaults()
    assert th.current_theme().id == "nord"
    recorder = DialogRecorder(monkeypatch)
    editor2.restore_defaults()
    assert recorder.calls and th.current_theme().same_look(T.builtin("dark"))
    saved = Settings.load(settings_path())
    assert saved.theme == "dark" and saved.theme_overrides == {}
    close_window(win2)


@pytestmark_ui
def test_user_theme_management(qtbot, monkeypatch, tmp_path):
    win = make_window(qtbot, size=(1280, 720))
    editor = open_appearance(win)
    themes = win.state.themes
    names = iter(["Ночная смена", "Дневная"])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (next(names), True))

    editor.fields["accent"].apply_text("#ff00aa")
    editor.save_as_new()
    active = win.state.settings.theme
    assert T.USER_ID.match(active) and th.current_theme().colors["accent"] == "#ff00aa"
    assert (themes.store.dir / f"{active}.json").is_file()
    assert win.settings_page.theme.findData(active) >= 0  # список тем в «Основных» обновлён
    assert editor.selected_id() == active

    editor.rename_selected()
    assert themes.store.get(active).name == "Дневная" and editor.draft.name == "Дневная"

    editor.duplicate_selected()
    copy_id = editor.selected_id()
    assert copy_id != active and themes.store.get(copy_id).name == "Дневная (копия)"
    assert themes.store.get(copy_id).colors["accent"] == "#ff00aa"

    # предпросмотр выбранной темы не меняет активную
    editor.select("dracula")
    assert win.state.settings.theme == active and editor.preview.theme.id == "dracula"
    editor.apply_selected()
    assert win.state.settings.theme == "dracula" and th.current_theme().id == "dracula"

    # экспорт и импорт
    out = tmp_path / "out.json"
    editor.select(copy_id)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    editor.export_theme()
    assert json.loads(out.read_text(encoding="utf-8"))["colors"]["accent"] == "#ff00aa"
    data = json.loads(out.read_text(encoding="utf-8"))
    data["colors"]["bg"] = "not-a-color"
    data["qss"] = "* { background: url(http://evil) }"
    out.write_text(json.dumps(data), encoding="utf-8")
    recorder = DialogRecorder(monkeypatch)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(out), ""))
    before = len(themes.store.list())
    editor.import_theme()
    assert len(themes.store.list()) == before + 1
    assert recorder.calls and recorder.calls[-1][0] == "information"  # показаны исправления
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(broken), ""))
    editor.import_theme()
    assert recorder.calls[-1][0] == "warning" and len(themes.store.list()) == before + 1

    # удаление активной пользовательской темы → Original Dark
    editor.select(active)
    editor.apply_selected()
    editor.select(active)
    editor.delete_selected()
    assert themes.store.get(active) is None
    assert win.state.settings.theme == "dark" and th.current_theme().id == "dark"
    assert win.settings_page.theme.findData(active) == -1
    # встроенные темы удалить и переименовать нельзя
    editor.select("nord")
    assert not editor.btn_delete.isEnabled() and not editor.btn_rename.isEnabled()
    close_window(win)



@pytestmark_ui
def test_corrupted_active_user_theme_falls_back(qtbot):
    win = make_window(qtbot)
    created = win.state.themes.create(T.builtin("nord"), "Сломается")
    win.apply_theme(created.id)
    close_window(win)
    path = win.state.themes.store.dir / f"{created.id}.json"
    path.write_text("{oops", encoding="utf-8")
    win2 = make_window(qtbot, Settings.load(settings_path()))
    assert th.current_theme().id == "dark" and win2.state.settings.theme == "dark"
    close_window(win2)


@pytestmark_ui
def test_theme_change_keeps_results_filters_selection_scroll(qtbot):
    win = make_window(qtbot, size=(1366, 768))
    page = win.results_page
    page.model.set_results(synthetic_results(400))
    page.refresh_now()
    win.navigate(1)
    page.search.setText("ISP 3")
    page.refresh_now()
    QApplication.processEvents()
    rows = page.proxy.rowCount()
    assert 0 < rows < 400
    page.table.selectionModel().select(page.proxy.index(5, 0), QItemSelectionModel.SelectionFlag.ClearAndSelect
                                       | QItemSelectionModel.SelectionFlag.Rows)
    bar = page.table.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    QApplication.processEvents()
    selected = [i.row() for i in page.table.selectionModel().selectedRows()]
    scroll = bar.value()
    sort = (page.table.horizontalHeader().sortIndicatorSection(), page.table.horizontalHeader().sortIndicatorOrder())
    for tid in ("light", "dracula", "amoled"):
        win.apply_theme(tid)
        QApplication.processEvents()
        assert page.search.text() == "ISP 3" and page.proxy.rowCount() == rows
        assert [i.row() for i in page.table.selectionModel().selectedRows()] == selected
        assert sort == (page.table.horizontalHeader().sortIndicatorSection(),
                        page.table.horizontalHeader().sortIndicatorOrder())
        assert page.model.rowCount() == 400
        assert win.stack.currentIndex() == 1
    assert abs(bar.value() - scroll) <= 1
    close_window(win)


@pytestmark_ui
def test_theme_change_during_running_check(qtbot):
    win = make_window(qtbot, Settings(demo_mode=True, concurrency=5))
    ips = "\n".join(f"45.33.{i // 200}.{i % 200 + 1}" for i in range(60))
    win.check_page.input.setPlainText(ips)
    win.check_page.btn_start.click()
    qtbot.waitUntil(lambda: win.state.is_running, timeout=10000)
    editor = open_appearance(win)
    for tid in ("light", "nord", "graphite"):
        win.apply_theme(tid)
        editor.fields["accent"].apply_text("#3366ff")
        flush_live(editor)
        assert win.state.is_running or win.results_page.model.rowCount() > 0
    qtbot.waitUntil(lambda: not win.state.is_running, timeout=60000)
    assert win.results_page.model.rowCount() == 60
    assert all(r.is_checked for r in win.results_page.model.results())
    close_window(win)


@pytestmark_ui
@pytest.mark.parametrize("family, size, density", [
    ("Segoe UI", 14, "comfortable"), ("Arial", 8, "compact"), ("Times New Roman", 12, "normal"),
])
def test_fonts_and_densities_at_minimum_window(qtbot, family, size, density):
    win = make_window(qtbot, size=mw.MIN_WINDOW)
    win.results_page.model.set_results(synthetic_results(50))
    win.results_page.refresh_now()
    theme = T.builtin("graphite").copy(font_family=family, font_size=size, density=density)
    win.state.themes.preview(theme)
    QApplication.processEvents()
    assert QApplication.font().pointSize() == size
    for name in sections(win):
        assert audit(win) == [], f"{family} {size} {density} {name}"
    assert win.results_page.table.verticalHeader().defaultSectionSize() == th.DENSITY[density]["row"]
    close_window(win)


@pytestmark_ui
def test_editor_fits_minimum_window(qtbot):
    win = make_window(qtbot, size=mw.MIN_WINDOW)
    editor = open_appearance(win)
    assert (win.width(), win.height()) == mw.MIN_WINDOW
    assert audit(win) == []
    for button in (editor.btn_apply, editor.btn_cancel, editor.btn_save_as, editor.btn_restore, editor.btn_use):
        assert button.width() >= button.minimumSizeHint().width()
    close_window(win)


@pytestmark_ui
@pytest.mark.parametrize("thickness", [T.SCROLLBAR[0], T.SCROLLBAR[1]])
def test_scrollbar_visual_thickness_keeps_hitbox(qtbot, thickness):
    win = make_window(qtbot, size=(1280, 720))
    win.results_page.model.set_results(synthetic_results(300))
    win.results_page.refresh_now()
    win.navigate(1)
    editor = open_appearance(win)
    editor.scrollbar.setValue(thickness)
    editor.animations.setChecked(False)
    editor.apply_changes()
    win.navigate(1)
    QApplication.processEvents()
    v = win.results_page.table.verticalScrollBar()
    h = win.results_page.table.horizontalScrollBar()
    assert (v.width(), h.height()) == (V_HITBOX, H_HITBOX)
    assert v.visual_thickness == pytest.approx(thickness)
    v._hovered = True
    v._update_expanded()
    assert v.visual_thickness == pytest.approx(thickness + 4)  # без анимации — сразу
    assert v.hit_rect().width() >= V_HITBOX - 1
    close_window(win)


@pytestmark_ui
def test_system_theme_follows_windows(qtbot, monkeypatch):
    monkeypatch.setattr(th, "system_kind", lambda: "light")
    win = make_window(qtbot)
    win.apply_theme(T.SYSTEM_ID)
    assert applied_bg() == T.builtin("light").colors["bg"]
    monkeypatch.setattr(th, "system_kind", lambda: "dark")
    win.state.themes._on_system_scheme()
    assert applied_bg() == T.builtin("dark").colors["bg"]
    assert win.state.settings.theme == T.SYSTEM_ID
    close_window(win)


@pytestmark_ui
def test_hardcoded_colors_removed_from_ui_sources():
    """Цвета интерфейса — только из design tokens (исключение: экспорт отчётов, вне UI)."""
    root = Path(__file__).resolve().parents[1] / "app" / "ui"
    pattern = re.compile(r"#[0-9a-fA-F]{6}\b|QColor\(\s*\d")
    offenders = {p.name: pattern.findall(p.read_text(encoding="utf-8")) for p in root.glob("*.py")}
    assert {k: v for k, v in offenders.items() if v} == {}
    assert re.findall(r"#[0-9a-fA-F]{3,6}\b", (root.parents[1] / "assets" / "themes" / "style.qss")
                      .read_text(encoding="utf-8")) == []


def test_app_state_uses_themes_directory(isolated_home):
    QApplication.instance() or QApplication([])
    state = AppState(Settings(demo_mode=True), isolated_home / "db.sqlite3")
    try:
        assert state.themes.store.dir.name == "themes"
        assert state.themes.store.dir.parent == settings_path().parent
    finally:
        state.shutdown()
