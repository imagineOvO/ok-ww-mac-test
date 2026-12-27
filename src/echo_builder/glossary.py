"""Multi-language (en_US / zh_TW / zh_CN) OCR normalization and stat/echo/sonata glossary."""

from __future__ import annotations

import re

from src.echo_builder.models import MainStatId, SubstatId

# Common OCR character substitutions in Simplified/Traditional Chinese & English.
_OCR_CHAR_FIXES = (
    ('傷窖', '傷害'),
    ('伤窖', '伤害'),
    ('校率', '效率'),
    ('暴擊傷窖', '暴擊傷害'),
    ('暴击伤窖', '暴击伤害'),
    ('共鳴校率', '共鳴效率'),
    ('共鸣校率', '共鸣效率'),
    ('凝夜自霜', '凝夜白霜'),
    ('行射', '衍射'),
    ('主属性灭伤害加成', '主属性湮灭伤害加成'),
    ('主屬性滅傷害加成', '主屬性湮滅傷害加成'),
    ('％', '%'),
    ('．', '.'),
    ('＋', '+'),
)

# Canonical English -> (zh_TW, zh_CN, extra aliases...)
SONATA_LOCALIZATION: dict[str, tuple[str, ...]] = {
    'Freezing Frost': ('凝夜白霜', '凝夜白霜'),
    'Molten Rift': ('熔山裂谷', '熔山裂谷'),
    'Void Thunder': ('徹空冥雷', '彻空冥雷'),
    'Sierra Gale': ('嘯谷長風', '啸谷长风'),
    'Celestial Light': ('浮星祛暗', '浮星祛暗'),
    'Havoc Eclipse': ('沉日劫明', '沉日劫明'),
    'Rejuvenating Glow': ('隱世回光', '隐世回光'),
    'Moonlit Clouds': ('輕雲出月', '轻云出月'),
    'Lingering Tunes': ('不絕餘音', '不绝余音'),
    'Frosty Resolve': ('凌冽決斷之心', '凌冽决断之心'),
    'Eternal Radiance': ('此間永駐之光', '此间永驻之光'),
    'Midnight Veil': ('幽夜隱匿之帷', '幽夜隐匿之帷'),
    'Empyrean Anthem': ('高天共奏之曲', '高天共奏之曲'),
    'Tidebreaking Courage': ('無懼浪濤之勇', '无惧浪涛之勇'),
    'Gusts of Welkin': ('流雲逝盡之空', '流云逝尽之空'),
    'Windward Pilgrimage': ('願戴榮光之旅', '愿戴荣光之旅'),
    'Flaming Clawprint': ('奔狼燎原之焰', '奔狼燎原之焰'),
    'Dream of the Lost': ('失序彼岸之夢', '失序彼岸之梦'),
    'Crown of Valor': ('榮鬥鑄鋒之冠', '荣斗铸锋之冠'),
    'Law of Harmony': ('息界同調之律', '息界同调之律'),
    "Flamewing's Shadow": ('焚羽獵魔之影', '焚羽猎魔之影'),
    'Thread of Severed Fate': ('命理崩毀之弦', '命理崩毁之弦'),
    'Pact of Neonlight Leap': ('逆光躍遷之約', '逆光跃迁之约'),
    'Rite of Gilded Revelation': ('流金溯真之式', '流金溯真之式'),
    'Halo of Starry Radiance': ('星構尋輝之環', '星构寻辉之环'),
    'Trailblazing Star': ('長路啟航之星', '长路启航之星'),
    'Chromatic Foam': ('斑駁粉沫之夢', '斑驳粉沫之梦'),
    'Sound of True Name': ('聽喚語音之聲', '听唤语音之声'),
    'Thorns of Ambition': ('野心之棘', '野心之棘'),
    'Heart of Sworn Vigil': ('誓守之心', '誓守之心'),
    'Flower of Tinged Yearning': ('染念之花', '染念之花'),
    'Vow for Tomorrow': ('明日之誓', '明日之誓'),
    'Endless Resonance': ('無盡共鳴', '无尽共鸣'),
    'Reel of Spliced Memories': ('剪接記憶之卷', '剪接记忆之卷'),
    'Echoes of Silence': ('沉寂回響', '沉寂回响'),
    'Radiant Dawn': ('熾光黎明', '炽光黎明'),
    'Gilded Reverie': ('流金幻夢', '流金幻梦'),
    'Ashen Vow': ('灰燼之誓', '灰烬之誓'),
    'Azure Tempest': ('蒼藍風暴', '苍蓝风暴'),
}

