# -*- coding: utf-8 -*-
"""
Optional Russian localization loader + weapon variant perk translator.
Looks for optional local JSON translation files in ./loc/ if present:
  loc/item_slug_map.json
  loc/atts_audit.json
Falls back cleanly to the built-in dictionaries when those files are absent.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Tuple

ARC9_GAME_DATA = Path(__file__).resolve().parent / "loc"
SLUG_MAP_FILE = ARC9_GAME_DATA / "item_slug_map.json"
ATTS_AUDIT_FILE = ARC9_GAME_DATA / "atts_audit.json"

# Exact Russian perk labels for all 22 Amplified/Ascended weapon variant tokens in gamedata-fresh
PERK_LABELS_RU: Dict[str, str] = {
    "AntiShield": "Антищит",
    "AntiWeakPoint": "По уязвимым местам",
    "BiggerMag": "Увеличенный магазин",
    "Burst": "Очередями",
    "Carbine": "Карабин",
    "ChargedBurst": "Заряженная очередь",
    "DrumMag": "Барабанный магазин",
    "FullAuto": "Полный автомат",
    "HighVelocity": "Высокая скорость",
    "IncendiaryRounds": "Зажигательные патроны",
    "IncreasedBurst": "Усиленная очередь",
    "MagReload": "Перезарядка магазином",
    "MoreReload": "Быстрая перезарядка",
    "ProjectileSplitter": "Разделение снаряда",
    "RampingDamage": "Нарастающий урон",
    "Scoped": "С прицелом",
    "SemiAuto": "Полуавтомат",
    "SlugRounds": "Пули (Слаг)",
    "SprintShooting": "Стрельба на бегу",
    "StraightBolt": "Прямой затвор",
    "TrackerRounds": "Трассирующие метки",
    "XRounds": "Особые патроны (X)",
}

# Fallback Russian translations for items not present in arc9_work JSONs
EXACT_EN_TO_RU: Dict[str, str] = {
    # Ammo
    "Energy Clip": "Энергопатроны",
    "Heavy Ammo": "Тяжёлые патроны",
    "Launcher Ammo": "Патроны для гранатомёта",
    "Light Ammo": "Лёгкие патроны",
    "Medium Ammo": "Средние патроны",
    "Shotgun Ammo": "Патроны для дробовика",
    # Augments
    "Combat Mk. 1": "Боевой Mk. 1",
    "Combat Mk. 2": "Боевой Mk. 2",
    "Combat Mk. 3 (Aggressive)": "Боевой Mk. 3 (Агрессия)",
    "Combat Mk. 3 (Flanking)": "Боевой Mk. 3 (Фланговый)",
    "Free Loadout Augment": "Бесплатный аугмент снаряжения",
    "Looting Mk. 1": "Лут Mk. 1",
    "Looting Mk. 2": "Лут Mk. 2",
    "Looting Mk. 3 (Cautious)": "Лут Mk. 3 (Осторожный)",
    "Looting Mk. 3 (Survivor)": "Лут Mk. 3 (Выживший)",
    "Looting Mk. 3 (Safekeeper)": "Лут Mk. 3 (Хранитель)",
    "Tactical Mk. 1": "Тактический Mk. 1",
    "Tactical Mk. 2": "Тактический Mk. 2",
    "Tactical Mk. 3 (Defensive)": "Тактический Mk. 3 (Защита)",
    "Tactical Mk. 3 (Healing)": "Тактический Mk. 3 (Лечение)",
    "Tactical Mk. 3 (Smoke)": "Тактический Mk. 3 (Дым)",
    "Tactical Mk. 3 (Revival)": "Тактический Mk. 3 (Возрождение)",
    # Mods fallback (also loaded from atts_audit.json)
    "Deprecated Anvil Splitter": "Разделитель «Наковальни» (устар.)",
    "Anvil Splitter": "Разделитель «Наковальни»",
    "Kinetic Converter": "Кинетический преобразователь",
    "Lightweight Stock": "Лёгкий приклад",
    "Padded Stock": "Мягкий приклад",
    "Horizontal Grip": "Горизонтальная рукоятка",
    "Shotgun Silencer": "Глушитель дробовика",
    # Shields & Currency
    "Light Shield": "Лёгкий щит",
    "Medium Shield": "Средний щит",
    "Heavy Shield": "Тяжёлый щит",
    "Coins": "Монеты",
    "Raider Coins": "Монеты рейдера",
    "Cred": "Кредиты",
    "Assorted Seeds": "Ассорти семян",
    # Weapons extra / melee
    "Raider Tool": "Инструмент рейдера",
    "Rascal": "Новичок",
    "Junior": "Новичок",
    "Aphelion": "Афелий",
    "Anvil": "Наковальня",
    "Arpeggio": "Арпеджио",
    "Bantam": "Задира",
    "Bettina": "Беттина",
    "Bobcat": "Рысь",
    "Burletta": "Бурлетта",
    "Canto": "Канто",
    "Dolabra": "Долабра",
    "Equalizer": "Уравнитель",
    "Ferro": "Ферро",
    "Hairpin": "Заколка",
    "Hullcracker": "Взломщик корпусов",
    "Il Toro": "Эль-Торо",
    "Jupiter": "Юпитер",
    "Kettle": "Чайник",
    "Osprey": "Ястреб",
    "Rattler": "Трещётка",
    "Renegade": "Бунтарь",
    "Stiletto": "Шпилька",
    "Stitcher": "Сшиватель",
    "Tempest": "Буря",
    "Torrente": "Торренте",
    "Venator": "Охотник",
    "Vulcano": "Вулкан",
    # Consumables / Throwables common
    "Bandage": "Бинт",
    "Herbal Bandage": "Травяной бинт",
    "Sterilized Bandage": "Стерильный бинт",
    "Vita Shot": "Витаминная сыворотка",
    "Vita Spray": "Витаминный спрей",
    "Adrenaline Shot": "Инъекция адреналина",
    "Shield Recharger": "Импульсная перезарядка щита",
    "Surge Shield Recharger": "Устройство для перезар. щита",
    "Defibrillator": "Дефибриллятор",
    "Barricade Kit": "Баррикадный набор",
    "Door Blocker": "Блокиратор двери",
    "Zipline": "Зиплайн",
    "Snap Hook": "Спусковое устройство",
    "Grappling Hook": "Крюк-кошка",
    "Heavy Fuze Grenade": "Осколочная граната",
    "Light Impact Grenade": "Ударная граната",
    "Smoke Grenade": "Дымовая граната",
    "Li'l Smoke Grenade": "Малая дымовая граната",
    "Blaze Grenade": "Зажигательная граната",
    "Showstopper": "Оглушающая граната",
    "Wolfpack": "Самонаводящаяся граната",
    "Lure Grenade": "Приманка",
    "Jolt Mine": "Импульсная мина",
    "Gas Mine": "Газовая мина",
    "Pulse Mine": "Импульсная мина",
    "Deadline": "Таймерная мина",
    "Noisemaker": "Звуковая ловушка",
    "Snowball": "Снежок",
}

# Token-level Russian translation for mods/salvage/generic names
_WORD_MAP_RU: Dict[str, str] = {
    "extended": "удлинённый",
    "light": "лёгкий",
    "medium": "средний",
    "heavy": "тяжёлый",
    "mag": "магазин",
    "shotgun": "дробовика",
    "muzzle": "дульный",
    "brake": "тормоз",
    "compensator": "компенсатор",
    "barrel": "ствол",
    "silencer": "глушитель",
    "choke": "чок",
    "stock": "приклад",
    "stable": "стабильный",
    "lightweight": "лёгкий",
    "padded": "мягкий",
    "angled": "угловая",
    "vertical": "вертикальная",
    "horizontal": "горизонтальная",
    "grip": "рукоятка",
    "shield": "щит",
    "grenade": "граната",
    "smoke": "дымовая",
    "mine": "мина",
    "trap": "ловушка",
    "blueprint": "чертёж",
    "recipe": "рецепт",
    "key": "ключ",
    "keycard": "ключ-карта",
    "card": "карта",
    "wire": "провод",
    "wires": "провода",
    "metal": "металл",
    "parts": "детали",
    "component": "компонент",
    "components": "компоненты",
    "alloy": "сплав",
    "battery": "батарея",
    "capacitor": "конденсатор",
    "circuit": "плата",
    "chip": "чип",
    "module": "модуль",
    "processor": "процессор",
    "sensor": "сенсор",
    "core": "ядро",
    "cell": "ячейка",
    "cable": "кабель",
    "plastic": "пластик",
    "rubber": "резина",
    "fabric": "ткань",
    "chemicals": "химикаты",
    "fuel": "топливо",
    "oil": "масло",
    "spring": "пружина",
    "steel": "сталь",
    "titanium": "титан",
    "copper": "медь",
    "glass": "стекло",
    "tool": "инструмент",
    "tools": "инструменты",
    "kit": "набор",
    "pack": "пакет",
    "crate": "ящик",
    "box": "коробка",
    "can": "банка",
    "bottle": "бутылка",
    "photo": "фото",
    "watch": "часы",
    "camera": "камера",
    "radio": "радио",
    "lamp": "лампа",
    "filter": "фильтр",
    "gear": "шестерня",
    "screw": "винт",
    "bolt": "болт",
    "tape": "лента",
    "duct": "армированная",
    "power": "питания",
    "driver": "драйвер",
    "burner": "горелка",
    "frame": "корпус",
    "casing": "гильза",
    "coil": "катушка",
    "tube": "трубка",
    "pipe": "труба",
    "ring": "кольцо",
    "plate": "пластина",
    "lens": "линза",
    "beacon": "маяк",
    "flare": "фальшфейер",
    "arc": "ARC",
    "raider": "рейдера",
    "advanced": "улучшенный",
    "damaged": "повреждённый",
    "broken": "сломанный",
    "rusted": "ржавый",
    "empty": "пустой",
    "full": "полный",
    "industrial": "промышленный",
    "electrical": "электрический",
    "mechanical": "механический",
    "electronic": "электронный",
    "explosive": "взрывной",
    "incendiary": "зажигательный",
    "magnetic": "магнитный",
    "voltage": "напряжения",
    "high": "высокий",
    "low": "низкий",
    "small": "малый",
    "large": "большой",
    "mini": "мини",
    "micro": "микро",
    "simple": "простой",
    "basic": "базовый",
    "rare": "редкий",
    "epic": "эпический",
    "crude": "грубый",
    "refined": "очищенный",
    "synthetic": "синтетический",
    "portable": "портативный",
    "medical": "медицинский",
    "military": "военный",
    "old": "старый",
    "new": "новый",
    "antique": "антикварный",
    "vintage": "винтажный",
    "silver": "серебряный",
    "gold": "золотой",
    "golden": "золотой",
    "blue": "синий",
    "red": "красный",
    "green": "зелёный",
    "yellow": "жёлтый",
    "white": "белый",
    "black": "чёрный",
    "glowstick": "светящаяся палочка",
    "spray": "спрей",
    "food": "еда",
    "water": "вода",
    "drink": "напиток",
    "seed": "семя",
    "seeds": "семена",
    "fruit": "фрукт",
    "mushroom": "гриб",
    "root": "корень",
    "leaf": "лист",
    "flower": "цветок",
    "weapon": "оружие",
    "ammo": "патроны",
    "gun": "пушка",
    "rifle": "винтовка",
    "pistol": "пистолет",
    "motor": "мотор",
    "fan": "вентилятор",
    "pump": "насос",
    "valve": "клапан",
    "tank": "бак",
    "rod": "стержень",
    "bar": "пруток",
    "sheet": "лист",
    "scrap": "лом",
    "trash": "хлам",
    "junk": "мусор",
    "salvage": "утиль",
    "probe": "зонд",
    "relay": "реле",
    "router": "роутер",
    "switch": "переключатель",
    "cable": "кабель",
    "hose": "шланг",
    "strap": "ремень",
    "rope": "верёвка",
    "bag": "сумка",
    "pouch": "подсумок",
    "mask": "маска",
    "helmet": "шлем",
    "glove": "перчатка",
    "gloves": "перчатки",
    "boot": "ботинок",
    "boots": "ботинки",
    "vest": "жилет",
    "armor": "броня",
    "book": "книга",
    "manual": "руководство",
    "journal": "журнал",
    "note": "записка",
    "letter": "письмо",
    "poster": "плакат",
    "toy": "игрушка",
    "doll": "кукла",
    "mug": "кружка",
    "cup": "чашка",
    "plate": "тарелка",
    "pot": "котелок",
    "pan": "сковорода",
    "spoon": "ложка",
    "knife": "нож",
    "hammer": "молоток",
    "wrench": "гаечный ключ",
    "pliers": "плоскогубцы",
    "screwdriver": "отвёртка",
    "drill": "дрель",
    "saw": "пила",
    "axe": "топор",
    "battery": "аккумулятор",
    "flashlight": "фонарь",
    "binoculars": "бинокль",
    "compass": "компас",
    "clock": "часы",
    "alarm": "сигнализация",
    "bell": "колокол",
    "horn": "горн",
    "whistle": "свисток",
    "recorder": "диктофон",
    "speaker": "динамик",
    "microphone": "микрофон",
    "antenna": "антенна",
    "satellite": "спутник",
    "scanner": "сканер",
    "detector": "детектор",
    "tracker": "трекер",
    "charger": "зарядка",
    "adapter": "адаптер",
    "converter": "преобразователь",
    "transformer": "трансформатор",
    "generator": "генератор",
    "burner": "горелка",
    "heater": "обогреватель",
    "cooler": "кулер",
    "engine": "двигатель",
    "thruster": "ускоритель",
    "rocket": "ракета",
    "missile": "ракета",
    "bomb": "бомба",
    "charge": "заряд",
    "detonator": "детонатор",
    "fuse": "предохранитель",
    "timer": "таймер",
    "remote": "пульт",
    "laser": "лазерный",
    "thermal": "термальный",
    "shock": "шоковый",
    "electric": "электрический",
    "toxic": "токсичный",
    "acid": "кислотный",
    "cryo": "крио",
    "gas": "газовый",
    "fire": "огненный",
    "flame": "пламя",
    "flare": "ракета",
    "flash": "светошумовая",
    "stun": "оглушающая",
    "frag": "осколочная",
    "impact": "ударная",
    "sticky": "липкая",
    "cluster": "кассетная",
    "homing": "самонаводящаяся",
    "decoy": "приманка",
    "lure": "приманка",
    "healing": "лечебный",
    "bandage": "бинт",
    "medkit": "аптечка",
    "syringe": "шприц",
    "pill": "таблетка",
    "pills": "таблетки",
    "serum": "сыворотка",
    "tonic": "тоник",
    "adrenaline": "адреналин",
    "stamina": "выносливость",
    "energy": "энергия",
    "ammo": "патроны",
}

_TECH_PREFIX_RE = re.compile(r"^DA_(?:Item|Redirector)_", re.IGNORECASE)
_TRAILING_TIER_RE = re.compile(r"_T[0-3]$", re.IGNORECASE)
_ROMAN_END_RE = re.compile(r"\s+(I|II|III|IV|V)$")


def load_arc9_translations() -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str]]:
    """Load Russian names read-only from arc9_work JSONs.

    Returns (stem_to_ru, en_mod_to_ru, source_info).
    """
    stem_to_ru: Dict[str, str] = {}
    mod_to_ru: Dict[str, str] = {}
    meta: Dict[str, str] = {}

    if SLUG_MAP_FILE.is_file():
        try:
            raw = json.loads(SLUG_MAP_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                count = 0
                for _slug, val in raw.items():
                    if isinstance(val, list) and len(val) >= 3 and val[0] and val[2]:
                        stem_to_ru[str(val[0]).lower()] = str(val[2]).strip()
                        count += 1
                meta["item_slug_map"] = f"{count} entries"
        except Exception as exc:
            meta["item_slug_map"] = f"error: {exc}"

    if ATTS_AUDIT_FILE.is_file():
        try:
            raw = json.loads(ATTS_AUDIT_FILE.read_text(encoding="utf-8"))
            atts = raw.get("atts") if isinstance(raw, dict) else {}
            count = 0
            for att_key, info in (atts or {}).items():
                if not isinstance(info, dict):
                    continue
                pn = str(info.get("PrintName") or "").strip().strip('"')
                if not pn or "tier_" in att_key:
                    continue
                # Map arc_raiders_extended_light_mag_1 -> "extended light mag i"
                short = att_key.replace("arc_raiders_", "").replace("_", " ").strip().lower()
                short = re.sub(r"\s+1$", " i", short)
                short = re.sub(r"\s+2$", " ii", short)
                short = re.sub(r"\s+3$", " iii", short)
                mod_to_ru[short] = pn
                count += 1
            meta["atts_audit"] = f"{count} attachment names"
        except Exception as exc:
            meta["atts_audit"] = f"error: {exc}"

    return stem_to_ru, mod_to_ru, meta


def extract_perk_tokens(tech_name: str) -> List[str]:
    """Extract Amplified/Ascended modifier tokens from a weapon tech name."""
    t = (tech_name or "").strip()
    m = re.match(r"^DA_Item_.*?_01_(.+)$", t)
    if not m:
        return []
    suffix = m.group(1)
    out = []
    for tok in suffix.split("_"):
        if tok == "Ascended":
            continue
        if tok in PERK_LABELS_RU:
            out.append(tok)
    return out


def perk_labels_ru(tokens: List[str]) -> List[str]:
    return [PERK_LABELS_RU.get(t, t) for t in tokens]


def translate_name_ru(
    en_name: str,
    tech_name: str,
    stem_to_ru: Dict[str, str],
    mod_to_ru: Dict[str, str],
    is_amplified: bool = False,
) -> str:
    """Return best Russian display name reusing arc9_work first, then exact/word dictionaries."""
    en = (en_name or "").strip()
    t = (tech_name or "").strip()

    # 1. Weapon/item stem match from arc9_work/game_data/item_slug_map.json
    stem = _TRAILING_TIER_RE.sub("", _TECH_PREFIX_RE.sub("", t))
    base_stem = re.sub(r"_Ascended$", "", stem, flags=re.IGNORECASE)
    # Strip trailing perk tokens for Amplified variants
    if is_amplified:
        m = re.match(r"^([A-Za-z0-9]+(?:_[A-Za-z0-9]+)*?_01)(?:_.*)?$", base_stem)
        if m:
            base_stem = m.group(1)
    hit = stem_to_ru.get(base_stem.lower())
    if hit:
        return f"Усиленный: {hit}" if is_amplified else hit

    # 2. Amplified English prefix handling
    if is_amplified and en.lower().startswith("amplified "):
        base_en = en[len("amplified "):].strip()
        base_ru = EXACT_EN_TO_RU.get(base_en)
        if base_ru:
            return f"Усиленный: {base_ru}"
        return f"Усиленный: {base_en}"

    # 3. Attachment Russian names from arc9_work/game_data/atts_audit.json
    if en.lower() in mod_to_ru:
        return mod_to_ru[en.lower()]

    # 4. Exact English -> Russian dictionary
    if en in EXACT_EN_TO_RU:
        return EXACT_EN_TO_RU[en]

    # 5. Token-by-token translation for salvage/misc if every word is known or mostly known
    if en and not en.startswith("DA_"):
        roman_suffix = ""
        m = _ROMAN_END_RE.search(en)
        core = en
        if m:
            roman_suffix = " " + m.group(1)
            core = en[:m.start()].strip()
        words = re.findall(r"[A-Za-z]+|[^A-Za-z]+", core)
        translated_parts = []
        hits = 0
        alpha_words = 0
        for w in words:
            if w.isalpha():
                alpha_words += 1
                lw = w.lower()
                if lw in _WORD_MAP_RU:
                    translated_parts.append(_WORD_MAP_RU[lw])
                    hits += 1
                else:
                    translated_parts.append(w)
            else:
                translated_parts.append(w)
        if alpha_words > 0 and hits == alpha_words:
            res = "".join(translated_parts).strip()
            if res:
                return res[0].upper() + res[1:] + roman_suffix
        if alpha_words >= 2 and hits >= alpha_words - 1 and hits > 0:
            res = "".join(translated_parts).strip()
            if res:
                return res[0].upper() + res[1:] + roman_suffix

    return en or t
