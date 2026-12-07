"""Темы оформления: design tokens, встроенные темы, JSON-схема, валидация, контрастность (WCAG), хранилище.

Модуль не зависит от Qt. Тема — только данные: цвета (#rrggbb), шрифт, плотность, радиус, толщина
скроллбаров, анимации. Произвольный QSS, код, пути и внешние ресурсы в теме не поддерживаются: неизвестные
поля игнорируются, значения проверяются и при ошибке заменяются безопасными значениями базовой темы.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path

log = logging.getLogger(__name__)

FORMAT = "ip-intelligence-theme"
SCHEMA_VERSION = 1
MAX_FILE_BYTES = 64 * 1024
MAX_NAME = 60

DEFAULT_ID = "dark"
SYSTEM_ID = "system"
DENSITIES = ("compact", "normal", "comfortable")
DENSITY_LABELS = {"compact": "Компактная", "normal": "Обычная", "comfortable": "Свободная"}
FONT_SIZE = (8, 14)
RADIUS = (0, 16)
SCROLLBAR = (4, 12)
DEFAULT_FONT = "Segoe UI Variable Text"

# ---------- design tokens ----------
# ключ → (группа, подпись в редакторе)
COLOR_TOKENS: dict[str, tuple[str, str]] = {
    "bg": ("Фон", "Основной фон"),
    "sidebar": ("Фон", "Фон бокового меню"),
    "surface": ("Фон", "Фон панелей и карточек"),
    "surface2": ("Фон", "Фон полей и заголовков"),
    "hover": ("Фон", "Наведение"),
    "border": ("Фон", "Границы"),
    "grid": ("Фон", "Линии сетки и разделители"),
    "text": ("Текст", "Основной текст"),
    "muted": ("Текст", "Вторичный текст"),
    "accent": ("Акцент", "Акцентный цвет"),
    "accent_hover": ("Акцент", "Акцент при наведении"),
    "accent_text": ("Акцент", "Текст на акцентном фоне"),
    "button_bg": ("Кнопки", "Фон кнопки"),
    "button_hover": ("Кнопки", "Кнопка при наведении"),
    "button_pressed": ("Кнопки", "Нажатая кнопка"),
    "button_text": ("Кнопки", "Текст кнопки"),
    "table_bg": ("Таблица", "Фон таблицы"),
    "table_alt": ("Таблица", "Чередующиеся строки"),
    "selection": ("Таблица", "Выделение строк"),
    "selection_text": ("Таблица", "Текст выделенных строк"),
    "scrollbar": ("Скроллбары", "Бегунок"),
    "scrollbar_hover": ("Скроллбары", "Бегунок при наведении"),
    "scrollbar_active": ("Скроллбары", "Бегунок при перетаскивании"),
    "danger": ("Состояния", "Ошибка / удаление"),
    "warning": ("Состояния", "Предупреждение (демо-режим)"),
    "warning_text": ("Состояния", "Текст на предупреждении"),
    "info": ("Состояния", "Дополнительный (Tor)"),
    "risk_clean": ("Уровни риска", "0% — нет оценки риска"),
    "risk_low": ("Уровни риска", "1–24% — низкий"),
    "risk_medium": ("Уровни риска", "25–49% — средний"),
    "risk_high": ("Уровни риска", "50–79% — высокий"),
    "risk_critical": ("Уровни риска", "80–100% — критический"),
    "risk_unknown": ("Уровни риска", "Не проверено / ошибка"),
}
RISK_TOKENS = {"clean": "risk_clean", "low": "risk_low", "medium": "risk_medium", "high": "risk_high",
               "critical": "risk_critical", "unknown": "risk_unknown"}
DEFAULT_RISK = {"risk_clean": "#16a34a", "risk_low": "#86efac", "risk_medium": "#facc15", "risk_high": "#fb923c",
                "risk_critical": "#ef4444", "risk_unknown": "#6b7280"}


class ThemeError(ValueError):
    """Файл темы не может быть загружен (повреждён, не тот формат, неподдерживаемая версия)."""


@dataclass
class Theme:
    id: str
    name: str
    kind: str = "dark"  # dark | light — для системной темы и базовых значений
    colors: dict[str, str] = field(default_factory=dict)
    font_family: str = DEFAULT_FONT
    font_size: int = 10
    density: str = "normal"
    radius: int = 8
    scrollbar_width: int = 7
    animations: bool = True
    builtin: bool = False
    base: str = DEFAULT_ID  # встроенная тема, от которой создана пользовательская

    def copy(self, **changes) -> "Theme":
        return replace(self, colors=dict(self.colors), **changes)

    def to_dict(self) -> dict:
        """Версионируемая JSON-схема темы (без служебных полей id/builtin)."""
        return {
            "format": FORMAT,
            "version": SCHEMA_VERSION,
            "name": self.name,
            "kind": self.kind,
            "base": self.base,
            "colors": {k: self.colors[k] for k in COLOR_TOKENS},
            "font": {"family": self.font_family, "size": self.font_size},
            "density": self.density,
            "radius": self.radius,
            "scrollbar_width": self.scrollbar_width,
            "animations": self.animations,
        }

    def same_look(self, other: "Theme") -> bool:
        a, b = self.to_dict(), other.to_dict()
        a.pop("name"), b.pop("name")
        return a == b


# ---------- цвета ----------
_HEX = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_RGB = re.compile(r"^(?:rgb\s*\()?\s*(\d{1,3})\s*[, ]\s*(\d{1,3})\s*[, ]\s*(\d{1,3})\s*\)?$", re.IGNORECASE)


def parse_color(value) -> str | None:
    """'#RRGGBB', '#RGB', 'RRGGBB', 'rgb(r, g, b)' или 'r, g, b' → '#rrggbb'; иначе None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    m = _HEX.match(text)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return "#" + h.lower()
    m = _RGB.match(text)
    if m:
        parts = [int(p) for p in m.groups()]
        if all(0 <= p <= 255 for p in parts):
            return "#" + "".join(f"{p:02x}" for p in parts)
    return None