# Sets whose echoes come primarily from Nightmare Nests (no dedicated Tacet Suppression).
NIGHTMARE_ONLY_SONATAS: frozenset[str] = frozenset({
    'Dream of the Lost',
    'Crown of Valor',
    'Law of Harmony',
    "Flamewing's Shadow",
    'Thread of Severed Fate',
})

# Canonical English Echo / 4C Boss -> (zh_TW, zh_CN, extra aliases...)
ECHO_LOCALIZATION: dict[str, tuple[str, ...]] = {
    'Jué': ('角', '角', '歲主', '岁主', 'Jue'),
    'Fallacy of No Return': ('無歸的謬誤', '无归的谬误'),
    'Sentry Construct': ('異構武裝', '异构武装', '加爾古耶', '加尔古耶'),
    'Lorelei': ('羅蕾萊', '罗蕾莱', '夜之女皇'),
    'Lioness of Glory': ('榮耀獅像', '荣耀狮像', '亞獅諾索', '亚狮诺索'),
    'Nightmare: Hecate': ('夢魘·赫卡忒', '梦魇·赫卡忒'),
    'Hecate': ('赫卡忒', '赫卡忒'),
    'Fenrico': ('芬萊克', '芬莱克'),
    'Hyvatia': ('海維夏', '海维夏'),
    'Reactor Husk': ('反應爐外殼', '反应炉外壳'),
    'Nameless Explorer': ('無名探索者', '无名探索者'),
    'Bell-Borne Geochelone': ('鳴鐘之龜', '鸣钟之龟'),
    'Dreamless': ('無妄者', '无妄者'),
    'Scar': ('傷痕', '伤痕'),
    'Fleurdelys': ('芙露德莉斯', '芙露德莉斯'),
    'Crownless': ('無冠者', '无冠者'),
    'Impermanence Heron': ('無常凶鷺', '无常凶鹭'),
    'Mourning Aix': ('哀聲鷙', '哀声鸷'),
    'Inferno Rider': ('燎照之騎', '燎照之骑'),
    'Tempest Mephis': ('雲閃之鱗', '云闪之鳞'),
    'Thundering Mephis': ('朔雷之鱗', '朔雷之鳞'),
    'Lampylumen Myriad': ('輝螢軍勢', '辉萤军势'),
    'Feilian Beringal': ('飛廉之猩', '飞廉之猩'),
    'Mech Abomination': ('聚械機偶', '聚械机偶'),
    'Dragon of Dirge': ('歎息古龍', '叹息古龙'),
    'Kelpie': ('海蝕妖馬', '海蚀妖马'),
    'Reminiscence: Fleurdelys': ('回憶·芙露德莉斯', '回忆·芙露德莉斯'),
    'Lady of the Sea': ('海之女', '海之女'),
    'Nightmare: Crownless': ('夢魘·無冠者', '梦魇·无冠者'),
    'Nightmare: Inferno Rider': ('夢魘·燎照之騎', '梦魇·燎照之骑'),
    'Nightmare: Feilian Beringal': ('夢魘·飛廉之猩', '梦魇·飞廉之猩'),
    'Nightmare: Tempest Mephis': ('夢魘·雲閃之鱗', '梦魇·云闪之鳞'),
    'Nightmare: Thundering Mephis': ('夢魘·朔雷之鱗', '梦魇·朔雷之鳞'),
    'Nightmare: Impermanence Heron': ('夢魘·無常凶鷺', '梦魇·无常凶鹭'),
    'Nightmare: Mourning Aix': ('夢魘·哀聲鷙', '梦魇·哀声鸷'),
    'Nightmare: Lampylumen Myriad': ('夢魘·輝螢軍勢', '梦魇·辉萤军势'),
    'Nightmare: Kelpie': ('夢魘·海蝕妖馬', '梦魇·海蚀妖马'),
    'Polemos': ('波勒摩斯', '波勒摩斯'),
    'Formrender': ('塑形者', '塑形者'),
    'Spacetrek Explorer': ('星航探索者', '星航探索者'),
    'Abyssal Gladius': ('深淵之劍', '深渊之剑'),
}

