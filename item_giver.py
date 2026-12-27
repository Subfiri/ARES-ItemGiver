# -*- coding: utf-8 -*-
"""
ARES-Server Item Giver (Web UI, stdlib-only, zero pip installs, strictly on disk D).
Direct one-click delivery uses ARES-Host's built-in loopback HostAdminApi:
    POST http://127.0.0.1:<admin-port>/admin/command
    Authorization: Bearer <token from session-control-token-file>
    {"name": "inventory", "arguments": ["<account>", "add", "<technical-name>", "<quantity>"]}
Icon PNGs are served read-only from your local icons directories (icons_real/, aug_icons_real/, icons/).
Weapon tiers I-IV map internally to T0-T3 for icon filenames ONLY.
"""

from __future__ import annotations

import datetime
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ru_loc import (
    PERK_LABELS_RU,
    extract_perk_tokens,
    load_arc9_translations,
    perk_labels_ru,
    translate_name_ru,
)

TOOL_DIR = Path(__file__).resolve().parent
UI_HTML_FILE = TOOL_DIR / "ui.html"
SETTINGS_FILE = TOOL_DIR / "item_giver_settings.json"


def _pick_existing_path(candidates: Tuple[Path, ...], fallback: Path) -> Path:
    for cand in candidates:
        if cand.exists():
            return cand
    return fallback


GAMEDATA_DIR = _pick_existing_path(
    (
        TOOL_DIR.parent / "gamedata",
        TOOL_DIR.parent / "gamedata-catalog",
        Path(r"D:\ARES\gamedata-fresh"),
    ),
    Path(r"D:\ARES\gamedata-fresh"),
)
HOST_CONF_FILE = _pick_existing_path(
    (
        TOOL_DIR.parent / "host" / "ares-host.conf",
        Path(r"D:\ARES\out\host\ares-host.conf"),
    ),
    Path(r"D:\ARES\out\host\ares-host.conf"),
)
EXPERIENCE_JSON_CANDIDATES = (
    TOOL_DIR.parent / "host" / "content" / "experience.json",
    Path(r"D:\ARES\out\host\content\experience.json"),
    Path(r"D:\ARES\out\host-staged\content\experience.json"),
    Path(r"D:\ARES\work-main\Host\src\Ares.Host\bin\Release\net10.0\content\experience.json"),
)
# Official ARES-Host level -> total XP table (levels 1..75) from content/experience.json
_OFFICIAL_LEVEL_TOTAL_XP: Tuple[int, ...] = (
    5000, 15000, 26000, 37000, 49000, 62000, 76000, 91000, 107000, 124000,
    142000, 161000, 181000, 202000, 224000, 248000, 273000, 299000, 326000, 354000,
    383000, 414000, 446000, 479000, 513000, 548000, 584000, 621000, 659000, 697000,
    736000, 776000, 817000, 858000, 900000, 943000, 986000, 1030000, 1074000, 1119000,
    1164000, 1210000, 1256000, 1302000, 1349000, 1396000, 1443000, 1490000, 1538000, 1586000,
    1634000, 1682000, 1730000, 1778000, 1827000, 1876000, 1925000, 1974000, 2023000, 2072000,
    2121000, 2170000, 2219000, 2268000, 2317000, 2366000, 2416000, 2466000, 2516000, 2566000,
    2616000, 2666000, 2716000, 2766000, 2816000,
)


def _load_level_total_xp() -> Tuple[Tuple[int, ...], str]:
    for cand in EXPERIENCE_JSON_CANDIDATES:
        try:
            if cand.is_file():
                raw = json.loads(cand.read_text(encoding="utf-8-sig"))
                levels = raw.get("levels")
                if isinstance(levels, list) and len(levels) >= 75 and all(isinstance(x, int) and x > 0 for x in levels):
                    return tuple(levels), str(cand)
        except Exception:
            continue
    return _OFFICIAL_LEVEL_TOTAL_XP, "embedded official content/experience.json"


LEVEL_TOTAL_XP, LEVEL_XP_SOURCE = _load_level_total_xp()
MAX_PLAYER_LEVEL = len(LEVEL_TOTAL_XP)


def clamp_level(value: Any) -> int:
    try:
        lvl = int(value)
    except (ValueError, TypeError):
        lvl = 1
    return max(1, min(MAX_PLAYER_LEVEL, lvl))


def level_to_total_xp(level: Any) -> int:
    return LEVEL_TOTAL_XP[clamp_level(level) - 1]


DEFAULT_ADMIN_PORT = 18082
DEFAULT_REMOTE_URL = f"http://127.0.0.1:{DEFAULT_ADMIN_PORT}"
DEFAULT_TOKEN_FILE = _pick_existing_path(
    (
        TOOL_DIR.parent / "session-control-token.txt",
        Path(r"D:\ARES\session-control-token.txt"),
    ),
    Path(r"D:\ARES\session-control-token.txt"),
)
DEFAULT_BIND_HOST = "127.0.0.1"
DEFAULT_WEB_PORT = 18181

# Local read-only PNG icon directories (no game assets are bundled in this repo)
ICONS_DIR = TOOL_DIR / "icons_real"
EXTRA_AUG_ICONS_DIR = TOOL_DIR / "aug_icons_real"
EXTRA_ICONS_DIR = TOOL_DIR / "icons"
ICON_DIRS = (ICONS_DIR, EXTRA_AUG_ICONS_DIR, EXTRA_ICONS_DIR)
SUPPORTED_ICON_EXTS = {".png"}

# Items explicitly excluded from catalog & granting
BLOCKED_TECH_NAMES: set[str] = {
    "DA_Item_BasicMeleeWeapon",  # Raider Tool / Инструмент рейдера
    # Ungrantable via ARES-Host (excluded ItemCategory 16/17/19) AND no icon
    "DA_Item_Currency_BattlePassPoints",  # Cred (cat=17)
    "DA_Item_OutpostRoomsInstalled",  # cat=19
    "DA_Item_RoundsExtracted",  # cat=19
    "DA_Item_RoundsPlayed",  # cat=19
    "DA_Item_XP_Points",  # cat=17
    "DA_Item_Currency_ExpeditionReward",  # Expedition Rewards (cat=17)
    "DA_Item_Currency_LiveEvent03",  # Merits (cat=17)
    "DA_Item_Currency_LiveEvent04",  # Merits (cat=17)
    "DA_Item_Currency_LiveEvent05",  # Merits (cat=17)
    "DA_Item_Currency_LiveEvent06",  # Merits (cat=17)
    "DA_Item_Currency_LiveEventCurrency",  # Merits (cat=17)
    "DA_Item_Currency_SubwayPromoA",  # Merits (cat=17)
    "DA_Item_Currency_SubwayPromoB",  # Merits (cat=17)
    "DA_Item_Currency_SubwayPromoC",  # Merits (cat=17)
    "DA_Item_Currency_WinterEvent",  # Merits (cat=17)
    "DA_Item_Currency_BaseRewardPassPoints",  # Reward Pass Points (cat=17)
    "DA_Item_Currency_FlickeringFlamesRewardPassPoints",  # Reward Pass Points (cat=17)
    "DA_Item_Currency_FrozenTrailRewardPassPoints",  # Reward Pass Points (cat=17)
    "DA_Item_Currency_LegacyRewardPassPoints",  # Reward Pass Points (cat=17)
    "DA_Item_Currency_MilestonePoints",  # Reward Pass Points (cat=17)
    "DA_Item_ResourceGenerator_01",  # Scrappy (cat=16)
    "DA_Item_ResourceGenerator_02",  # Scrappy (cat=16)
    "DA_Item_ResourceGenerator_03",  # Scrappy (cat=16)
    "DA_Item_ResourceGenerator_04",  # Scrappy (cat=16)
    "DA_Item_ResourceGenerator_05",  # Scrappy (cat=16)
    # RecycleStation is absent from workshop.json (non-functional in-game)
    "DA_Item_RecycleStation_01",
    "DA_Item_ChamberStation_RecycleStation_02",
    "DA_Item_ChamberStation_RecycleStation_03",
    # ResearchStation is not in workshop.json stationOrder (breaks workshop menu)
    "DA_Item_ChamberStation_ResearchStation_01",
    "DA_Item_ChamberStation_ResearchStation_02",
    "DA_Item_ChamberStation_ResearchStation_03",
    "DA_Item_ChamberStation_ResearchStation_04",
}

# Verified exact icon aliases (tech_name -> lowercase icon stem without .png)
EXACT_ICON_ALIASES: Dict[str, str] = {
    "DA_Item_HomingMissile": "t_ui_icon_homingmissilegrenade",
    "DA_Item_Recipe_Recipe_Defib": "t_ui_icon_defibrillator",
    "DA_Item_Recipe_Recipe_VitaShot": "t_ui_icon_healthpack_01",
}

EDGE_CANDIDATES = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]

DEFAULT_ACCOUNTS = ["raider", "raider2"]
ROMAN_TIERS = ["I", "II", "III", "IV", "V"]
TIER_TO_ICON_SUFFIX: Dict[str, str] = {
    "I": "T0",
    "II": "T1",
    "III": "T2",
    "IV": "T3",
    "V": "T3",
}
_ICON_VARIANT_SUFFIXES = ("", "_smallicon", "_a", "_bigicon", "_big_a", "_big")
_TECH_PREFIX_RE = re.compile(r"^DA_(?:Item|Redirector)_", re.IGNORECASE)
_TRAILING_TIER_RE = re.compile(r"_T[0-3]$", re.IGNORECASE)
_SAFE_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,32}$")
_SAFE_ICON_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]+\.png$", re.IGNORECASE)

CATEGORIES = [
    "Все",
    "Валюты",
    "Оружие",
    "Моды",
    "Аугменты",
    "Гранаты / метаемое",
    "Расходники",
    "Патроны",
    "Верстаки",
    "Прочее",
]

