"""Извлечение IP-адресов из произвольного текста, логов и списков.

* IPv4 и IPv6, адреса с портами (1.2.3.4:80, [2001:db8::1]:443), IPv6 с зоной (fe80::1%eth0).
* Валидация стандартным модулем ipaddress, нормализация IPv6 (сжатая форма, нижний регистр),
  IPv4-mapped IPv6 (::ffff:1.2.3.4) приводится к IPv4.
* Дубликаты удаляются с сохранением порядка первого появления.
* Неглобальные/специальные адреса исключаются с указанием причины.
* Обезвреженные IOC (8[.]8[.]8[.]8, 8(.)8(.)8(.)8, 8{.}8…, 8[dot]8…) распознаются; позиции вхождений
  (`iter_occurrences`) указываются в исходном тексте — для подсветки.
* Для каждого адреса запоминается явно указанное поле источника/назначения (`app/parsers/log_fields.py`).
"""

from __future__ import annotations

import ipaddress
import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

from app.parsers.log_fields import field_direction

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

# IPv4: не часть более длинной последовательности чисел через точку (версии, OID и т.п.)
_IPV4_RE = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?!\.?\d)(?![\w])")
# IPv6-кандидат: шестнадцатеричные группы через двоеточия, возможна IPv4-часть и зона
_IPV6_RE = re.compile(
    r"(?<![\w:.])((?:[0-9A-Fa-f]{0,4}:){2,7}(?:(?:\d{1,3}\.){3}\d{1,3}|[0-9A-Fa-f]{1,4})?)(?:%[\w.-]+)?(?![\w:]|\.\d)"
)

# обезвреженная точка в IOC: [.] (.) {.} [dot] (dot)
_DEFANG_RE = re.compile(r"\[\.\]|\(\.\)|\{\.\}|\[dot\]|\(dot\)", re.IGNORECASE)

EXCLUSION_REASONS = {
    "private": "Частные (RFC 1918 / ULA)",
    "loopback": "Loopback",
    "link_local": "Link-local",
    "multicast": "Multicast",
    "unspecified": "Неопределённые (0.0.0.0, ::)",
    "reserved": "Зарезервированные / специальные",
    "shared": "Shared / CGNAT (100.64.0.0/10)",
    "documentation": "Документационные / тестовые",
    "non_global": "Прочие неглобальные",
}

_DOC_NETS = tuple(
    ipaddress.ip_network(n)
    for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32", "3fff::/20")
)
_SHARED_NET = ipaddress.ip_network("100.64.0.0/10")


@dataclass
class ExtractionResult:
    unique: list[str] = field(default_factory=list)  # глобальные адреса для проверки
    total_found: int = 0  # все валидные вхождения (с дубликатами и исключёнными)
    duplicates: int = 0
    excluded: Counter = field(default_factory=Counter)  # причина -> число уникальных адресов
    excluded_ips: list[str] = field(default_factory=list)
    invalid_count: int = 0
    invalid_samples: list[str] = field(default_factory=list)
    defanged: int = 0  # вхождений в обезвреженной записи (8[.]8[.]8[.]8)
    directions: dict[str, set[str]] = field(default_factory=dict)  # адрес -> {"src", "dst"} по явным полям

    @property
    def excluded_count(self) -> int:
        return sum(self.excluded.values())

    @property
    def unique_valid(self) -> int:
        return len(self.unique) + self.excluded_count


def classify(addr: IPAddress) -> str | None:
    """Причина исключения или None, если адрес глобальный и подлежит проверке."""
    if addr.is_unspecified:
        return "unspecified"
    if addr.is_loopback:
        return "loopback"
    if addr.is_link_local:
        return "link_local"
    if addr.is_multicast:
        return "multicast"
    if any(addr in net for net in _DOC_NETS if net.version == addr.version):
        return "documentation"
    if addr.version == 4 and addr in _SHARED_NET:
        return "shared"
    if addr.is_reserved:
        return "reserved"
    if addr.is_private:
        return "private"
    if not addr.is_global:
        return "non_global"
    return None


def normalize(text: str) -> IPAddress | None:
    candidate = text.strip().strip("[]")
    if "%" in candidate:
        candidate = candidate.split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(candidate)
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def _looks_like_ipv6(candidate: str) -> bool:
    """Отсеивает время (12:30:45), MAC-адреса и т.п. при подсчёте «некорректных»."""
    return "::" in candidate or candidate.count(":") == 7


@dataclass(slots=True)
class Occurrence:
    """Вхождение адреса: позиции [start, end) в исходном тексте, нормализованный адрес или None (некорректный)."""

    start: int
    end: int
    candidate: str
    ip: str | None
    defanged: bool