# MainStatId -> (zh_TW, zh_CN)
MAIN_STAT_LOCALIZATION: dict[MainStatId, tuple[str, str]] = {
    MainStatId.CRIT_RATE: ('暴擊率', '暴击率'),
    MainStatId.CRIT_DMG: ('暴擊傷害', '暴击伤害'),
    MainStatId.HEALING_BONUS: ('治療加成', '治疗加成'),
    MainStatId.ATK_PCT: ('攻擊%', '攻击%'),
    MainStatId.HP_PCT: ('生命%', '生命%'),
    MainStatId.DEF_PCT: ('防禦%', '防御%'),
    MainStatId.ENERGY_REGEN: ('共鳴效率', '共鸣效率'),
    MainStatId.AERO_DMG: ('氣動傷害', '气动伤害'),
    MainStatId.GLACIO_DMG: ('冷凝傷害', '冷凝伤害'),
    MainStatId.FUSION_DMG: ('熱熔傷害', '热熔伤害'),
    MainStatId.ELECTRO_DMG: ('導電傷害', '导电伤害'),
    MainStatId.HAVOC_DMG: ('湮滅傷害', '湮灭伤害'),
    MainStatId.SPECTRO_DMG: ('衍射傷害', '衍射伤害'),
}

# SubstatId -> (en_US compact, zh_TW compact, zh_CN compact)
SUBSTAT_SHORT_LOCALIZATION: dict[SubstatId, tuple[str, str, str]] = {
    SubstatId.CRIT_RATE: ('Crit Rate', '暴擊', '暴击'),
    SubstatId.CRIT_DMG: ('Crit DMG', '暴傷', '爆伤'),
    SubstatId.ATK_PCT: ('ATK%', '攻擊%', '攻击%'),
    SubstatId.ATK_FLAT: ('ATK', '攻擊', '攻击'),
    SubstatId.HP_PCT: ('HP%', '生命%', '生命%'),
    SubstatId.HP_FLAT: ('HP', '生命', '生命'),
    SubstatId.DEF_PCT: ('DEF%', '防禦%', '防御%'),
    SubstatId.DEF_FLAT: ('DEF', '防禦', '防御'),
    SubstatId.ENERGY_REGEN: ('ER%', '共鳴效率', '共鸣效率'),
    SubstatId.BASIC_DMG: ('Basic%', '普攻%', '普攻%'),
    SubstatId.HEAVY_DMG: ('Heavy%', '重擊%', '重击%'),
    SubstatId.SKILL_DMG: ('Skill%', '技能%', '技能%'),
    SubstatId.LIBERATION_DMG: ('Lib%', '解放%', '解放%'),
}

_WEEKLY_BOSSES: frozenset[str] = frozenset({
    'Jué',
    'Dreamless',
    'Scar',
    'Hecate',
    'Fleurdelys',
    'Reminiscence: Fleurdelys',
})

_SPECIAL_NIGHTMARE_BOSSES: frozenset[str] = frozenset({
    'Nightmare: Hecate',
    'Nightmare: Crownless',
    'Nightmare: Inferno Rider',
    'Nightmare: Feilian Beringal',
    'Nightmare: Tempest Mephis',
    'Nightmare: Thundering Mephis',
    'Nightmare: Impermanence Heron',
    'Nightmare: Mourning Aix',
    'Nightmare: Lampylumen Myriad',
    'Nightmare: Kelpie',
})


def _clean(text: str) -> str:
    if not text:
        return ''
    out = str(text).strip()
    for bad, good in _OCR_CHAR_FIXES:
        out = out.replace(bad, good)
    return out


def _compact(text: str) -> str:
    cleaned = _clean(text).lower()
    return re.sub(r'[\s·•:：,，.。\'’"“”\-_/()（）\[\]【】]+', '', cleaned)


def _levenshtein_1_or_less(a: str, b: str) -> bool:
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1 or min(la, lb) < 2:
        return False
    if la == lb:
        return sum(1 for x, y in zip(a, b) if x != y) <= 1
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    i = j = diffs = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
    return True