# Workshop stations matching ARES-Server workshop.json stationOrder.
# RecycleStation (absent from workshop.json) and ResearchStation (breaks workshop menu) are excluded.
WORKSHOP_STATIONS: List[Dict[str, Any]] = [
    {
        "tech": "DA_Item_Smelter_01",
        "name": "Верстак",
        "en_name": "Workbench",
        "note": "Станция мастерской (workshop.json). Выдача через inventory add.",
        "tiers": {
            "I": "DA_Item_Smelter_01",
        },
    },
    {
        "tech": "DA_Item_WeaponBench_01",
        "name": "Оружейный верстак",
        "en_name": "Gunsmith",
        "note": "Станция мастерской (workshop.json). Выдача через inventory add.",
        "tiers": {
            "I": "DA_Item_WeaponBench_01",
            "II": "DA_Item_WeaponBench_02",
            "III": "DA_Item_WeaponBench_03",
            "IV": "DA_Item_ChamberStation_WeaponBench_04",
        },
    },
    {
        "tech": "DA_Item_ArmorBench_01",
        "name": "Верстак снаряжения",
        "en_name": "Gear Bench",
        "note": "Станция мастерской (workshop.json). Выдача через inventory add.",
        "tiers": {
            "I": "DA_Item_ArmorBench_01",
            "II": "DA_Item_ChamberStation_ArmorBench_02",
            "III": "DA_Item_ChamberStation_ArmorBench_03",
        },
    },
    {
        "tech": "DA_Item_ItemBench_01",
        "name": "Станция утилит",
        "en_name": "Utility Station",
        "note": "Станция мастерской (workshop.json). Выдача через inventory add.",
        "tiers": {
            "I": "DA_Item_ItemBench_01",
            "II": "DA_Item_ItemBench_02",
            "III": "DA_Item_ItemBench_03",
        },
    },
    {
        "tech": "DA_Item_PotionStation_01",
        "name": "Медлаборатория",
        "en_name": "Medical Lab",
        "note": "Станция мастерской (workshop.json). Выдача через inventory add.",
        "tiers": {
            "I": "DA_Item_PotionStation_01",
            "II": "DA_Item_ChamberStation_PotionStation_02",
            "III": "DA_Item_ChamberStation_PotionStation_03",
        },
    },
    {
        "tech": "DA_Item_AssemblyStation_01",
        "name": "Очиститель",
        "en_name": "Refiner",
        "note": "Станция мастерской (workshop.json). Выдача через inventory add.",
        "tiers": {
            "I": "DA_Item_AssemblyStation_01",
            "II": "DA_Item_ChamberStation_AssemblyStation_02",
            "III": "DA_Item_ChamberStation_AssemblyStation_03",
        },
    },
    {
        "tech": "DA_Item_ExplosiveBench_01",
        "name": "Станция взрывчатки",
        "en_name": "Explosives Station",
        "note": "Станция мастерской (workshop.json). Выдача через inventory add.",
        "tiers": {
            "I": "DA_Item_ExplosiveBench_01",
            "II": "DA_Item_ChamberStation_ExplosiveBench_02",
            "III": "DA_Item_ChamberStation_ExplosiveBench_03",
        },
    },
]


SPECIAL_CURRENCY_ENTRIES: List[Dict[str, Any]] = [
    {
        "tech": "DA_Item_GrindCurrency",
        "name": "Монеты",
        "en_name": "Coins",
        "asset_id": -898439395,
        "command_mode": "inventory_add",
        "note": "Кошелёк ARES-Host (inventory add). Основная валюта.",
        "default_qty": 10000,
    },
    {
        "tech": "DA_Item_Currency_Hard",
        "name": "Рейдерские жетоны",
        "en_name": "Raider Tokens",
        "asset_id": 941631263,
        "command_mode": "inventory_add",
        "note": "Кошелёк (inventory add DA_Item_Currency_Hard). Если не добавлен в menu-currency.json, Host отклонит.",
        "default_qty": 1000,
    },
    {
        "tech": "DA_Item_Currency_ResearchPoints",
        "name": "Очки исследований",
        "en_name": "Research Points",
        "asset_id": 1206014721,
        "command_mode": "inventory_add",
        "note": "Кошелёк мастерской (inventory add DA_Item_Currency_ResearchPoints).",
        "default_qty": 1000,
    },
    {
        "tech": "DA_Item_Currency_BattlePassPoints",
        "name": "Кредиты (Cred)",
        "en_name": "Cred",
        "asset_id": 1979925731,
        "command_mode": "inventory_add",
        "note": "Очки пропуска (inventory add DA_Item_Currency_BattlePassPoints).",
        "default_qty": 1000,
    },
    {
        "tech": "__EXPERIENCE_SET__",
        "name": "Скилл-поинты (через опыт/уровень)",
        "en_name": "Experience / Level -> Skill Points",
        "asset_id": 1853323517,
        "command_mode": "experience_level",
        "note": "В ARES-Host нет прямой выдачи скилл-поинтов: выберите уровень 1–75 (experience <acc> set <totalXp>). Уровень 75 = 2 816 000 XP.",
        "default_qty": 75,
    },
    {
        "tech": "__SKILLS_RESET__",
        "name": "Сброс скилл-поинтов (бесплатно)",
        "en_name": "Reset Skills",
        "asset_id": 0,
        "command_mode": "skills_reset",
        "note": "Бесплатный возврат всех потраченных очков навыков (skills <acc> reset). Действует со следующего входа/рейда.",
        "default_qty": 1,
    },
]


RARITY_ID_TO_NAME: Dict[int, str] = {
    1: "common",
    2: "uncommon",
    3: "rare",
    4: "epic",
    5: "legendary",
    6: "amplified",
}

MAX_STACK_CALLS = 50


def _norm_lang(lang: Optional[str]) -> str:
    return "en" if str(lang or "").strip().lower().startswith("en") else "ru"


def split_into_stacks(qty: int, max_stack: int) -> List[int]:
    """Split a positive quantity into chunks no larger than max_stack."""
    q = max(1, int(qty))
    ms = max(1, int(max_stack))
    if ms >= q:
        return [q]
    full, rem = divmod(q, ms)
    chunks = [ms] * full
    if rem:
        chunks.append(rem)
    return chunks


@dataclass
class ItemEntry:
    category: str
    display_name: str
    tech_name: str
    asset_id: int = 0
    note: str = ""
    tiers: Dict[str, str] = field(default_factory=dict)
    en_name: str = ""
    is_amplified: bool = False
    perks: List[str] = field(default_factory=list)
    perk_labels: List[str] = field(default_factory=list)
    command_mode: str = "inventory_add"
    default_qty: int = 1
    rarity: str = ""
    max_stack: int = 1

    @property
    def is_weapon(self) -> bool:
        return bool(self.tiers)

    @property
    def tier_label(self) -> str:
        if not self.tiers:
            return ""
        avail = [t for t in ROMAN_TIERS if t in self.tiers]
        if not avail:
            return ""
        return "-".join([avail[0], avail[-1]]) if len(avail) > 1 else avail[0]


def _load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _format_mod_note(mod_obj: dict) -> str:
    stats = (mod_obj.get("modifiers") or {}).get("stats") or {}
    parts = []
    for k, v in sorted(stats.items()):
        segs = []
        if v.get("add"):
            segs.append(f"{v['add']:+g}")
        if v.get("addMultiply", 1) != 1:
            segs.append(f"{(v['addMultiply'] - 1) * 100:+.0f}%")
        if v.get("multiply", 1) != 1:
            segs.append(f"x{v['multiply']:.2f}")
        if segs:
            parts.append(f"{k} {','.join(segs)}")
    return "; ".join(parts)