def refang(text: str) -> tuple[str, list[int], list[int]]:
    """Заменяет обезвреженные точки на «.». Возвращает текст и таблицу сдвигов для пересчёта позиций."""
    marks: list[int] = []  # позиции в новом тексте, после которых сдвиг увеличивается
    shifts: list[int] = []  # накопленный сдвиг (исходный − новый)
    parts: list[str] = []
    last = removed = 0
    for m in _DEFANG_RE.finditer(text):
        parts.append(text[last:m.start()])
        parts.append(".")
        removed += len(m.group(0)) - 1
        marks.append(m.start() - (removed - (len(m.group(0)) - 1)) + 1)
        shifts.append(removed)
        last = m.end()
    if not marks:
        return text, marks, shifts
    parts.append(text[last:])
    return "".join(parts), marks, shifts


def _original(pos: int, marks: list[int], shifts: list[int]) -> int:
    i = bisect_right(marks, pos)
    return pos + (shifts[i - 1] if i else 0)


def iter_occurrences(text: str) -> Iterator[Occurrence]:
    """Все вхождения IP-адресов (и некорректных кандидатов) в порядке появления."""
    norm, marks, shifts = refang(text)
    matches: list[tuple[int, str, bool]] = []  # (позиция, текст, ipv6?)
    for m in _IPV4_RE.finditer(norm):
        matches.append((m.start(1), m.group(1), False))
    for m in _IPV6_RE.finditer(norm):
        matches.append((m.start(1), m.group(0), True))
    matches.sort(key=lambda item: item[0])

    v4_spans_inside_v6: set[int] = set()
    for pos, candidate, is_v6 in matches:
        if is_v6:
            # IPv4-часть внутри IPv6 (::ffff:1.2.3.4) не считаем отдельным адресом
            tail = candidate.split("%", 1)[0]
            if "." in tail:
                v4_spans_inside_v6.add(pos + tail.rfind(":") + 1)

    known: dict[str, str | None] = {}  # в журналах адреса повторяются: разбор ipaddress — один раз
    for pos, candidate, is_v6 in matches:
        if not is_v6 and pos in v4_spans_inside_v6:
            continue
        if candidate in known:
            ip = known[candidate]
        else:
            addr = normalize(candidate)
            ip = known[candidate] = None if addr is None else str(addr)
        if ip is None and is_v6 and not _looks_like_ipv6(candidate.split("%", 1)[0]):
            continue  # время, MAC-адрес и т.п. — не адрес и не «некорректный адрес»
        start = _original(pos, marks, shifts) if marks else pos
        end = _original(pos + len(candidate) - 1, marks, shifts) + 1 if marks else pos + len(candidate)
        yield Occurrence(start, end, candidate, ip, end - start != len(candidate))


def extract_ips(text: str, max_invalid_samples: int = 20) -> ExtractionResult:
    result = ExtractionResult()
    seen: set[str] = set()
    excluded_seen: set[str] = set()
    for occ in iter_occurrences(text):
        if occ.ip is None:
            result.invalid_count += 1
            if len(result.invalid_samples) < max_invalid_samples:
                result.invalid_samples.append(text[occ.start:occ.end][:64])
            continue
        result.total_found += 1
        result.defanged += occ.defanged
        key = occ.ip
        direction = field_direction(text, occ.start)
        if direction:
            result.directions.setdefault(key, set()).add(direction)
        if key in seen or key in excluded_seen:
            result.duplicates += 1
            continue
        reason = classify(ipaddress.ip_address(key))
        if reason:
            excluded_seen.add(key)
            result.excluded[reason] += 1
            result.excluded_ips.append(key)
        else:
            seen.add(key)
            result.unique.append(key)
    return result


def merge(results: list[ExtractionResult]) -> ExtractionResult:
    """Объединяет результаты нескольких источников без повторного разбора текста."""
    merged = ExtractionResult()
    seen: set[str] = set()
    excluded_seen: set[str] = set()
    for res in results:
        merged.total_found += res.total_found
        merged.duplicates += res.duplicates
        merged.invalid_count += res.invalid_count
        merged.defanged += res.defanged
        for ip, dirs in res.directions.items():
            merged.directions.setdefault(ip, set()).update(dirs)
        merged.invalid_samples.extend(res.invalid_samples[: max(0, 20 - len(merged.invalid_samples))])
        for ip in res.unique:
            if ip in seen:
                merged.duplicates += 1
            else:
                seen.add(ip)
                merged.unique.append(ip)
        for ip in res.excluded_ips:
            if ip in excluded_seen:
                merged.duplicates += 1
            else:
                excluded_seen.add(ip)
                merged.excluded_ips.append(ip)
                reason = classify(ipaddress.ip_address(ip)) or "non_global"
                merged.excluded[reason] += 1
    return merged
