"""Условная цветовая классификация Abuse Confidence Score.

Это визуальная шкала приложения, а не официальный стандарт AbuseIPDB.
Abuse Confidence Score — оценка AbuseIPDB, а не математическая вероятность вредоносности.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RiskLevel:
    key: str
    label: str
    low: int
    high: int
    color: str  # фон (стандартная шкала — экспорт XLSX; в интерфейсе цвет берётся из темы)
    text_color: str  # контрастный текст
    short: str = ""  # краткая подпись: уровень не передаётся только цветом


RISK_LEVELS: tuple[RiskLevel, ...] = (
    RiskLevel("clean", "0% — нет оценки риска", 0, 0, "#16a34a", "#ffffff", "нет"),
    RiskLevel("low", "1–24% — низкий", 1, 24, "#86efac", "#052e16", "низк."),
    RiskLevel("medium", "25–49% — средний", 25, 49, "#facc15", "#422006", "сред."),
    RiskLevel("high", "50–79% — высокий", 50, 79, "#fb923c", "#431407", "выс."),
    RiskLevel("critical", "80–100% — критический", 80, 100, "#ef4444", "#ffffff", "крит."),
)

UNKNOWN_LEVEL = RiskLevel("unknown", "Не проверено / ошибка", -1, -1, "#6b7280", "#ffffff", "")


def risk_level(score: int | None) -> RiskLevel:
    if score is None:
        return UNKNOWN_LEVEL
    for level in RISK_LEVELS:
        if level.low <= score <= level.high:
            return level
    return UNKNOWN_LEVEL


def level_by_key(key: str) -> RiskLevel:
    for level in (*RISK_LEVELS, UNKNOWN_LEVEL):
        if level.key == key:
            return level
    raise KeyError(key)