def _is_percent(raw_text: str, value_text: str) -> bool:
    return '%' in _clean(value_text) or '%' in _clean(raw_text) or '百分比' in raw_text


def main_stat_display_name(stat: MainStatId, locale: str = 'en_US') -> str:
    loc = str(locale or '').lower()
    zh = MAIN_STAT_LOCALIZATION.get(stat)
    if zh:
        if 'tw' in loc or 'hk' in loc or 'hant' in loc:
            return zh[0]
        if 'cn' in loc or 'zh' in loc:
            return zh[1]
    return stat.value


def substat_display_name(stat: SubstatId, locale: str = 'en_US') -> str:
    loc = str(locale or '').lower()
    labels = SUBSTAT_SHORT_LOCALIZATION.get(stat)
    if labels:
        if 'tw' in loc or 'hk' in loc or 'hant' in loc:
            return labels[1]
        if 'cn' in loc or 'zh' in loc:
            return labels[2]
        return labels[0]
    return stat.value


def normalize_substat(raw_text: str, value_text: str = '') -> SubstatId | None:
    """Normalize an OCR substat label into a canonical SubstatId."""
    text = _clean(raw_text)
    if not text:
        return None
    low = text.lower()
    pct = _is_percent(text, value_text)

    if any(k in text for k in ('暴擊傷害', '暴击伤害', '爆傷', '爆伤')) or (
        'crit' in low and ('dmg' in low or 'damage' in low or 'cd' == low.strip())
    ):
        return SubstatId.CRIT_DMG
    if any(k in text for k in ('暴擊', '暴击')) or (
        'crit' in low and ('rate' in low or 'cr' == low.strip())
    ):
        return SubstatId.CRIT_RATE
    if any(k in text for k in ('共鳴效率', '共鸣效率', '效率')) or (
        'energy' in low and 'regen' in low
    ) or low.strip() in ('er', 'er%'):
        return SubstatId.ENERGY_REGEN
    if any(k in text for k in ('普攻', '普通攻擊', '普通攻击')) or 'basic' in low:
        return SubstatId.BASIC_DMG
    if any(k in text for k in ('重擊', '重击')) or 'heavy' in low:
        return SubstatId.HEAVY_DMG
    if any(k in text for k in ('共鳴解放', '共鸣解放', '解放')) or 'liberation' in low:
        return SubstatId.LIBERATION_DMG
    if any(k in text for k in ('共鳴技能', '共鸣技能', '技能')) or 'skill' in low:
        return SubstatId.SKILL_DMG
    if any(k in text for k in ('攻擊', '攻击')) or re.search(r'\batk\b|\battack\b', low):
        return SubstatId.ATK_PCT if pct else SubstatId.ATK_FLAT
    if any(k in text for k in ('生命',)) or re.search(r'\bhp\b', low):
        return SubstatId.HP_PCT if pct else SubstatId.HP_FLAT
    if any(k in text for k in ('防禦', '防御')) or re.search(r'\bdef\b|\bdefense\b', low):
        return SubstatId.DEF_PCT if pct else SubstatId.DEF_FLAT
    return None


