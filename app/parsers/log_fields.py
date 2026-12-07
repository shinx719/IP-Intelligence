"""Явно указанное направление адреса в журнале: поле источника (Source) или назначения (Destination).

Направление определяется только по имени поля непосредственно перед адресом — key=value (Syslog, CEF, LEEF,
iptables, URL-параметры), "ключ": "значение" (JSON, в т.ч. вложенные объекты ECS source.ip), XML-теги
и <Data Name="…"> (журналы Windows), подписи «Source IP: …». Если поле не называет направление явно
(«from», «IpAddress», «client», позиция в CSV), направление не угадывается — возвращается None.
"""

from __future__ import annotations

import re

SOURCE = "src"
DESTINATION = "dst"

_SUFFIX = r"(?:network)?(?:pre|post)?(?:nat|translated)?(?:ip|ipv4|ipv6|addr|address|ipaddr|ipaddress|host)?s?"
_SOURCE_KEY = re.compile(rf"^(?:src|source){_SUFFIX}$")
_DESTINATION_KEY = re.compile(rf"^(?:dst|dest|destination){_SUFFIX}$")
_ADDRESS_KEYS = {"ip", "ips", "ipv4", "ipv6", "address", "addr", "ipaddress", "ipaddr", "nat", "translated"}

_WINDOW = 160  # символов перед адресом
_BRACE_SCAN = 400  # поиск объемлющего JSON-объекта для вложенных ключей (source: {ip: …})

# <Data Name="SourceAddress">1.2.3.4
_XML_NAME = re.compile(r"""Name\s*=\s*["']([^"'<>]{1,64})["']\s*>\s*$""", re.IGNORECASE)
# <Source><Ip>1.2.3.4  /  <SourceIp>1.2.3.4
_XML_TAG = re.compile(r"(?:<([A-Za-z_][\w.\-]{0,63})(?:\s[^<>]*)?>\s*)?<([A-Za-z_][\w.\-]{0,63})(?:\s[^<>]*)?>\s*$")
# хвост списка значений: "src_ips": ["185.220.101.14", "…
_LIST_TAIL = re.compile(r"""\[\s*(?:["']?[^"'\[\],\s]*["']?\s*,\s*)*$""")
_WORD = re.compile(r"[A-Za-z_][\w.\-]*$")
_KEY_DELIMS = "\"'"
# Cisco ASA: «src outside:185.220.101.9/4444 dst inside:10.0.0.40/22» — поле, затем имя интерфейса
_INTERFACE = re.compile(r"\b(src|dst|source|destination)\s+[\w.\-]{1,32}:\s*$", re.IGNORECASE)
_JSON_PARENT = re.compile(r"""["']([A-Za-z_][\w.\-]{0,63})["']\s*:\s*$""")


def _norm(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def key_direction(key: str) -> str | None:
    """Направление по имени поля (src_ip, Source IP, destinationTranslatedAddress, source.ip …)."""
    words = key.split()
    for count in range(1, len(words) + 1):  # «Failed login. Source IP» → «IP», «SourceIP», …
        norm = _norm("".join(words[-count:]))
        if _SOURCE_KEY.match(norm):
            return SOURCE
        if _DESTINATION_KEY.match(norm):
            return DESTINATION
    return None


def _json_parent_keys(text: str, pos: int) -> list[str]:
    """Имена объемлющих JSON-объектов (ближайший первым): {"source": {"nat": {"ip": …"""
    keys: list[str] = []
    depth = 0
    lower = max(0, pos - _BRACE_SCAN)
    i = pos - 1
    while i >= lower and len(keys) < 3:
        ch = text[i]
        if ch == "}":
            depth += 1
        elif ch == "{":
            if depth:
                depth -= 1
            else:
                m = _JSON_PARENT.search(text, max(lower, i - 80), i)
                if not m:
                    break
                keys.append(m.group(1))
                i = m.start()
        i -= 1
    return keys


def _key_before(line: str) -> tuple[str, int] | None:
    """Имя поля перед значением в конце строки (разбор справа налево, без поиска по всей строке):
    src=…, "src_ip": "…", Source IP: …, "src_ips": ["1.1.1.1", "…  → (ключ из 1–3 слов, позиция ключа)."""
    end = len(line.rstrip())
    if end and line[end - 1] in _KEY_DELIMS:  # открывающая кавычка значения
        end = len(line[:end - 1].rstrip())
    if end and line[end - 1] == ",":  # не первый элемент списка
        bracket = line.rfind("[", 0, end)
        if bracket < 0 or not _LIST_TAIL.fullmatch(line, bracket, end):
            return None
        end = len(line[:bracket].rstrip())
    elif end and line[end - 1] == "[":
        end = len(line[:end - 1].rstrip())
    if line.endswith("=>", 0, end):
        end -= 2
    elif end and line[end - 1] in "=:":
        end -= 1
    else:
        return None
    end = len(line[:end].rstrip())
    if end and line[end - 1] in _KEY_DELIMS:
        end -= 1
    words: list[str] = []
    pos = end
    while len(words) < 3:
        space = line.rfind(" ", 0, pos)
        part = line[space + 1:pos]
        m = _WORD.search(part)
        if not m:
            break
        words.insert(0, m.group(0))
        if m.start() or space < 0 or (space and line[space - 1] == " "):
            pos = space + 1 + m.start()
            break  # слово начинается не после одиночного пробела — дальше ключ не продолжается
        pos = space
    if not words:
        return None
    return " ".join(words), pos


def field_direction(text: str, start: int) -> str | None:
    """Направление адреса, начинающегося в позиции start, либо None (поле не указывает направление)."""
    window = text[max(0, start - _WINDOW):start]
    line = window[window.rfind("\n") + 1:]
    tail = line.rstrip()
    if not tail:
        return None
    last = tail[-1]
    if last == ">":  # XML: <Data Name="SourceAddress">, <SourceIp>, <Source><Ip>
        m = _XML_NAME.search(line)
        if m:
            return key_direction(m.group(1))
        m = _XML_TAG.search(line)
        if not m:
            return None
        direction = key_direction(m.group(2))
        if direction is None and m.group(1) and _norm(m.group(2)) in _ADDRESS_KEYS:
            direction = key_direction(m.group(1))
        return direction
    if last not in "=:\"'[,>":
        return None  # «from 1.2.3.4», CSV и т.п. — поля нет
    if last == ":":
        m = _INTERFACE.search(line, max(0, len(tail) - 48))
        if m:
            return key_direction(m.group(1))
    found = _key_before(line)
    if found is None:
        return None
    key, key_pos = found
    direction = key_direction(key)
    if direction is None and _norm(key.split()[-1]) in _ADDRESS_KEYS:
        for parent in _json_parent_keys(text, start - len(line) + key_pos):
            direction = key_direction(parent)
            if direction is not None or _norm(parent) not in _ADDRESS_KEYS:
                break
    return direction