def load_catalog(gd_dir: Path = GAMEDATA_DIR) -> Tuple[List[ItemEntry], Dict[str, int]]:
    """Load real items from D:\\ARES\\gamedata-fresh with zero invention."""
    if not gd_dir.exists():
        raise FileNotFoundError(f"Папка с данными игры не найдена: {gd_dir}")

    usable = _load_json(gd_dir / "usable-items.json")
    menu_weapons = _load_json(gd_dir / "menu-weapons.json")
    display_names_raw = _load_json(gd_dir / "item-display-names.json")
    mods = _load_json(gd_dir / "weapon-mods.json")
    augments = _load_json(gd_dir / "augments.json")
    healing = _load_json(gd_dir / "healing-items.json")
    shields = _load_json(gd_dir / "menu-shields.json")
    currency = _load_json(gd_dir / "menu-currency.json")
    gadgets = _load_json(gd_dir / "menu-gadgets.json")
    salvage = _load_json(gd_dir / "menu-salvage.json")

    dn: Dict[int, str] = {x["assetId"]: x["name"] for x in display_names_raw if "assetId" in x and x.get("name")}
    stem_to_ru, mod_to_ru, _loc_meta = load_arc9_translations()
    mw_by_aid: Dict[int, dict] = {}
    for w in menu_weapons:
        aid = (w.get("description") or {}).get("gameAssetId")
        if aid is not None:
            mw_by_aid[aid] = w

    by_class: Dict[str, dict] = {u["itemClass"]: u for u in usable if u.get("itemClass")}
    rarity_by_tech: Dict[str, str] = {}
    max_stack_by_tech: Dict[str, int] = {}
    for u in usable:
        tn = u.get("technicalName") or ""
        if not tn:
            continue
        r_name = RARITY_ID_TO_NAME.get(u.get("rarity"), "")
        if r_name:
            rarity_by_tech[tn] = r_name
        ms_raw = u.get("maxStack")
        if isinstance(ms_raw, (int, float)) and int(ms_raw) >= 1:
            max_stack_by_tech[tn] = int(ms_raw)
    items: List[ItemEntry] = []
    seen_tech: set[str] = set()
    redirector_techs: set[str] = {
        w["technicalName"] for w in menu_weapons if w.get("technicalName", "").startswith("DA_Redirector_")
    }

    def add_item(entry: ItemEntry) -> None:
        if not entry.tech_name or entry.tech_name in seen_tech or entry.tech_name in BLOCKED_TECH_NAMES:
            return
        if not entry.rarity:
            entry.rarity = rarity_by_tech.get(entry.tech_name, "")
            if not entry.rarity and (entry.is_amplified or entry.tech_name.endswith("_Ascended")):
                entry.rarity = "amplified"
        if entry.category == "Валюты":
            entry.max_stack = 2000000000
        elif entry.max_stack <= 1:
            entry.max_stack = max(1, max_stack_by_tech.get(entry.tech_name, 1))
        seen_tech.add(entry.tech_name)
        items.append(entry)

    # 0. Валюты и скилл-поинты (через команды ARES-Host)
    for ce in SPECIAL_CURRENCY_ENTRIES:
        add_item(ItemEntry(
            category="Валюты",
            display_name=ce["name"],
            tech_name=ce["tech"],
            asset_id=int(ce.get("asset_id") or 0),
            note=ce.get("note") or "",
            en_name=ce.get("en_name") or "",
            command_mode=ce.get("command_mode") or "inventory_add",
            default_qty=int(ce.get("default_qty") or 1),
        ))
    # Prevent SkillPoints raw item from also duplicating under Прочее
    seen_tech.add("DA_Item_Currency_SkillPoints")

    # Pre-index base _Ascended (Amplified) weapons so they merge into base weapon Tier V
    ascended_by_base: Dict[str, str] = {}
    for u in usable:
        tname = u.get("technicalName", "")
        if tname.endswith("_Ascended") and not tname.startswith(("DA_Redirector_", "DA_ModSlot_")):
            base_tname = tname[:-len("_Ascended")]
            ascended_by_base[base_tname] = tname

    # 1. Оружие (firearms + melee, grouped by base weapon with tiers I-IV + V=Amplified)
    for u in usable:
        tags = u.get("itemTypeTags") or []
        tname = u.get("technicalName", "")
        if not tname or tname.startswith("DA_Redirector_") or tname.startswith("DA_ModSlot_"):
            continue
        is_firearm = "Inventory.ItemType.Weapon.Firearm" in tags
        is_melee = "Inventory.ItemType.Weapon.Melee" in tags
        if not (is_firearm or is_melee):
            continue

        aid = u.get("assetId", 0)
        en_name = dn.get(aid) or tname
        qids = u.get("qualityAssetIds") or []
        tiers: Dict[str, str] = {}
        is_amp = ("_Ascended" in tname) or en_name.lower().startswith("amplified ")
        perks = extract_perk_tokens(tname) if is_amp else []
        p_labels = perk_labels_ru(perks)

        if is_firearm and len(qids) > 1:
            for idx, qid in enumerate(qids[:4]):
                mw = mw_by_aid.get(qid)
                if mw and mw.get("technicalName"):
                    tiers[ROMAN_TIERS[idx]] = mw["technicalName"]
            if tname in ascended_by_base:
                tiers["V"] = ascended_by_base[tname]
        elif is_amp:
            tiers["V"] = tname
        else:
            tiers["I"] = tname

        ru_name = translate_name_ru(en_name, tname, stem_to_ru, mod_to_ru, is_amplified=is_amp)
        note = "Оружие (тиры " + "-".join([k for k in ROMAN_TIERS if k in tiers]) + ")" if len(tiers) > 1 else ""
        if is_amp and not perks:
            note = "Усиленное (тир V)"
        elif is_amp and perks:
            note = "Усиленный вариант (тир V)"

        add_item(ItemEntry(
            category="Оружие",
            display_name=ru_name,
            tech_name=tiers.get("I") or tiers.get("V") or tname,
            asset_id=aid,
            note=note,
            tiers=tiers,
            en_name=en_name,
            is_amplified=is_amp,
            perks=perks,
            perk_labels=p_labels,
        ))

    # 2. Моды
    for m in mods:
        tname = m.get("technicalName")
        if not tname:
            u = by_class.get(m.get("itemClass", ""))
            tname = u.get("technicalName") if u else ""
        if not tname:
            continue
        aid = m.get("assetId") or (by_class.get(m.get("itemClass", ""), {}).get("assetId", 0))
        en_name = dn.get(aid) or tname
        ru_name = translate_name_ru(en_name, tname, stem_to_ru, mod_to_ru)
        add_item(ItemEntry(
            category="Моды",
            display_name=ru_name,
            tech_name=tname,
            asset_id=aid,
            note=_format_mod_note(m),
            en_name=en_name,
        ))

    # 3. Аугменты
    for a in augments:
        tname = a.get("technicalName", "")
        aid = a.get("assetId", 0)
        en_name = dn.get(aid) or tname
        ru_name = translate_name_ru(en_name, tname, stem_to_ru, mod_to_ru)
        add_item(ItemEntry(
            category="Аугменты",
            display_name=ru_name,
            tech_name=tname,
            asset_id=aid,
            en_name=en_name,
        ))

    # 4. Гранаты / метаемое
    for u in usable:
        tags = u.get("itemTypeTags") or []
        tname = u.get("technicalName", "")
        if "Inventory.ItemType.Throwable" in tags:
            aid = u.get("assetId", 0)
            en_name = dn.get(aid) or tname
            ru_name = translate_name_ru(en_name, tname, stem_to_ru, mod_to_ru)
            add_item(ItemEntry(
                category="Гранаты / метаемое",
                display_name=ru_name,
                tech_name=tname,
                asset_id=aid,
                en_name=en_name,
            ))

    # 5. Расходники
    for h in healing:
        tname = h.get("technicalName", "")
        aid = h.get("assetId", 0)
        en_name = dn.get(aid) or tname
        ru_name = translate_name_ru(en_name, tname, stem_to_ru, mod_to_ru)
        add_item(ItemEntry(
            category="Расходники",
            display_name=ru_name,
            tech_name=tname,
            asset_id=aid,
            note="Лечение / ремкомплект",
            en_name=en_name,
        ))
    for u in usable:
        tags = u.get("itemTypeTags") or []
        tname = u.get("technicalName", "")
        if "Inventory.ItemType.Consumable" in tags:
            aid = u.get("assetId", 0)
            en_name = dn.get(aid) or tname
            ru_name = translate_name_ru(en_name, tname, stem_to_ru, mod_to_ru)
            add_item(ItemEntry(
                category="Расходники",
                display_name=ru_name,
                tech_name=tname,
                asset_id=aid,
                en_name=en_name,
            ))

    # 6. Патроны
    for u in usable:
        tags = u.get("itemTypeTags") or []
        tname = u.get("technicalName", "")
        if any(t.startswith("Inventory.ItemType.Ammunition.") for t in tags):
            aid = u.get("assetId", 0)
            en_name = dn.get(aid) or tname
            ru_name = translate_name_ru(en_name, tname, stem_to_ru, mod_to_ru)
            add_item(ItemEntry(
                category="Патроны",
                display_name=ru_name,
                tech_name=tname,
                asset_id=aid,
                en_name=en_name,
            ))

    # 6.5 Верстаки (grouped stations from workshop.json stationOrder)
    station_asset_by_tech: Dict[str, int] = {
        str(u.get("technicalName", "")): int(u.get("assetId") or 0)
        for u in usable if isinstance(u, dict) and u.get("technicalName")
    }
    for st in WORKSHOP_STATIONS:
        base_tech = st["tech"]
        tiers = dict(st["tiers"])
        add_item(ItemEntry(
            category="Верстаки",
            display_name=st["name"],
            tech_name=base_tech,
            asset_id=station_asset_by_tech.get(base_tech, 0),
            note=st.get("note") or "",
            tiers=tiers,
            en_name=st["en_name"],
            command_mode="station_add",
            default_qty=1,
            max_stack=1,
        ))
        for _t_tech in tiers.values():
            seen_tech.add(_t_tech)

    # 7. Прочее
    for group_list, note in [
        (shields, "Щит"),
        (currency, "Валюта"),
        (gadgets, "Гаджет"),
        (salvage, "Сальваж / материал"),
    ]:
        for x in group_list:
            tname = x.get("technicalName", "")
            aid = (x.get("description") or {}).get("gameAssetId") or x.get("assetId", 0)
            if not tname or tname in redirector_techs or tname.startswith("DA_ModSlot_"):
                continue
            en_name = dn.get(aid) or tname
            ru_name = translate_name_ru(en_name, tname, stem_to_ru, mod_to_ru)
            add_item(ItemEntry(
                category="Прочее",
                display_name=ru_name,
                tech_name=tname,
                asset_id=aid,
                note=note,
                en_name=en_name,
            ))

    for u in usable:
        tags = u.get("itemTypeTags") or []
        tname = u.get("technicalName", "")
        if not tname or tname in seen_tech or tname in redirector_techs or tname.startswith("DA_ModSlot_"):
            continue
        if any("GameplayOnly" in t for t in tags):
            continue
        aid = u.get("assetId", 0)
        en_name = dn.get(aid) or tname
        ru_name = translate_name_ru(en_name, tname, stem_to_ru, mod_to_ru)
        add_item(ItemEntry(
            category="Прочее",
            display_name=ru_name,
            tech_name=tname,
            asset_id=aid,
            en_name=en_name,
        ))

    items.sort(key=lambda e: (
        CATEGORIES.index(e.category) if e.category in CATEGORIES else 99,
        e.display_name.lower(),
        e.tech_name.lower(),
    ))

    counts: Dict[str, int] = {c: 0 for c in CATEGORIES if c != "Все"}
    for it in items:
        counts[it.category] = counts.get(it.category, 0) + 1
    counts["Все"] = len(items)
    return items, counts


def _strip_tech_stem(tech_name: str) -> str:
    stem = _TECH_PREFIX_RE.sub("", (tech_name or "").strip())
    return _TRAILING_TIER_RE.sub("", stem)


def build_icon_index(icons_dirs: Any = ICON_DIRS) -> Dict[str, Path]:
    dirs = (icons_dirs,) if isinstance(icons_dirs, Path) else tuple(icons_dirs)
    index: Dict[str, Path] = {}
    for icons_dir in dirs:
        try:
            if not icons_dir.is_dir():
                continue
            for entry in icons_dir.iterdir():
                if not entry.is_file():
                    continue
                if entry.suffix.lower() not in SUPPORTED_ICON_EXTS:
                    continue
                key = entry.stem.lower()
                if key not in index:
                    index[key] = entry
        except OSError:
            continue
    return index


def _find_icon_for_stem(icon_index: Dict[str, Path], stem: str, tier_suffix: Optional[str]) -> Optional[Path]:
    base = stem.lower()
    if tier_suffix:
        ts = tier_suffix.lower()
        for var in _ICON_VARIANT_SUFFIXES:
            hit = icon_index.get(f"t_ui_icon_{base}{var}_{ts}")
            if hit is not None:
                return hit
    else:
        for var in _ICON_VARIANT_SUFFIXES:
            hit = icon_index.get(f"t_ui_icon_{base}{var}")
            if hit is not None:
                return hit
    return None


def _stem_fallback_chain(stem: str) -> List[str]:
    chain = [stem]
    parts = stem.split("_")
    while len(parts) > 2:
        parts = parts[:-1]
        cand = "_".join(parts)
        if cand:
            chain.append(cand)
        if parts[-1].isdigit():
            break
    return chain


def resolve_item_icon(
    item: ItemEntry,
    icon_index: Dict[str, Path],
    roman_tier: Optional[str] = None,
) -> Tuple[Optional[Path], bool]:
    if not icon_index:
        return None, False

    tier_suffix = TIER_TO_ICON_SUFFIX.get(roman_tier or "", None)
    if not item.is_weapon:
        alias_stem = EXACT_ICON_ALIASES.get(item.tech_name)
        if alias_stem and alias_stem in icon_index:
            return icon_index[alias_stem], False
        stem = _strip_tech_stem(item.tech_name)
        for cand in _stem_fallback_chain(stem):
            hit = _find_icon_for_stem(icon_index, cand, None)
            if hit is not None:
                return hit, False
            low = cand.lower()
            for var in ("_01", "_t0", "_t1", "_t2", "_t3"):
                hit = icon_index.get(f"t_ui_icon_{low}{var}")
                if hit is not None:
                    return hit, False
        return None, False

    raw_stems: List[str] = []
    if roman_tier and roman_tier in item.tiers:
        raw_stems.append(_strip_tech_stem(item.tiers[roman_tier]))
    base_stem = _strip_tech_stem(item.tech_name)
    if base_stem not in raw_stems:
        raw_stems.append(base_stem)

    if tier_suffix:
        for st in raw_stems:
            hit = _find_icon_for_stem(icon_index, st, tier_suffix)
            if hit is not None:
                return hit, True

    for st in raw_stems:
        for fb in ("T0", "T3", None):
            if fb == tier_suffix:
                continue
            hit = _find_icon_for_stem(icon_index, st, fb)
            if hit is not None:
                return hit, False

    for st in raw_stems:
        for cand in _stem_fallback_chain(st)[1:]:
            if tier_suffix:
                hit = _find_icon_for_stem(icon_index, cand, tier_suffix)
                if hit is not None:
                    return hit, False
            for fb in ("T0", "T3", None):
                if fb == tier_suffix:
                    continue
                hit = _find_icon_for_stem(icon_index, cand, fb)
                if hit is not None:
                    return hit, False

    return None, False


MOD_SLOT_LABELS_RU: Dict[str, str] = {
    "DA_ModSlot_Firearm_Muzzle": "Дуло",
    "DA_ModSlot_Firearm_UnderBarrel": "Цевьё",
    "DA_ModSlot_Firearm_MagazineMedium": "Магазин (сред.)",
    "DA_ModSlot_Firearm_MagazineLight": "Магазин (лёгк.)",
    "DA_ModSlot_Firearm_MagazineShotgun": "Магазин (дробовик)",
    "DA_ModSlot_Firearm_Stock": "Приклад",
    "DA_ModSlot_Firearm_ShotgunMuzzle": "Дуло (дробовик)",
}

