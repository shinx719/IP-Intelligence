"""Справочники AbuseIPDB: категории жалоб и типы использования сети.

Категории — официальная классификация https://www.abuseipdb.com/categories (ID 1–23).
Типы использования — значения поля usageType из https://docs.abuseipdb.com/.
"""

from __future__ import annotations

# id -> (английское название AbuseIPDB, русский перевод)
CATEGORIES: dict[int, tuple[str, str]] = {
    1: ("DNS Compromise", "Компрометация DNS"),
    2: ("DNS Poisoning", "Отравление DNS"),
    3: ("Fraud Orders", "Мошеннические заказы"),
    4: ("DDoS Attack", "DDoS-атака"),
    5: ("FTP Brute-Force", "Перебор паролей FTP"),
    6: ("Ping of Death", "Ping of Death"),
    7: ("Phishing", "Фишинг"),
    8: ("Fraud VoIP", "Мошенничество VoIP"),
    9: ("Open Proxy", "Открытый прокси"),
    10: ("Web Spam", "Веб-спам"),
    11: ("Email Spam", "Email-спам"),
    12: ("Blog Spam", "Спам в блогах"),
    13: ("VPN IP", "VPN IP"),
    14: ("Port Scan", "Сканирование портов"),
    15: ("Hacking", "Взлом"),
    16: ("SQL Injection", "SQL-инъекция"),
    17: ("Spoofing", "Спуфинг"),
    18: ("Brute-Force", "Перебор паролей"),
    19: ("Bad Web Bot", "Вредоносный веб-бот"),
    20: ("Exploited Host", "Скомпрометированный хост"),
    21: ("Web App Attack", "Атака на веб-приложение"),
    22: ("SSH", "SSH"),
    23: ("IoT Targeted", "Атака на IoT"),
}

USAGE_TYPES: dict[str, str] = {
    "Commercial": "Коммерческая",
    "Organization": "Организация",
    "Government": "Государственная",
    "Military": "Военная",
    "University/College/School": "Образовательная",
    "Library": "Библиотека",
    "Content Delivery Network": "CDN",
    "Fixed Line ISP": "Фиксированный провайдер",
    "Mobile ISP": "Мобильный провайдер",
    "Data Center/Web Hosting/Transit": "Дата-центр / хостинг / транзит",
    "Search Engine Spider": "Поисковый робот",
    "Reserved": "Зарезервирован",
}


def category_name(category_id: int, lang: str = "ru") -> str:
    entry = CATEGORIES.get(category_id)
    if entry is None:
        return f"Категория #{category_id}" if lang == "ru" else f"Category #{category_id}"
    return entry[1] if lang == "ru" else entry[0]


def usage_type_label(value: str | None, lang: str = "ru") -> str | None:
    if not value:
        return None
    if lang != "ru":
        return value
    return USAGE_TYPES.get(value, value)