def normalize_main_stat(raw_text: str, value_text: str = '') -> MainStatId | None:
    """Normalize an OCR main-stat label into a canonical MainStatId."""
    _ = value_text
    text = _clean(raw_text)
    if not text:
        return None
    text = re.sub(r'^(主屬性|主属性|Main\s*Stat[:：]?\s*)', '', text, flags=re.IGNORECASE).strip()
    low = text.lower()

    if any(k in text for k in ('暴擊傷害', '暴击伤害', '爆傷', '爆伤')) or (
        'crit' in low and ('dmg' in low or 'damage' in low)
    ):
        return MainStatId.CRIT_DMG
    if any(k in text for k in ('暴擊', '暴击')) or ('crit' in low and 'rate' in low):
        return MainStatId.CRIT_RATE
    if any(k in text for k in ('治療', '治疗')) or 'healing' in low:
        return MainStatId.HEALING_BONUS
    if any(k in text for k in ('共鳴效率', '共鸣效率', '效率')) or (
        'energy' in low and 'regen' in low
    ) or low.strip() in ('er', 'er%'):
        return MainStatId.ENERGY_REGEN
    if any(k in text for k in ('氣動', '气动')) or 'aero' in low:
        return MainStatId.AERO_DMG
    if any(k in text for k in ('冷凝',)) or 'glacio' in low:
        return MainStatId.GLACIO_DMG
    if any(k in text for k in ('熱熔', '热熔')) or 'fusion' in low:
        return MainStatId.FUSION_DMG
    if any(k in text for k in ('導電', '导电')) or 'electro' in low:
        return MainStatId.ELECTRO_DMG
    if any(k in text for k in ('湮滅', '湮灭')) or 'havoc' in low:
        return MainStatId.HAVOC_DMG
    if any(k in text for k in ('衍射',)) or 'spectro' in low:
        return MainStatId.SPECTRO_DMG
    if any(k in text for k in ('攻擊', '攻击')) or re.search(r'\batk\b|\battack\b', low):
        return MainStatId.ATK_PCT
    if any(k in text for k in ('生命',)) or re.search(r'\bhp\b', low):
        return MainStatId.HP_PCT
    if any(k in text for k in ('防禦', '防御')) or re.search(r'\bdef\b|\bdefense\b', low):
        return MainStatId.DEF_PCT
    return None


def _match_from_table(raw_text: str, table: dict[str, tuple[str, ...]]) -> str | None:
    target = _compact(raw_text)
    if not target:
        return None
    for canonical, aliases in table.items():
        if target == _compact(canonical):
            return canonical
        for alias in aliases:
            if target == _compact(alias):
                return canonical
    ordered = sorted(table.items(), key=lambda kv: len(_compact(kv[0])), reverse=True)
    for canonical, aliases in ordered:
        for candidate in (canonical, *aliases):
            comp = _compact(candidate)
            if len(comp) >= 2 and comp in target:
                return canonical
    for canonical, aliases in ordered:
        for candidate in (canonical, *aliases):
            comp = _compact(candidate)
            if _levenshtein_1_or_less(target, comp):
                return canonical
    return None


def match_sonata_name(raw_text: str) -> str | None:
    return _match_from_table(raw_text, SONATA_LOCALIZATION)


def match_echo_name(raw_text: str) -> str | None:
    return _match_from_table(raw_text, ECHO_LOCALIZATION)


def localized_variants(canonical_en: str) -> tuple[str, ...]:
    """Return deduplicated (en, zh_TW, zh_CN, aliases...) variants for a known name."""
    seen: list[str] = []
    for table in (SONATA_LOCALIZATION, ECHO_LOCALIZATION):
        if canonical_en in table:
            for item in (canonical_en, *table[canonical_en]):
                if item and item not in seen:
                    seen.append(item)
            return tuple(seen)
    return (canonical_en,)


def boss_f2_category(boss_en_name: str) -> str:
    """Return the F2 Guidebook tab category for a 4C Main Echo / Boss."""
    canonical = match_echo_name(boss_en_name) or boss_en_name.strip()
    if canonical in _WEEKLY_BOSSES:
        return 'Weekly Challenge'
    if canonical in _SPECIAL_NIGHTMARE_BOSSES or canonical.lower().startswith('nightmare:'):
        return 'Special Nightmare'
    return 'Boss Challenge'


def is_nightmare_only_sonata(sonata_en_name: str) -> bool:
    canonical = match_sonata_name(sonata_en_name) or sonata_en_name.strip()
    return canonical in NIGHTMARE_ONLY_SONATAS


def sonata_tacet_aliases(sonata_en_name: str) -> tuple[str, ...]:
    """Return localized keywords used to OCR-match a Sonata set's Tacet Suppression."""
    canonical = match_sonata_name(sonata_en_name) or sonata_en_name.strip()
    if canonical in NIGHTMARE_ONLY_SONATAS:
        return ()
    return localized_variants(canonical)


def sonata_nightmare_aliases(sonata_en_name: str) -> tuple[str, ...]:
    """Return localized keywords used to OCR-match a Sonata set's Nightmare Nest."""
    canonical = match_sonata_name(sonata_en_name) or sonata_en_name.strip()
    return localized_variants(canonical)