MOD_SLOT_LABELS_EN: Dict[str, str] = {
    "DA_ModSlot_Firearm_Muzzle": "Muzzle",
    "DA_ModSlot_Firearm_UnderBarrel": "Underbarrel",
    "DA_ModSlot_Firearm_MagazineMedium": "Magazine (Med.)",
    "DA_ModSlot_Firearm_MagazineLight": "Magazine (Light)",
    "DA_ModSlot_Firearm_MagazineShotgun": "Magazine (Shotgun)",
    "DA_ModSlot_Firearm_Stock": "Stock",
    "DA_ModSlot_Firearm_ShotgunMuzzle": "Muzzle (Shotgun)",
}


def _mod_slot_label_ru(slot_tech: str) -> str:
    if slot_tech in MOD_SLOT_LABELS_RU:
        return MOD_SLOT_LABELS_RU[slot_tech]
    cleaned = re.sub(r"^DA_ModSlot_(?:Firearm_)?", "", slot_tech or "")
    return cleaned or slot_tech


def _mod_slot_label_en(slot_tech: str) -> str:
    if slot_tech in MOD_SLOT_LABELS_EN:
        return MOD_SLOT_LABELS_EN[slot_tech]
    cleaned = re.sub(r"^DA_ModSlot_(?:Firearm_)?", "", slot_tech or "")
    return cleaned or slot_tech


def format_mods_spec(mods: Optional[List[Tuple[Optional[int], str]]]) -> str:
    if not mods:
        return ""
    parts: List[str] = []
    for slot, tech in mods:
        t = (tech or "").strip()
        if not t:
            continue
        if slot is not None:
            parts.append(f"{int(slot)}:{t}")
        else:
            parts.append(t)
    return ",".join(parts)


def normalize_mods_param(raw_mods: Any) -> List[Tuple[Optional[int], str]]:
    out: List[Tuple[Optional[int], str]] = []
    if not raw_mods:
        return out
    if isinstance(raw_mods, str):
        for tok in raw_mods.split(","):
            s = tok.strip()
            if not s:
                continue
            if ":" in s:
                sl, tn = s.split(":", 1)
                sl = sl.strip()
                tn = tn.strip()
                if sl.isdigit() and tn:
                    out.append((int(sl), tn))
            else:
                out.append((None, s))
        return out
    if isinstance(raw_mods, list):
        for entry in raw_mods:
            if isinstance(entry, dict):
                tn = str(entry.get("tech") or "").strip()
                if not tn:
                    continue
                sl_raw = entry.get("slot")
                sl: Optional[int] = None
                if sl_raw is not None and str(sl_raw).strip() != "":
                    try:
                        val = int(sl_raw)
                        if val >= 0:
                            sl = val
                    except (ValueError, TypeError):
                        sl = None
                out.append((sl, tn))
            elif isinstance(entry, str):
                out.extend(normalize_mods_param(entry))
    return out


_MOD_SUFFIX_RE = re.compile(r"\s*\(\+\d+\s*(?:мод\.|mods?)\)\s*$", re.IGNORECASE)


def format_label_with_mods(label: str, mods: Optional[List[Tuple[Optional[int], str]]], lang: str = "ru") -> str:
    clean = _MOD_SUFFIX_RE.sub("", (label or "").strip())
    if mods:
        n = len(mods)
        if _norm_lang(lang) == "en":
            return f"{clean} (+{n} {'mod' if n == 1 else 'mods'})"
        return f"{clean} (+{n} мод.)"
    return clean


def format_mods_cli(mods: Optional[List[Tuple[Optional[int], str]]]) -> str:
    """Plain comma-separated technical names for ARES-Host --mods flag (no slot prefix)."""
    if not mods:
        return ""
    return ",".join(t for _, raw in mods if (t := (raw or "").strip()))


def build_command(
    account: str,
    tech_name: str,
    qty: int,
    command_mode: str = "inventory_add",
    mods: Optional[List[Tuple[Optional[int], str]]] = None,
) -> str:
    acc = (account or "raider").strip() or "raider"
    if command_mode == "experience_level":
        total_xp = level_to_total_xp(qty)
        return f"experience {acc} set {total_xp}"
    q = max(0, int(qty))
    if command_mode == "experience_set":
        return f"experience {acc} set {q}"
    if command_mode == "skills_reset":
        return f"skills {acc} reset"
    cmd = f"inventory {acc} add {tech_name} {max(1, q)}"
    mods_cli = format_mods_cli(mods)
    if mods_cli:
        cmd += f" --mods {mods_cli}"
    return cmd


def build_grant_commands(
    account: str,
    tech_name: str,
    qty: int,
    command_mode: str = "inventory_add",
    mods: Optional[List[Tuple[Optional[int], str]]] = None,
    max_stack: int = 1,
    is_currency: bool = False,
) -> List[str]:
    if command_mode != "inventory_add":
        return [build_command(account, tech_name, qty, command_mode)]
    q = max(1, int(qty))
    acc = (account or "raider").strip() or "raider"
    eff_stack = 2000000000 if is_currency else max(1, int(max_stack or 1))
    chunks = split_into_stacks(q, eff_stack)
    mods_cli = format_mods_cli(mods)
    mod_suffix = f" --mods {mods_cli}" if mods_cli else ""
    return [f"inventory {acc} add {tech_name} {chunk}{mod_suffix}" for chunk in chunks[:MAX_STACK_CALLS]]


def read_host_config(conf_path: Path = HOST_CONF_FILE) -> Tuple[int, Path]:
    """Read admin-port and session-control-token-file strictly read-only from ares-host.conf."""
    admin_port = DEFAULT_ADMIN_PORT
    token_file = DEFAULT_TOKEN_FILE
    try:
        if not conf_path.is_file():
            return admin_port, token_file
        raw = conf_path.read_text(encoding="utf-8-sig")
        for line in raw.splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            key = k.strip().lower()
            val = v.strip().strip('"').strip("'")
            if key == "admin-port":
                try:
                    admin_port = int(val)
                except ValueError:
                    pass
            elif key == "session-control-token-file" and val:
                token_file = Path(val)
    except OSError:
        pass
    return admin_port, token_file


def normalize_remote_url(raw: str, default_port: int = DEFAULT_ADMIN_PORT) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = f"http://{s}"
    parsed = urllib.parse.urlsplit(s)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        scheme = "http"
    host = parsed.hostname or ""
    if not host:
        return ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = parsed.port if parsed.port is not None else default_port
    return f"{scheme}://{host}:{port}"


def _parse_host_port(base_url: str, fallback_port: int = DEFAULT_ADMIN_PORT) -> Tuple[str, int]:
    parsed = urllib.parse.urlsplit(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else fallback_port)
    return host, port