def _rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def mix(a: str, b: str, t: float) -> str:
    """Линейное смешение цветов: t=0 → a, t=1 → b."""
    ra, rb = _rgb(a), _rgb(b)
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ra, rb))


def luminance(color: str) -> float:
    def channel(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in _rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """Коэффициент контрастности WCAG 2.x (1…21)."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def readable_on(background: str) -> str:
    """Чёрный или белый текст — что контрастнее на данном фоне."""
    return "#000000" if contrast(background, "#000000") >= contrast(background, "#ffffff") else "#ffffff"


# пары «текст / фон», проверяемые по WCAG: (текст, фон, описание, минимум)
CONTRAST_PAIRS: tuple[tuple[str, str, str, float], ...] = (
    ("text", "bg", "Основной текст на основном фоне", 4.5),
    ("text", "surface", "Основной текст на панелях", 4.5),
    ("text", "sidebar", "Текст бокового меню", 4.5),
    ("text", "table_bg", "Текст таблицы", 4.5),
    ("text", "table_alt", "Текст в чередующихся строках", 4.5),
    ("selection_text", "selection", "Текст выделенных строк", 4.5),
    ("muted", "bg", "Вторичный текст на основном фоне", 4.5),
    ("muted", "surface", "Вторичный текст на панелях", 4.5),
    ("muted", "surface2", "Заголовки колонок таблицы", 4.5),
    ("button_text", "button_bg", "Текст кнопок", 4.5),
    ("button_text", "button_hover", "Текст кнопки при наведении", 4.5),
    ("accent_text", "accent", "Текст на акцентных кнопках", 4.5),
    ("danger", "button_bg", "Красный текст кнопок удаления", 4.5),
    ("warning_text", "warning", "Значок демо-режима", 4.5),
    ("accent", "sidebar", "Активный пункт меню", 3.0),
    ("scrollbar_hover", "table_bg", "Скроллбар при наведении", 3.0),
)


@dataclass(frozen=True)
class ContrastIssue:
    label: str
    ratio: float
    required: float

    def __str__(self) -> str:
        return f"{self.label}: {self.ratio:.1f}:1 (нужно не менее {self.required:g}:1)"


def contrast_issues(theme: Theme) -> list[ContrastIssue]:
    c = theme.colors
    issues = [ContrastIssue(label, contrast(c[fg], c[bg]), need)
              for fg, bg, label, need in CONTRAST_PAIRS if contrast(c[fg], c[bg]) < need]
    # текст значка Score выбирается автоматически (чёрный/белый); предупреждаем, если и он нечитаем
    for token in RISK_TOKENS.values():
        ratio = contrast(c[token], readable_on(c[token]))
        if ratio < 4.5:
            issues.append(ContrastIssue(f"Значок уровня риска «{COLOR_TOKENS[token][1]}»", ratio, 4.5))
    return issues


# ---------- встроенные темы ----------
def _complete(core: dict[str, str]) -> dict[str, str]:
    """Достраивает производные токены из базового набора (явно заданные значения имеют приоритет)."""
    c = dict(DEFAULT_RISK)
    c.update(core)
    c.setdefault("sidebar", c["surface"])
    c.setdefault("table_bg", c["surface"])
    c.setdefault("table_alt", c["surface2"])
    c.setdefault("button_bg", c["surface2"])
    c.setdefault("button_hover", c["hover"])
    c.setdefault("button_pressed", c["border"])
    c.setdefault("button_text", c["text"])
    c.setdefault("selection_text", c["text"])
    c.setdefault("scrollbar", mix(c["muted"], c["table_bg"], 0.45))
    c.setdefault("scrollbar_hover", c["muted"])
    c.setdefault("scrollbar_active", c["accent"])
    missing = set(COLOR_TOKENS) - set(c)
    assert not missing, missing
    return {k: c[k] for k in COLOR_TOKENS}


_BUILTIN_SPECS: list[tuple[str, str, str, dict[str, str]]] = [
    ("dark", "Original Dark", "dark", {
        "bg": "#0d1117", "surface": "#151b23", "surface2": "#1c2430", "hover": "#232d3b", "border": "#2a3441",
        "grid": "#222b37", "text": "#e6edf3", "muted": "#8b98a8", "accent": "#2dd4bf", "accent_hover": "#5eead4",
        "accent_text": "#04201c", "selection": "#134e4a", "danger": "#f85149", "warning": "#e3b341",
        "warning_text": "#1b1300", "info": "#a78bfa"}),
    ("amoled", "AMOLED", "dark", {
        "bg": "#000000", "sidebar": "#000000", "surface": "#0a0a0a", "surface2": "#161616", "hover": "#222222",
        "border": "#2b2b2b", "grid": "#1c1c1c", "text": "#f5f5f5", "muted": "#a3a3a3", "accent": "#2dd4bf",
        "accent_hover": "#5eead4", "accent_text": "#04201c", "selection": "#0f3d3a", "danger": "#ff6b6b",
        "warning": "#e3b341", "warning_text": "#1b1300", "info": "#b197fc", "table_bg": "#050505",
        "table_alt": "#111111"}),
    ("midnight-blue", "Midnight Blue", "dark", {
        "bg": "#0b1220", "sidebar": "#0e1628", "surface": "#111a2e", "surface2": "#18233b", "hover": "#22304f",
        "border": "#2a3a5e", "grid": "#1c2742", "text": "#e2e8f5", "muted": "#9aa8c7", "accent": "#60a5fa",
        "accent_hover": "#93c5fd", "accent_text": "#07152b", "selection": "#1e3a6e", "danger": "#f87171",
        "warning": "#fbbf24", "warning_text": "#1f1600", "info": "#c4b5fd"}),
    ("graphite", "Graphite", "dark", {
        "bg": "#1a1b1e", "sidebar": "#1e1f22", "surface": "#222326", "surface2": "#2a2b2f", "hover": "#34363b",
        "border": "#3d3f45", "grid": "#2e3034", "text": "#ececec", "muted": "#a8aaaf", "accent": "#f59e0b",
        "accent_hover": "#fbbf24", "accent_text": "#1f1300", "selection": "#4a3b14", "danger": "#f87171",
        "warning": "#facc15", "warning_text": "#1f1a00", "info": "#c4b5fd"}),
    ("nord", "Nord", "dark", {
        "bg": "#2e3440", "sidebar": "#2b303b", "surface": "#3b4252", "surface2": "#434c5e", "hover": "#4c566a",
        "border": "#4c566a", "grid": "#434c5e", "text": "#eceff4", "muted": "#cbd3e1", "accent": "#88c0d0",
        "accent_hover": "#8fbcbb", "accent_text": "#2e3440", "selection": "#4c5f7a", "danger": "#f5b8bd",
        "warning": "#ebcb8b", "warning_text": "#2e3440", "info": "#d3b6cf", "button_bg": "#434c5e",
        "button_hover": "#4c566a", "button_pressed": "#566178"}),
    ("dracula", "Dracula", "dark", {
        "bg": "#282a36", "sidebar": "#21222c", "surface": "#2d2f3d", "surface2": "#343746", "hover": "#44475a",
        "border": "#4a4d63", "grid": "#3a3c4e", "text": "#f8f8f2", "muted": "#bcc2e6", "accent": "#bd93f9",
        "accent_hover": "#d6bcfa", "accent_text": "#1e1b2e", "selection": "#44475a", "danger": "#ff8e8e",
        "warning": "#f1fa8c", "warning_text": "#282a36", "info": "#ff79c6"}),
    ("light", "Light", "light", {
        "bg": "#f3f5f8", "surface": "#ffffff", "surface2": "#eef1f5", "hover": "#e4e9f0", "border": "#d3dae3",
        "grid": "#e5e9ef", "text": "#1b2230", "muted": "#5b6779", "accent": "#0f766e", "accent_hover": "#115e59",
        "accent_text": "#ffffff", "selection": "#ccfbf1", "danger": "#cf222e", "warning": "#9a6700",
        "warning_text": "#ffffff", "info": "#7c3aed"}),
    ("rose-pine", "Rosé Pine", "dark", {
        "bg": "#191724", "sidebar": "#16141f", "surface": "#1f1d2e", "surface2": "#26233a", "hover": "#2f2b47",
        "border": "#403d52", "grid": "#2a283e", "text": "#e0def4", "muted": "#a9a5c4", "accent": "#ebbcba",
        "accent_hover": "#f0cfcd", "accent_text": "#191724", "selection": "#403d52", "danger": "#eb6f92",
        "warning": "#f6c177", "warning_text": "#191724", "info": "#c4a7e7"}),
]

BUILTIN_THEMES: dict[str, Theme] = {
    tid: Theme(id=tid, name=name, kind=kind, colors=_complete(core), builtin=True, base=tid)
    for tid, name, kind, core in _BUILTIN_SPECS
}
BUILTIN_ORDER = ["dark", "amoled", "midnight-blue", "graphite", "nord", "dracula", "light", "rose-pine", SYSTEM_ID]
SYSTEM_NAME = "Системная"


def builtin(theme_id: str) -> Theme:
    return BUILTIN_THEMES.get(theme_id, BUILTIN_THEMES[DEFAULT_ID]).copy()


# ---------- валидация ----------
_FONT = re.compile(r"^[\w .\-]{1,64}$", re.UNICODE)
USER_ID = re.compile(r"^user-[a-z0-9\-]{1,60}$")


def valid_font_family(value) -> bool:
    """Только буквы, цифры, пробел, точка, дефис, подчёркивание — значение попадает в QSS."""
    return isinstance(value, str) and bool(_FONT.match(value.strip()))


def valid_theme_id(value) -> bool:
    return isinstance(value, str) and (value in BUILTIN_ORDER or bool(USER_ID.match(value)))


def clean_name(value, default: str = "Моя тема") -> str:
    if not isinstance(value, str):
        return default
    text = " ".join("".join(ch for ch in value if ch.isprintable()).split())[:MAX_NAME].strip()
    return text or default


def _int_in(value, lo: int, hi: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        return None
    return int(value) if lo <= value <= hi else None


def theme_from_dict(data, *, theme_id: str, fallback: Theme | None = None) -> tuple[Theme, list[str]]:
    """Проверяет данные темы. Структурные ошибки → ThemeError; ошибочные значения → значение базовой темы
    и предупреждение. Неизвестные поля (в т.ч. попытки передать QSS, код или ссылки) игнорируются."""
    if not isinstance(data, dict):
        raise ThemeError("Файл темы должен содержать JSON-объект")
    if data.get("format") != FORMAT:
        raise ThemeError("Это не файл темы IP Intelligence")
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ThemeError("Некорректная версия схемы темы")
    if version > SCHEMA_VERSION:
        raise ThemeError(f"Тема создана в более новой версии приложения (схема {version})")
    warnings: list[str] = []
    base_id = data.get("base") if data.get("base") in BUILTIN_THEMES else None
    kind = data.get("kind") if data.get("kind") in ("dark", "light") else None
    base = fallback or builtin(base_id or ("light" if kind == "light" else DEFAULT_ID))
    theme = base.copy(id=theme_id, builtin=False, base=base_id or base.base, kind=kind or base.kind)
    theme.name = clean_name(data.get("name"), base.name)

    colors = data.get("colors", {})
    if not isinstance(colors, dict):
        warnings.append("Раздел colors имеет неверный формат — использованы цвета базовой темы")
        colors = {}
    for key, value in colors.items():
        if key not in COLOR_TOKENS:
            warnings.append(f"Неизвестный цвет «{str(key)[:40]}» пропущен")
            continue
        parsed = parse_color(value)
        if parsed is None:
            warnings.append(f"Некорректное значение цвета «{COLOR_TOKENS[key][1]}» — использовано значение по умолчанию")
        else:
            theme.colors[key] = parsed

    font = data.get("font", {})
    if isinstance(font, dict):
        family = font.get("family")
        if family is not None:
            if valid_font_family(family):
                theme.font_family = family.strip()
            else:
                warnings.append("Недопустимое название шрифта — использован шрифт по умолчанию")
        if "size" in font:
            size = _int_in(font.get("size"), *FONT_SIZE)
            if size is None:
                warnings.append(f"Размер шрифта должен быть от {FONT_SIZE[0]} до {FONT_SIZE[1]}")
            else:
                theme.font_size = size
    if "density" in data:
        if data["density"] in DENSITIES:
            theme.density = data["density"]
        else:
            warnings.append("Неизвестная плотность интерфейса — использована «Обычная»")
    for key, (lo, hi), label in (("radius", RADIUS, "Радиус скругления"),
                                 ("scrollbar_width", SCROLLBAR, "Толщина скроллбаров")):
        if key in data:
            value = _int_in(data[key], lo, hi)
            if value is None:
                warnings.append(f"{label} должен быть от {lo} до {hi}")
            else:
                setattr(theme, key, value)
    if "animations" in data:
        if isinstance(data["animations"], bool):
            theme.animations = data["animations"]
        else:
            warnings.append("Параметр animations должен быть true или false")
    ignored = set(data) - {"format", "version", "name", "kind", "base", "colors", "font", "density", "radius",
                           "scrollbar_width", "animations"}
    if ignored:
        warnings.append("Пропущены неподдерживаемые поля: " + ", ".join(sorted(str(k)[:30] for k in ignored)[:5]))
    return theme, warnings


def overrides_of(theme: Theme, base: Theme) -> dict:
    """Отличия темы от встроенной (для хранения изменений встроенной темы в настройках)."""
    full, ref = theme.to_dict(), base.to_dict()
    diff = {k: v for k, v in full.items() if k not in ("name", "colors") and v != ref[k]}
    colors = {k: v for k, v in full["colors"].items() if v != ref["colors"][k]}
    if colors:
        diff["colors"] = colors
    return diff


def apply_overrides(base: Theme, overrides: dict) -> Theme:
    if not overrides:
        return base.copy()
    data = {"format": FORMAT, "version": SCHEMA_VERSION, **{k: v for k, v in overrides.items()
                                                            if k not in ("format", "version", "name", "base")}}
    theme, warnings = theme_from_dict(data, theme_id=base.id, fallback=base)
    for w in warnings:
        log.warning("Изменения темы: %s", w)
    return theme.copy(builtin=base.builtin, name=base.name, base=base.base)


# ---------- хранилище ----------
class ThemeStore:
    """Пользовательские темы: %LOCALAPPDATA%\\IP-Intelligence\\themes\\<id>.json."""

    def __init__(self, directory: Path):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)

    def _path(self, theme_id: str) -> Path:
        if not USER_ID.match(theme_id):
            raise ThemeError("Некорректный идентификатор темы")
        return self.dir / f"{theme_id}.json"

    @staticmethod
    def read_file(path: Path, theme_id: str) -> tuple[Theme, list[str]]:
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise ThemeError("Файл темы слишком большой")
            raw = path.read_text(encoding="utf-8-sig")
            data = json.loads(raw)
        except ThemeError:
            raise
        except UnicodeDecodeError as exc:
            raise ThemeError("Файл темы не в кодировке UTF-8") from exc
        except json.JSONDecodeError as exc:
            raise ThemeError(f"Файл темы повреждён: {exc.msg} (строка {exc.lineno})") from exc
        except OSError as exc:
            raise ThemeError(f"Не удалось прочитать файл темы: {exc.strerror or exc}") from exc
        return theme_from_dict(data, theme_id=theme_id)

    def list(self) -> list[Theme]:
        themes = []
        for path in sorted(self.dir.glob("user-*.json")):
            theme_id = path.stem
            if not USER_ID.match(theme_id):
                continue
            try:
                theme, warnings = self.read_file(path, theme_id)
            except ThemeError as exc:
                log.warning("Тема %s пропущена: %s", path.name, exc)
                continue
            for w in warnings:
                log.warning("Тема %s: %s", path.name, w)
            themes.append(theme)
        return sorted(themes, key=lambda t: t.name.lower())

    def get(self, theme_id: str) -> Theme | None:
        try:
            path = self._path(theme_id)
            return self.read_file(path, theme_id)[0] if path.is_file() else None
        except ThemeError as exc:
            log.warning("Тема %s не загружена: %s", theme_id, exc)
            return None

    def save(self, theme: Theme) -> Theme:
        path = self._path(theme.id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(theme.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
        return theme

    def new_id(self, name: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "theme"
        return f"user-{slug}-{uuid.uuid4().hex[:8]}"

    def unique_name(self, name: str, exclude: str | None = None) -> str:
        taken = {t.name.lower() for t in self.list() if t.id != exclude} | {t.name.lower() for t in BUILTIN_THEMES.values()}
        taken.add(SYSTEM_NAME.lower())
        name = clean_name(name)
        if name.lower() not in taken:
            return name
        n = 2
        while f"{name} ({n})".lower() in taken:
            n += 1
        return f"{name} ({n})"

    def create(self, theme: Theme, name: str) -> Theme:
        name = self.unique_name(name)
        return self.save(theme.copy(id=self.new_id(name), name=name, builtin=False,
                                    base=theme.base if theme.base in BUILTIN_THEMES else DEFAULT_ID))

    def rename(self, theme_id: str, name: str) -> Theme:
        theme = self.get(theme_id)
        if theme is None:
            raise ThemeError("Тема не найдена")
        return self.save(theme.copy(name=self.unique_name(name, exclude=theme_id)))

    def delete(self, theme_id: str) -> None:
        self._path(theme_id).unlink(missing_ok=True)

    def import_file(self, path: Path) -> tuple[Theme, list[str]]:
        theme, warnings = self.read_file(Path(path), "user-import")
        return self.create(theme, theme.name), warnings

    @staticmethod
    def export_file(theme: Theme, path: Path) -> None:
        Path(path).write_text(json.dumps(theme.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