class HostAdminClient:
    """HTTP client for ARES-Host's HostAdminApi (local loopback or remote VPN proxy/tunnel)."""

    def __init__(self, conf_path: Path = HOST_CONF_FILE, settings_path: Path = SETTINGS_FILE) -> None:
        self.conf_path = conf_path
        self.settings_path = settings_path
        self.admin_port, self.token_file = read_host_config(conf_path)
        self.mode: str = "local"
        self.remote_url: str = DEFAULT_REMOTE_URL
        self.remote_token: str = ""
        self._load_settings()

    def _load_settings(self) -> None:
        try:
            if not self.settings_path.is_file():
                return
            data = json.loads(self.settings_path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                return
            mode = str(data.get("mode") or "local").strip().lower()
            self.mode = "remote" if mode == "remote" else "local"
            norm_url = normalize_remote_url(str(data.get("remote_url") or ""))
            if norm_url:
                self.remote_url = norm_url
            tok = str(data.get("remote_token") or "").strip()
            self.remote_token = tok
        except (OSError, ValueError, TypeError):
            pass

    def _save_settings(self) -> None:
        payload = {
            "mode": self.mode,
            "remote_url": self.remote_url,
            "remote_token": self.remote_token,
        }
        try:
            self.settings_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def get_settings(self) -> Dict[str, Any]:
        self.admin_port, self.token_file = read_host_config(self.conf_path)
        base_url = self._active_base_url()
        host, port = _parse_host_port(base_url, self.admin_port)
        return {
            "connectionMode": self.mode,
            "remoteUrl": self.remote_url,
            "hasRemoteToken": len(self.remote_token) >= 32,
            "localPort": self.admin_port,
            "localTokenFile": str(self.token_file),
            "activeHost": host,
            "activePort": port,
            "endpoint": f"{base_url}/admin/command",
        }

    def update_settings(
        self,
        mode: str,
        remote_url: Optional[str] = None,
        remote_token: Optional[str] = None,
        clear_token: bool = False,
    ) -> Tuple[bool, str]:
        m = (mode or "local").strip().lower()
        if m not in ("local", "remote"):
            return False, "Режим должен быть 'local' или 'remote'."
        if remote_url is not None:
            raw_url = remote_url.strip()
            if raw_url:
                norm = normalize_remote_url(raw_url)
                if not norm:
                    return False, "Некорректный адрес удалённого сервера (пример: http://26.118.65.64:18082)."
                self.remote_url = norm
        if clear_token:
            self.remote_token = ""
        elif remote_token is not None:
            tok = remote_token.strip()
            if tok:
                if len(tok) < 32:
                    return False, "Токен оператора должен быть не короче 32 символов."
                self.remote_token = tok
        self.mode = m
        self._save_settings()
        return True, "Настройки подключения сохранены."

    def _active_base_url(self) -> str:
        if self.mode == "remote":
            norm = normalize_remote_url(self.remote_url)
            if norm:
                return norm
        return f"http://127.0.0.1:{self.admin_port}"

    def _read_token(self) -> Optional[str]:
        if self.mode == "remote":
            return self.remote_token if len(self.remote_token) >= 32 else None
        try:
            if not self.token_file.is_file():
                return None
            tok = self.token_file.read_text(encoding="utf-8-sig").strip()
            return tok if len(tok) >= 32 else None
        except OSError:
            return None

    def _tcp_open(self, timeout: Optional[float] = None) -> bool:
        base_url = self._active_base_url()
        host, port = _parse_host_port(base_url, self.admin_port)
        if port <= 0:
            return False
        to = timeout if timeout is not None else (1.0 if self.mode == "remote" else 0.35)
        try:
            with socket.create_connection((host, port), timeout=to):
                return True
        except OSError:
            return False

    def run_command(self, name: str, arguments: List[str], timeout: float = 4.0, lang: str = "ru") -> Dict[str, Any]:
        is_en = _norm_lang(lang) == "en"
        self.admin_port, self.token_file = read_host_config(self.conf_path)
        base_url = self._active_base_url()
        host, port = _parse_host_port(base_url, self.admin_port)
        if port <= 0:
            return {
                "ok": False,
                "status_code": 0,
                "lines": [],
                "error": "admin_disabled",
                "message": (
                    "Admin API is disabled in ares-host.conf (admin-port = 0)."
                    if is_en
                    else "Admin API отключен в ares-host.conf (admin-port = 0)."
                ),
            }
        token = self._read_token()
        if not token:
            if is_en:
                msg = (
                    "Enter an operator token (at least 32 characters) for the remote server."
                    if self.mode == "remote"
                    else f"Operator token not found: {self.token_file}"
                )
            else:
                msg = (
                    "Укажите токен оператора (минимум 32 символа) для удалённого сервера."
                    if self.mode == "remote"
                    else f"Токен оператора не найден: {self.token_file}"
                )
            return {
                "ok": False,
                "status_code": 0,
                "lines": [],
                "error": "token_missing",
                "message": msg,
            }
        tcp_timeout = 1.0 if self.mode == "remote" else 0.25
        if not self._tcp_open(timeout=tcp_timeout):
            if is_en:
                hint = "Check Radmin VPN and port 18082 forwarding." if self.mode == "remote" else "Start START_ARES_SERVER.bat / start_server.bat."
                msg = f"ARES-Host offline ({host}:{port}). {hint}"
            else:
                hint = "Проверьте Radmin VPN и проброс порта 18082." if self.mode == "remote" else "Запустите START_ARES_SERVER.bat / start_server.bat."
                msg = f"ARES-Host офлайн ({host}:{port}). {hint}"
            return {
                "ok": False,
                "status_code": 0,
                "lines": [],
                "error": "host_offline",
                "message": msg,
            }

        url = f"{base_url}/admin/command"
        payload = json.dumps({"name": name, "arguments": arguments}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Content-Length": str(len(payload)),
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = resp.status
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            raw_err = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            try:
                body = json.loads(raw_err)
            except Exception:
                body = {"lines": [raw_err or str(exc)], "error": f"http_{exc.code}"}
            lines = [str(x) for x in (body.get("lines") or [])]
            auth_msg = (
                "Invalid operator token (HTTP 401/403)."
                if is_en
                else "Неверный токен оператора (HTTP 401/403)."
            )
            return {
                "ok": False,
                "status_code": exc.code,
                "lines": lines,
                "error": body.get("error") or f"http_{exc.code}",
                "message": lines[0] if lines else (auth_msg if exc.code in (401, 403) else f"HTTP {exc.code}"),
            }
        except (urllib.error.URLError, TimeoutError, OSError):
            if is_en:
                hint = "Check Radmin VPN and port 18082 forwarding." if self.mode == "remote" else "Start start_server.bat."
                msg = f"ARES-Host is not responding on {host}:{port}. {hint}"
            else:
                hint = "Проверьте Radmin VPN и проброс порта 18082." if self.mode == "remote" else "Запустите start_server.bat."
                msg = f"ARES-Host не отвечает на {host}:{port}. {hint}"
            return {
                "ok": False,
                "status_code": 0,
                "lines": [],
                "error": "host_offline",
                "message": msg,
            }

        lines = [str(x) for x in (body.get("lines") or [])]
        err = body.get("error")
        msg = " | ".join(lines) if lines else ("OK" if not err else str(err))
        return {
            "ok": code == 200 and not err,
            "status_code": code,
            "lines": lines,
            "error": err,
            "message": msg,
        }

    def list_accounts(self) -> Tuple[List[str], str, bool]:
        accounts = list(DEFAULT_ACCOUNTS)
        seen = {a.lower() for a in accounts}
        if not self._tcp_open():
            return accounts, "defaults", False
        res = self.run_command("account", ["list"], timeout=2.0)
        if not res["ok"]:
            return accounts, "defaults", False
        for line in res["lines"]:
            parts = line.strip().split()
            if not parts:
                continue
            name = parts[0]
            if name.lower().endswith("account(s).") or name.isdigit():
                continue
            if len(parts) >= 3 and parts[1].lower() == "id" and _SAFE_ACCOUNT_RE.match(name):
                if name.lower() not in seen:
                    accounts.append(name)
                    seen.add(name.lower())
        return accounts, ("remote-admin" if self.mode == "remote" else "host-admin"), True

    def check_status(self, lang: str = "ru") -> Dict[str, Any]:
        is_en = _norm_lang(lang) == "en"
        self.admin_port, self.token_file = read_host_config(self.conf_path)
        base_url = self._active_base_url()
        host, port = _parse_host_port(base_url, self.admin_port)
        token_ok = self._read_token() is not None
        online = False
        message = ""
        if port <= 0:
            message = "Admin API disabled (admin-port = 0)" if is_en else "Admin API отключен (admin-port = 0)"
        elif not token_ok:
            if is_en:
                message = (
                    "Remote server token is not set"
                    if self.mode == "remote"
                    else f"Token not found: {self.token_file.name}"
                )
            else:
                message = (
                    "Не задан токен для удалённого сервера"
                    if self.mode == "remote"
                    else f"Токен не найден: {self.token_file.name}"
                )
        elif not self._tcp_open():
            message = f"ARES-Host offline ({host}:{port})" if is_en else f"ARES-Host офлайн ({host}:{port})"
        else:
            probe = self.run_command("account", ["list"], timeout=2.0, lang=lang)
            if probe["ok"]:
                online = True
                if is_en:
                    kind = "remote" if self.mode == "remote" else "local"
                    message = f"Connected to {kind} ARES-Host ({host}:{port})"
                else:
                    kind = "удалённому" if self.mode == "remote" else "локальному"
                    message = f"Подключено к {kind} ARES-Host ({host}:{port})"
            else:
                message = probe["message"]
        return {
            "online": online,
            "mode": "host_admin_http",
            "connection_mode": self.mode,
            "remote_url": self.remote_url,
            "has_remote_token": len(self.remote_token) >= 32,
            "admin_port": port,
            "active_host": host,
            "endpoint": f"{base_url}/admin/command",
            "token_configured": token_ok,
            "token_file": str(self.token_file) if self.mode == "local" else "(remote token)",
            "message": message,
        }

    def give_item(
        self,
        account: str,
        tech_name: str,
        qty: int,
        command_mode: str = "inventory_add",
        mods: Optional[List[Tuple[Optional[int], str]]] = None,
        lang: str = "ru",
        max_stack: int = 1,
        is_currency: bool = False,
    ) -> Dict[str, Any]:
        is_en = _norm_lang(lang) == "en"
        acc = (account or "").strip()
        if not _SAFE_ACCOUNT_RE.match(acc):
            return {
                "account": acc,
                "ok": False,
                "status_code": 400,
                "lines": [],
                "command": build_command(acc or "?", tech_name, qty, command_mode, mods=mods),
                "message": f"Invalid account name: {acc}" if is_en else f"Некорректное имя аккаунта: {acc}",
            }
        if command_mode == "experience_level":
            lvl = clamp_level(qty)
            total_xp = level_to_total_xp(lvl)
            cmd = build_command(acc, tech_name, lvl, command_mode)
            res = self.run_command("experience", [acc, "set", str(total_xp)], lang=lang)
            lines = res.get("lines") or []
            first_line = lines[0] if lines else res.get("message", "")
            really_ok = bool(res["ok"]) and any(" now has " in ln for ln in lines)
        elif command_mode == "experience_set":
            q = max(0, min(2000000000, int(qty)))
            cmd = build_command(acc, tech_name, q, command_mode)
            res = self.run_command("experience", [acc, "set", str(q)], lang=lang)
            lines = res.get("lines") or []
            first_line = lines[0] if lines else res.get("message", "")
            really_ok = bool(res["ok"]) and any(" now has " in ln for ln in lines)
        elif command_mode == "skills_reset":
            cmd = build_command(acc, tech_name, 1, command_mode)
            res = self.run_command("skills", [acc, "reset"], lang=lang)
            lines = res.get("lines") or []
            first_line = lines[0] if lines else res.get("message", "")
            really_ok = bool(res["ok"]) and any(ln.startswith("Took back ") for ln in lines)
        else:
            q = max(1, min(2000000000, int(qty)))
            eff_stack = 2000000000 if is_currency else max(1, int(max_stack or 1))
            chunks = split_into_stacks(q, eff_stack)
            if len(chunks) > MAX_STACK_CALLS:
                max_qty = MAX_STACK_CALLS * eff_stack
                msg = (
                    f"Too many stacks ({len(chunks)} > {MAX_STACK_CALLS}). Max per grant: {max_qty} (max stack {eff_stack})."
                    if is_en
                    else f"Слишком много стаков ({len(chunks)} > {MAX_STACK_CALLS}). Максимум за одну выдачу: {max_qty} (стак {eff_stack})."
                )
                return {
                    "account": acc,
                    "ok": False,
                    "status_code": 400,
                    "lines": [],
                    "command": "; ".join(build_grant_commands(acc, tech_name, max_qty, "inventory_add", mods=mods, max_stack=eff_stack, is_currency=is_currency)),
                    "message": msg,
                }
            cmds = build_grant_commands(acc, tech_name, q, "inventory_add", mods=mods, max_stack=eff_stack, is_currency=is_currency)
            cmd = "; ".join(cmds)
            lines = []
            stack_ok = 0
            first_line = ""
            really_ok = True
            mod_ok_count = 0
            mod_total = 0
            mod_failures: List[str] = []
            for chunk in chunks:
                res = self.run_command("inventory", [acc, "add", tech_name, str(chunk)], lang=lang)
                clines = list(res.get("lines") or [])
                cfirst = clines[0] if clines else res.get("message", "")
                c_ok = bool(res["ok"]) and any(ln.startswith("Added ") for ln in clines)
                lines.extend(clines)
                if not c_ok:
                    really_ok = False
                    first_line = cfirst
                    break
                stack_ok += 1
                if not first_line:
                    first_line = cfirst
                if mods:
                    for _slot, mod_tech in mods:
                        mt = (mod_tech or "").strip()
                        if not mt:
                            continue
                        mod_total += 1
                        mres = self.run_command("inventory", [acc, "add", mt, str(chunk)], lang=lang)
                        mlines = list(mres.get("lines") or [])
                        mfirst = mlines[0] if mlines else mres.get("message", "")
                        m_ok = bool(mres["ok"]) and any(ln.startswith("Added ") for ln in mlines)
                        lines.extend(mlines)
                        if m_ok:
                            mod_ok_count += 1
                        else:
                            err_lbl = "error" if is_en else "ошибка"
                            mod_failures.append(f"{mt}: {mfirst or err_lbl}")
            if really_ok and len(chunks) > 1:
                stack_summary = "+".join(str(c) for c in chunks)
                first_line = (
                    f"Added {q} ({stack_summary}) in {len(chunks)} stacks"
                    if is_en
                    else f"Выдано {q} ({stack_summary}) за {len(chunks)} стак."
                )
            elif not really_ok and stack_ok > 0:
                first_line = (
                    f"Stacks {stack_ok}/{len(chunks)}: {first_line}"
                    if is_en
                    else f"Стаки {stack_ok}/{len(chunks)}: {first_line}"
                )
            if mod_failures:
                really_ok = False
                if is_en:
                    first_line = f"{first_line} | mods {mod_ok_count}/{mod_total} (errors: {'; '.join(mod_failures)})"
                else:
                    first_line = f"{first_line} | моды {mod_ok_count}/{mod_total} (ошибки: {'; '.join(mod_failures)})"
            elif mod_total > 0:
                first_line = (
                    f"{first_line} | mods: {mod_ok_count}/{mod_total} granted"
                    if is_en
                    else f"{first_line} | моды: {mod_ok_count}/{mod_total} выдано"
                )
            return {
                "account": acc,
                "ok": really_ok,
                "status_code": res["status_code"],
                "lines": lines,
                "command": cmd,
                "commands": cmds,
                "message": first_line or (("Granted" if really_ok else "Command not confirmed by server") if is_en else ("Выдано" if really_ok else "Команда не подтверждена сервером")),
            }
        return {
            "account": acc,
            "ok": really_ok,
            "status_code": res["status_code"],
            "lines": lines,
            "command": cmd,
            "commands": [cmd],
            "message": first_line or (("Granted" if really_ok else "Command not confirmed by server") if is_en else ("Выдано" if really_ok else "Команда не подтверждена сервером")),
        }


def load_weapon_mod_slots(gd_dir: Path = GAMEDATA_DIR) -> Dict[str, List[Dict[str, Any]]]:
    """Build weapon technicalName -> ordered list of mod slots with compatible mods from gamedata."""
    if not gd_dir.exists():
        return {}
    menu_weapons = _load_json(gd_dir / "menu-weapons.json")
    usable = _load_json(gd_dir / "usable-items.json")
    display_names_raw = _load_json(gd_dir / "item-display-names.json")
    mods_raw = _load_json(gd_dir / "weapon-mods.json")
    dn: Dict[int, str] = {x["assetId"]: x["name"] for x in display_names_raw if "assetId" in x and x.get("name")}
    stem_to_ru, mod_to_ru, _loc_meta = load_arc9_translations()
    usable_by_aid: Dict[int, dict] = {u["assetId"]: u for u in usable if "assetId" in u}
    mod_stats_by_class: Dict[str, str] = {m["itemClass"]: _format_mod_note(m) for m in mods_raw if m.get("itemClass")}

    slot_defs: Dict[int, Tuple[str, str, List[Dict[str, Any]]]] = {}
    for w in menu_weapons:
        tname = w.get("technicalName", "")
        if not tname.startswith("DA_ModSlot_"):
            continue
        desc = w.get("description") or {}
        sc = desc.get("slotConfig") or {}
        if sc.get("discriminator") != "singleSlot":
            continue
        slot_aid = desc.get("gameAssetId")
        if slot_aid is None:
            continue
        allowed_aids = sc.get("allowedSlotAssetIds") or []
        compat: List[Dict[str, Any]] = []
        for maid in allowed_aids:
            u = usable_by_aid.get(maid)
            if not u:
                continue
            mt = u.get("technicalName", "")
            if not mt:
                continue
            en = dn.get(maid) or mt
            ru = translate_name_ru(en, mt, stem_to_ru, mod_to_ru)
            quality = int(u.get("qualityLevel") or 0)
            note = mod_stats_by_class.get(u.get("itemClass", ""), "")
            compat.append({
                "tech": mt,
                "name": ru,
                "enName": en,
                "quality": quality,
                "note": note,
            })
        compat.sort(key=lambda m: (m["enName"].lower(), m["tech"].lower()))
        slot_defs[int(slot_aid)] = (tname, _mod_slot_label_ru(tname), compat)

    result: Dict[str, List[Dict[str, Any]]] = {}
    mw_by_aid: Dict[int, dict] = {}
    for w in menu_weapons:
        tname = w.get("technicalName", "")
        desc = w.get("description") or {}
        aid = desc.get("gameAssetId")
        if aid is not None:
            mw_by_aid[int(aid)] = w
        if not tname or tname.startswith("DA_ModSlot_"):
            continue
        sc = desc.get("slotConfig") or {}
        if sc.get("discriminator") != "structuralSlot":
            continue
        sids = sc.get("slotAssetIDs") or []
        if not sids:
            continue
        slots_out: List[Dict[str, Any]] = []
        for idx, sid in enumerate(sids):
            sd = slot_defs.get(int(sid))
            if sd is None:
                continue
            slot_tech, slot_label, compat = sd
            slots_out.append({
                "index": idx,
                "slotTech": slot_tech,
                "label": slot_label,
                "enLabel": _mod_slot_label_en(slot_tech),
                "mods": compat,
            })
        if slots_out:
            result[tname] = slots_out

    # Ensure tiered redirectors (II-IV) and Ascended (V) variants inherit base Tier I slots if missing
    for u in usable:
        base_tname = u.get("technicalName", "")
        if not base_tname or base_tname not in result:
            continue
        base_slots = result[base_tname]
        for qid in (u.get("qualityAssetIds") or []):
            mw = mw_by_aid.get(int(qid))
            if mw and mw.get("technicalName"):
                result.setdefault(mw["technicalName"], base_slots)
        asc_tname = f"{base_tname}_Ascended"
        if asc_tname not in result:
            for u2 in usable:
                if u2.get("technicalName") == asc_tname:
                    result[asc_tname] = base_slots
                    break
    return result


class ClientLifecycle:
    """Tracks browser window heartbeat and cleanly shuts down the server when the app window closes."""

    def __init__(
        self,
        auto_close: bool = True,
        shutdown_grace: float = 2.5,
        startup_grace: float = 60.0,
        heartbeat_timeout: float = 90.0,
    ) -> None:
        self.auto_close = bool(auto_close)
        self.shutdown_grace = float(shutdown_grace)
        self.startup_grace = float(startup_grace)
        self.heartbeat_timeout = float(heartbeat_timeout)
        self.lock = threading.Lock()
        self.started_at = time.monotonic()
        self.ever_connected = False
        self.last_heartbeat = 0.0
        self.shutdown_timer: Optional[threading.Timer] = None
        self.shutting_down = False
        self.server: Optional[ThreadingHTTPServer] = None

    def attach_server(self, srv: ThreadingHTTPServer) -> None:
        with self.lock:
            self.server = srv

    def mark_alive(self) -> None:
        with self.lock:
            self.ever_connected = True
            self.last_heartbeat = time.monotonic()
            if self.shutdown_timer is not None:
                self.shutdown_timer.cancel()
                self.shutdown_timer = None

    def schedule_shutdown(self, delay: Optional[float] = None) -> bool:
        if not self.auto_close:
            return False
        wait_s = self.shutdown_grace if delay is None else max(0.05, float(delay))
        with self.lock:
            if self.shutting_down:
                return True
            if self.shutdown_timer is not None:
                self.shutdown_timer.cancel()
            timer = threading.Timer(wait_s, self._do_shutdown)
            timer.daemon = True
            self.shutdown_timer = timer
            timer.start()
            return True

    def _do_shutdown(self) -> None:
        with self.lock:
            if self.shutting_down:
                return
            self.shutting_down = True
            self.shutdown_timer = None
            srv = self.server
        if srv is not None:
            threading.Thread(target=srv.shutdown, daemon=True).start()

    def start_watchdog(self) -> None:
        if not self.auto_close:
            return

        def _watch() -> None:
            while True:
                time.sleep(2.0)
                with self.lock:
                    if self.shutting_down:
                        return
                    now = time.monotonic()
                    if self.ever_connected:
                        idle = now - self.last_heartbeat
                        if idle > self.heartbeat_timeout:
                            should_stop = True
                        else:
                            should_stop = False
                    else:
                        should_stop = (now - self.started_at) > self.startup_grace
                if should_stop:
                    self._do_shutdown()
                    return

        threading.Thread(target=_watch, daemon=True).start()


class AppState:
    def __init__(self, auto_close: bool = True) -> None:
        self.lifecycle = ClientLifecycle(auto_close=auto_close)
        self.items, self.counts = load_catalog(GAMEDATA_DIR)
        self.weapon_mod_slots = load_weapon_mod_slots(GAMEDATA_DIR)
        self.icon_index = build_icon_index(ICON_DIRS)
        roots: List[Path] = []
        for d in ICON_DIRS:
            try:
                if d.is_dir():
                    roots.append(d.resolve())
            except OSError:
                continue
        self.icons_roots_resolved: Tuple[Path, ...] = tuple(roots)
        self.icons_root_resolved: Optional[Path] = roots[0] if roots else None
        # Exact lowercase filename whitelist for safe serving
        self.allowed_icons: Dict[str, Path] = {p.name.lower(): p for p in self.icon_index.values()}
        self.item_by_tech: Dict[str, ItemEntry] = {}
        self.catalog_payload = self._build_catalog_payload()
        self.host = HostAdminClient(HOST_CONF_FILE)
        self.log_lock = threading.Lock()
        self.delivery_log: List[Dict[str, Any]] = []

    def _build_catalog_payload(self) -> Dict[str, Any]:
        def _norm_en(s: str) -> str:
            return re.sub(r"[^a-z0-9]+", "", (s or "").lower())

        en_to_icon: Dict[str, str] = {}
        serialized = []
        matched_items = 0
        for idx, it in enumerate(self.items):
            self.item_by_tech[it.tech_name] = it
            for tv in it.tiers.values():
                self.item_by_tech[tv] = it
            tier_icons: Dict[str, Optional[str]] = {}
            exact_tiers: Dict[str, bool] = {}
            if it.is_weapon:
                for tr in ROMAN_TIERS:
                    if tr not in it.tiers:
                        continue
                    p, is_exact = resolve_item_icon(it, self.icon_index, tr)
                    tier_icons[tr] = p.name if p is not None else None
                    exact_tiers[tr] = bool(is_exact)
                default_icon = tier_icons.get("I") or tier_icons.get("V") or next((v for v in tier_icons.values() if v), None)
            else:
                p, _ = resolve_item_icon(it, self.icon_index, None)
                default_icon = p.name if p is not None else None
            if default_icon and not it.tech_name.startswith("DA_Item_Recipe_") and it.en_name:
                k = _norm_en(it.en_name)
                if k and k not in en_to_icon:
                    en_to_icon[k] = default_icon
            serialized.append({
                "id": idx,
                "category": it.category,
                "name": it.display_name,
                "enName": it.en_name,
                "tech": it.tech_name,
                "assetId": it.asset_id,
                "note": it.note,
                "isWeapon": it.is_weapon,
                "isAmplified": it.is_amplified,
                "rarity": it.rarity,
                "maxStack": it.max_stack,
                "perks": it.perks,
                "perkLabels": it.perk_labels,
                "tierLabel": it.tier_label,
                "tiers": it.tiers,
                "icon": default_icon,
                "tierIcons": tier_icons,
                "exactTiers": exact_tiers,
                "commandMode": it.command_mode,
                "defaultQty": it.default_qty,
            })

        # Second pass: resolve "<Item Name> Blueprint" recipes to the exact matching base item icon
        for entry in serialized:
            if not entry["icon"] and entry["tech"].startswith("DA_Item_Recipe_"):
                en = entry.get("enName") or ""
                if en.lower().endswith(" blueprint"):
                    base_key = _norm_en(en[:-len(" blueprint")].strip())
                    if base_key and base_key in en_to_icon:
                        entry["icon"] = en_to_icon[base_key]
            if entry["icon"]:
                matched_items += 1
        return {
            "categories": CATEGORIES,
            "counts": self.counts,
            "romanTiers": ROMAN_TIERS,
            "total": len(self.items),
            "iconsMatched": matched_items,
            "iconsTotal": len(self.icon_index),
            "maxLevel": MAX_PLAYER_LEVEL,
            "levelTotalXp": list(LEVEL_TOTAL_XP),
            "levelXpSource": LEVEL_XP_SOURCE,
            "weaponModSlots": self.weapon_mod_slots,
            "items": serialized,
        }

    def record_log(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        stamped = {
            "time": datetime.datetime.now().strftime("%H:%M:%S"),
            **entry,
        }
        with self.log_lock:
            self.delivery_log.insert(0, stamped)
            del self.delivery_log[150:]
        return stamped

    def resolve_target_tech(self, tech: str, tier: Optional[str]) -> Tuple[str, str]:
        it = self.item_by_tech.get(tech)
        if it is None:
            return tech, tech
        if it.is_weapon and tier and tier in it.tiers:
            return it.tiers[tier], f"{it.display_name} {tier}"
        return tech, it.display_name

    def extract_accounts(self, body: Dict[str, Any]) -> List[str]:
        raw_list = body.get("accounts")
        accounts: List[str] = []
        seen: set[str] = set()
        if isinstance(raw_list, list):
            for x in raw_list:
                s = str(x or "").strip()
                if s and s.lower() not in seen:
                    accounts.append(s)
                    seen.add(s.lower())
        single = str(body.get("account") or "").strip()
        if single and single.lower() not in seen:
            accounts.append(single)
        return accounts


def _make_handler(state: AppState):
    class ItemGiverHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_bytes(self, code: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            if cache.startswith("no-store"):
                self.send_header("Pragma", "no-cache")
                self.send_header("Expires", "0")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, code: int, obj: Any) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(code, body, "application/json; charset=utf-8")

        def _read_json_body(self) -> Optional[Dict[str, Any]]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None
            if length < 0 or length > 262144:
                return None
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else None
            except Exception:
                return None

        def do_GET(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path

            if path == "/" or path == "/index.html":
                state.lifecycle.mark_alive()
                if not UI_HTML_FILE.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"UI not found: {UI_HTML_FILE}"})
                    return
                self._send_bytes(HTTPStatus.OK, UI_HTML_FILE.read_bytes(), "text/html; charset=utf-8")
                return

            if path == "/api/catalog":
                state.lifecycle.mark_alive()
                self._send_json(HTTPStatus.OK, state.catalog_payload)
                return

            if path == "/api/heartbeat":
                state.lifecycle.mark_alive()
                self._send_json(HTTPStatus.OK, {"ok": True, "autoClose": state.lifecycle.auto_close})
                return

            if path == "/api/status":
                qs = urllib.parse.parse_qs(parsed.query)
                req_lang = _norm_lang((qs.get("lang") or ["ru"])[0])
                self._send_json(HTTPStatus.OK, state.host.check_status(lang=req_lang))
                return

            if path == "/api/connection":
                qs = urllib.parse.parse_qs(parsed.query)
                req_lang = _norm_lang((qs.get("lang") or ["ru"])[0])
                payload = state.host.get_settings()
                payload.update(state.host.check_status(lang=req_lang))
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/accounts":
                accounts, source, online = state.host.list_accounts()
                self._send_json(HTTPStatus.OK, {"accounts": accounts, "source": source, "online": online})
                return

            if path == "/api/log":
                with state.log_lock:
                    self._send_json(HTTPStatus.OK, {"log": list(state.delivery_log)})
                return

            if path.startswith("/icon/"):
                self._serve_icon(path[len("/icon/"):])
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def _serve_icon(self, raw_name: str) -> None:
            # Strict path traversal protection (check raw AND unquoted name)
            unquoted = urllib.parse.unquote(raw_name)
            for candidate in (raw_name, unquoted):
                if (
                    not candidate
                    or "/" in candidate
                    or "\\" in candidate
                    or ".." in candidate
                    or "\x00" in candidate
                    or ":" in candidate
                ):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden icon path"})
                    return
            if not _SAFE_ICON_NAME_RE.match(unquoted):
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid icon filename"})
                return
            hit = state.allowed_icons.get(unquoted.lower())
            if hit is None or not hit.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Icon not found"})
                return
            try:
                resolved = hit.resolve()
                if not state.icons_roots_resolved or resolved.parent not in state.icons_roots_resolved:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden icon location"})
                    return
                data = resolved.read_bytes()
            except OSError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Icon unreadable"})
                return
            self._send_bytes(HTTPStatus.OK, data, "image/png", cache="public, max-age=3600")

        def do_POST(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path

            if path == "/api/heartbeat":
                state.lifecycle.mark_alive()
                self._send_json(HTTPStatus.OK, {"ok": True, "autoClose": state.lifecycle.auto_close})
                return

            if path == "/api/shutdown":
                scheduled = state.lifecycle.schedule_shutdown()
                self._send_json(HTTPStatus.OK, {
                    "ok": True,
                    "scheduled": scheduled,
                    "grace": state.lifecycle.shutdown_grace,
                })
                return

            if path == "/api/connection":
                body = self._read_json_body()
                if body is None:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON body"})
                    return
                req_lang = _norm_lang(body.get("lang"))
                ok, msg = state.host.update_settings(
                    mode=str(body.get("mode") or "local"),
                    remote_url=str(body.get("remoteUrl")) if body.get("remoteUrl") is not None else None,
                    remote_token=str(body.get("remoteToken")) if body.get("remoteToken") is not None else None,
                    clear_token=bool(body.get("clearToken")),
                )
                if not ok:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": msg, "message": msg})
                    return
                st = state.host.check_status(lang=req_lang)
                accounts, source, online = state.host.list_accounts()
                payload = state.host.get_settings()
                payload.update(st)
                payload.update({
                    "ok": True,
                    "saveMessage": msg,
                    "accounts": accounts,
                    "accountsSource": source,
                    "accountsOnline": online,
                })
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/give":
                body = self._read_json_body()
                if body is None:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON body"})
                    return
                req_lang = _norm_lang(body.get("lang"))
                is_en = req_lang == "en"
                accounts = state.extract_accounts(body)
                if not accounts:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Select at least one account." if is_en else "Выберите хотя бы один аккаунт."})
                    return
                raw_tech = str(body.get("tech") or "").strip()
                tier = str(body.get("tier") or "").strip().upper() or None
                it_obj = state.item_by_tech.get(raw_tech)
                command_mode = str(body.get("commandMode") or (it_obj.command_mode if it_obj else "inventory_add")).strip()
                try:
                    raw_qty = int(body.get("qty") or (MAX_PLAYER_LEVEL if command_mode == "experience_level" else 1))
                    if command_mode == "experience_level":
                        qty = clamp_level(raw_qty)
                    elif command_mode == "experience_set":
                        qty = max(0, min(2000000000, raw_qty))
                    elif command_mode in ("station_add", "skills_reset"):
                        qty = 1
                    else:
                        qty = max(1, min(2000000000, raw_qty))
                except (ValueError, TypeError):
                    qty = MAX_PLAYER_LEVEL if command_mode == "experience_level" else 1
                if not raw_tech:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Item tech ID is missing." if is_en else "Не указан tech ID предмета."})
                    return
                if raw_tech in BLOCKED_TECH_NAMES:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "This item is not available for granting." if is_en else "Этот предмет недоступен для выдачи."})
                    return
                tech, ru_label = state.resolve_target_tech(raw_tech, tier)
                en_base = (it_obj.en_name or it_obj.display_name or raw_tech) if it_obj else ru_label
                en_label = f"{en_base} {tier}" if (tier and it_obj and it_obj.is_weapon) else en_base
                label = en_label if is_en else ru_label
                is_curr = bool(it_obj and it_obj.category == "Валюты")
                max_stack = int(it_obj.max_stack) if it_obj else 1
                mods = normalize_mods_param(body.get("mods")) if command_mode == "inventory_add" else []
                mods_spec = format_mods_spec(mods)
                results = []
                delivered = 0
                failed = 0
                for acc in accounts:
                    res = state.host.give_item(
                        acc, tech, qty, command_mode=command_mode, mods=mods or None,
                        lang=req_lang, max_stack=max_stack, is_currency=is_curr,
                    )
                    res["name"] = label
                    res["ruName"] = ru_label
                    res["enName"] = en_label
                    res["modCount"] = len(mods)
                    res["tech"] = tech
                    res["tier"] = tier
                    res["qty"] = qty
                    res["mods"] = mods_spec or None
                    if command_mode == "experience_level":
                        res["totalXp"] = level_to_total_xp(qty)
                    results.append(res)
                    state.record_log({
                        "account": acc,
                        "name": format_label_with_mods(label, mods, lang=req_lang),
                        "ruName": ru_label,
                        "enName": en_label,
                        "modCount": len(mods),
                        "tech": tech,
                        "tier": tier,
                        "qty": qty,
                        "mods": mods_spec or None,
                        "totalXp": level_to_total_xp(qty) if command_mode == "experience_level" else None,
                        "commandMode": command_mode,
                        "ok": res["ok"],
                        "message": res["message"],
                        "command": res["command"],
                    })
                    if res["ok"]:
                        delivered += 1
                    else:
                        failed += 1
                sample_cmds = build_grant_commands(
                    accounts[0], tech, qty, command_mode, mods=mods or None,
                    max_stack=max_stack, is_currency=is_curr,
                )
                self._send_json(HTTPStatus.OK, {
                    "ok": delivered > 0 and failed == 0,
                    "all_ok": failed == 0,
                    "delivered": delivered,
                    "failed": failed,
                    "command_sample": "; ".join(sample_cmds),
                    "commands_sample": sample_cmds,
                    "results": results,
                })
                return

            if path == "/api/give-batch":
                body = self._read_json_body()
                if body is None:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON body"})
                    return
                req_lang = _norm_lang(body.get("lang"))
                is_en = req_lang == "en"
                accounts = state.extract_accounts(body)
                if not accounts:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Select at least one account." if is_en else "Выберите хотя бы один аккаунт."})
                    return
                raw_items = body.get("items")
                if not isinstance(raw_items, list) or not raw_items:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Kit is empty." if is_en else "Набор пуст."})
                    return
                results = []
                delivered = 0
                failed = 0
                for acc in accounts:
                    for entry in raw_items:
                        if not isinstance(entry, dict):
                            continue
                        raw_tech = str(entry.get("tech") or "").strip()
                        tier = str(entry.get("tier") or "").strip().upper() or None
                        it_obj = state.item_by_tech.get(raw_tech)
                        command_mode = str(entry.get("commandMode") or (it_obj.command_mode if it_obj else "inventory_add")).strip()
                        try:
                            raw_qty = int(entry.get("qty") or 1)
                            if command_mode in ("station_add", "skills_reset"):
                                qty = 1
                            elif command_mode == "experience_set":
                                qty = max(0, min(2000000000, raw_qty))
                            else:
                                qty = max(1, min(2000000000, raw_qty))
                        except (ValueError, TypeError):
                            qty = 1
                        if not raw_tech or raw_tech in BLOCKED_TECH_NAMES:
                            continue
                        tech, ru_label = state.resolve_target_tech(raw_tech, tier)
                        en_base = (it_obj.en_name or it_obj.display_name or raw_tech) if it_obj else ru_label
                        en_label = f"{en_base} {tier}" if (tier and it_obj and it_obj.is_weapon) else en_base
                        is_curr = bool(it_obj and it_obj.category == "Валюты")
                        max_stack = int(it_obj.max_stack) if it_obj else 1
                        mods = normalize_mods_param(entry.get("mods")) if command_mode == "inventory_add" else []
                        mods_spec = format_mods_spec(mods)
                        res = state.host.give_item(
                            acc, tech, qty, command_mode=command_mode, mods=mods or None,
                            lang=req_lang, max_stack=max_stack, is_currency=is_curr,
                        )
                        base_name = (en_label if is_en else ru_label)
                        display_label = format_label_with_mods(base_name, mods, lang=req_lang)
                        res["name"] = display_label
                        res["ruName"] = ru_label
                        res["enName"] = en_label
                        res["modCount"] = len(mods)
                        res["tech"] = tech
                        res["tier"] = tier
                        res["qty"] = qty
                        res["mods"] = mods_spec or None
                        results.append(res)
                        state.record_log({
                            "account": acc,
                            "name": display_label,
                            "ruName": ru_label,
                            "enName": en_label,
                            "modCount": len(mods),
                            "tech": tech,
                            "tier": tier,
                            "qty": qty,
                            "mods": mods_spec or None,
                            "ok": res["ok"],
                            "message": res["message"],
                            "command": res["command"],
                        })
                        if res["ok"]:
                            delivered += 1
                        else:
                            failed += 1
                self._send_json(HTTPStatus.OK, {
                    "ok": delivered > 0 and failed == 0,
                    "all_ok": failed == 0,
                    "delivered": delivered,
                    "failed": failed,
                    "results": results,
                })
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    return ItemGiverHandler


def _start_server(state: AppState, port: int = DEFAULT_WEB_PORT) -> ThreadingHTTPServer:
    handler = _make_handler(state)
    try:
        return ThreadingHTTPServer((DEFAULT_BIND_HOST, port), handler)
    except OSError:
        return ThreadingHTTPServer((DEFAULT_BIND_HOST, 0), handler)


def _open_app_window(url: str) -> None:
    for exe in EDGE_CANDIDATES:
        if exe.is_file():
            try:
                subprocess.Popen(
                    [str(exe), f"--app={url}", "--window-size=1420,900"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                return
            except OSError:
                pass
    webbrowser.open(url)


def run_self_test() -> int:
    print("=== ARES Item Giver (Web UI) self-test ===")
    state = AppState(auto_close=False)
    errors = 0

    print(f"Gamedata: {GAMEDATA_DIR}")
    print(f"Icons (primary read-only): {ICONS_DIR}")
    print(f"Icons (secondary disk D): {EXTRA_ICONS_DIR}")
    print(f"Host conf: {HOST_CONF_FILE} -> admin-port={state.host.admin_port}, token_file={state.host.token_file}")
    print(f"Total items: {len(state.items)}")
    by_cat_matched: Dict[str, int] = {}
    for entry in state.catalog_payload["items"]:
        if entry.get("icon"):
            c = entry["category"]
            by_cat_matched[c] = by_cat_matched.get(c, 0) + 1
    for cat in CATEGORIES:
        if cat == "Все":
            print(f"  {cat}: {state.counts.get(cat, 0)} (icons {state.catalog_payload['iconsMatched']}/{len(state.items)})")
        else:
            print(f"  {cat}: {state.counts.get(cat, 0)} (icons {by_cat_matched.get(cat, 0)}/{state.counts.get(cat, 0)})")

    weapons = [it for it in state.items if it.category == "Оружие"]
    tiered = [w for w in weapons if len(w.tiers) > 1]
    amp_items = [w for w in weapons if w.is_amplified]
    tier_v_weapons = [w for w in weapons if "V" in w.tiers]
    perk_items = [w for w in weapons if w.perk_labels]
    tier_total = 0
    tier_matched = 0
    tier_exact = 0
    seen_tier_techs: Dict[str, str] = {}
    for w in weapons:
        for tr, tn in w.tiers.items():
            if not tn or tr not in ROMAN_TIERS:
                print(f"  [ERROR] Invalid tier {tr}->{tn} on {w.display_name}")
                errors += 1
            if tr != "V" and tn in seen_tier_techs:
                print(f"  [ERROR] Duplicate tech {tn} on {w.display_name} and {seen_tier_techs[tn]}")
                errors += 1
            if tr != "V":
                seen_tier_techs[tn] = w.display_name
    for w in tiered:
        for tr in ("I", "II", "III", "IV"):
            if tr not in w.tiers:
                continue
            tier_total += 1
            p, is_exact = resolve_item_icon(w, state.icon_index, tr)
            if p is not None:
                tier_matched += 1
            if is_exact:
                tier_exact += 1
    _stem_ru, _mod_ru, loc_meta = load_arc9_translations()
    print(f"arc9_work RU reuse (read-only): {loc_meta}")
    print(f"Weapon tiers I-IV: total={tier_total}, matched={tier_matched}, exact={tier_exact}")
    print(f"Tier V (Amplified): weapons with V={len(tier_v_weapons)} | standalone Amplified cards={len(amp_items)} | with perk chips={len(perk_items)} | perk dictionary={len(PERK_LABELS_RU)}")
    print("Sample RU translations:")
    for sample in [w for w in weapons if "V" in w.tiers][:4]:
        print(f"  [Weapon] {sample.en_name} -> {sample.display_name} | tiers={list(sample.tiers.keys())}")
    for sample in perk_items[:4]:
        print(f"  [Perk V] {sample.en_name} ({sample.tech_name}) -> {sample.display_name} | perks={sample.perk_labels}")
    for cat in ("Моды", "Аугменты", "Патроны", "Расходники"):
        c_hit = next((x for x in state.items if x.category == cat), None)
        if c_hit:
            print(f"  [{cat}] {c_hit.en_name} -> {c_hit.display_name}")
    print(f"Icons indexed: {len(state.icon_index)} | Items with icons: {state.catalog_payload['iconsMatched']} / {len(state.items)}")
    if tier_matched != tier_total:
        print("  [ERROR] Not all weapon tier slots matched an icon")
        errors += 1

    # Verify official level -> total XP mapping (1, 10, 20, 50, 75) and clamping
    expected_xp = {
        1: 5000,
        10: 124000,
        20: 354000,
        50: 1586000,
        75: 2816000,
    }
    print(f"Level XP table source: {LEVEL_XP_SOURCE} (levels={len(LEVEL_TOTAL_XP)})")
    for lvl, exp_xp in expected_xp.items():
        actual_xp = level_to_total_xp(lvl)
        cmd = build_command("raider", "__EXPERIENCE_SET__", lvl, "experience_level")
        expected_cmd = f"experience raider set {exp_xp}"
        if actual_xp != exp_xp or cmd != expected_cmd:
            print(f"  [ERROR] Level {lvl} mismatch: got {actual_xp} ({cmd}), expected {exp_xp} ({expected_cmd})")
            errors += 1
        else:
            print(f"  [XP] Level {lvl} -> {actual_xp} XP | {cmd}")
    if clamp_level(0) != 1 or clamp_level(-5) != 1 or clamp_level(999) != 75:
        print("  [ERROR] Level clamping failed")
        errors += 1
    sp_item = state.item_by_tech.get("__EXPERIENCE_SET__")
    if sp_item is None or sp_item.command_mode != "experience_level":
        print("  [ERROR] __EXPERIENCE_SET__ command_mode is not experience_level")
        errors += 1

    # Smoke-test HTTP server on ephemeral loopback port
    srv = _start_server(state, port=0)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # 1. GET /
        with urllib.request.urlopen(f"{base}/", timeout=3) as r:
            html = r.read().decode("utf-8")
            assert r.status == 200 and "ARES Item Giver" in html
            print(f"HTTP GET / -> 200 OK ({len(html)} chars)")

        # 2. GET /api/catalog
        with urllib.request.urlopen(f"{base}/api/catalog", timeout=3) as r:
            cat_data = json.loads(r.read().decode("utf-8"))
            assert r.status == 200 and cat_data["total"] == len(state.items)
            print(f"HTTP GET /api/catalog -> 200 OK (total={cat_data['total']}, romanTiers={cat_data['romanTiers']})")

        # 3. GET /api/accounts
        with urllib.request.urlopen(f"{base}/api/accounts", timeout=3) as r:
            acc_data = json.loads(r.read().decode("utf-8"))
            assert r.status == 200 and "raider" in acc_data["accounts"] and "raider2" in acc_data["accounts"]
            print(f"HTTP GET /api/accounts -> 200 OK (accounts={acc_data['accounts']}, source={acc_data['source']})")

        # 4. GET /api/status
        with urllib.request.urlopen(f"{base}/api/status", timeout=3) as r:
            st_data = json.loads(r.read().decode("utf-8"))
            assert r.status == 200 and st_data["mode"] == "host_admin_http"
            print(f"HTTP GET /api/status -> 200 OK (online={st_data['online']}, message={st_data['message']})")

        # 5. GET /icon/<valid>.png
        sample_icon = next(iter(state.allowed_icons.values())).name
        with urllib.request.urlopen(f"{base}/icon/{urllib.parse.quote(sample_icon)}", timeout=3) as r:
            png = r.read()
            assert r.status == 200 and png[:8] == b"\x89PNG\r\n\x1a\n"
            print(f"HTTP GET /icon/{sample_icon} -> 200 OK ({len(png)} bytes, valid PNG)")

        # 6. Path traversal rejection (raw socket / urllib)
        for bad_path in ("/icon/../item_giver.py", "/icon/%2e%2e%2fitem_giver.py", "/icon/..\\item_giver.py"):
            try:
                urllib.request.urlopen(f"{base}{bad_path}", timeout=3)
                print(f"  [ERROR] Traversal NOT blocked: {bad_path}")
                errors += 1
            except urllib.error.HTTPError as exc:
                if exc.code not in (400, 403, 404):
                    print(f"  [ERROR] Unexpected status {exc.code} for {bad_path}")
                    errors += 1
                else:
                    print(f"HTTP GET {bad_path} -> {exc.code} blocked OK")

        # 7. POST /api/give multi-account (honest offline/online reporting)
        payload = json.dumps({
            "accounts": ["raider", "raider2"],
            "tech": "DA_Item_AR_01",
            "tier": "I",
            "qty": 1,
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{base}/api/give",
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            g_data = json.loads(r.read().decode("utf-8"))
            assert r.status == 200 and len(g_data["results"]) == 2
            print(f"HTTP POST /api/give (2 accounts) -> 200 OK (all_ok={g_data['all_ok']}, delivered={g_data['delivered']}, failed={g_data['failed']})")
            for res in g_data["results"]:
                print(f"  -> {res['account']}: ok={res['ok']} | {res['message']}")
    except Exception as exc:
        print(f"  [ERROR] Smoke test failed: {exc}")
        errors += 1
    finally:
        srv.shutdown()
        srv.server_close()

    print(f"\nSelf-test complete. Errors: {errors}")
    return 1 if errors else 0


def main() -> int:
    if "--self-test" in sys.argv:
        return run_self_test()

    port = DEFAULT_WEB_PORT
    if "--port" in sys.argv:
        idx = sys.argv.index("--port")
        if idx + 1 < len(sys.argv):
            try:
                port = int(sys.argv[idx + 1])
            except ValueError:
                pass
    no_browser = "--no-browser" in sys.argv
    no_auto_close = "--no-auto-close" in sys.argv

    state = AppState(auto_close=not no_auto_close)
    srv = _start_server(state, port=port)
    state.lifecycle.attach_server(srv)
    state.lifecycle.start_watchdog()
    actual_port = srv.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"

    if not no_browser:
        threading.Timer(0.25, _open_app_window, args=(url,)).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
