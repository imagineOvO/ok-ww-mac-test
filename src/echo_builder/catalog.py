"""Offline Sonata catalog mapping bundled icons, localized labels, and 4C bosses."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.echo_builder.glossary import (
    ECHO_LOCALIZATION,
    NIGHTMARE_ONLY_SONATAS,
    SONATA_LOCALIZATION,
)
from src.echo_builder.models import (
    MainStatId,
    default_main_stat_for_cost,
    valid_main_stats_for_cost,
)

_ICON_DIR = Path(__file__).resolve().parents[2] / 'icons' / 'sonata'


@dataclass(frozen=True)
class SonataInfo:
    canonical_en: str
    zh_tw: str
    zh_cn: str
    icon_file: str
    is_3pc: bool
    nightmare_only: bool
    bosses_4c: tuple[str, ...]


# Ordered cleanly from core 1.0 sets through 2.x/3.x sets.
_SONATA_SPECS: tuple[tuple[str, str, bool, tuple[str, ...]], ...] = (
    ('Freezing Frost', 'freezing-frost.png', False, ('Lampylumen Myriad', 'Bell-Borne Geochelone')),
    ('Molten Rift', 'molten-rift.png', False, ('Inferno Rider', 'Nightmare: Inferno Rider')),
    ('Void Thunder', 'void-thunder.png', False, ('Tempest Mephis', 'Thundering Mephis', 'Nightmare: Tempest Mephis', 'Nightmare: Thundering Mephis')),
    ('Sierra Gale', 'sierra-gale.png', False, ('Feilian Beringal', 'Nightmare: Feilian Beringal')),
    ('Celestial Light', 'celestial-light.png', False, ('Jué', 'Mourning Aix', 'Nightmare: Mourning Aix')),
    ('Havoc Eclipse', 'havoc-eclipse.png', False, ('Dreamless', 'Crownless', 'Nightmare: Crownless')),
    ('Rejuvenating Glow', 'rejuvenating-glow.png', False, ('Fallacy of No Return', 'Bell-Borne Geochelone')),
    ('Moonlit Clouds', 'moonlit-clouds.png', False, ('Impermanence Heron', 'Nightmare: Impermanence Heron', 'Bell-Borne Geochelone')),
    ('Lingering Tunes', 'lingering-tunes.png', False, ('Mech Abomination',)),
    ('Frosty Resolve', 'frosty-resolve.png', False, ('Sentry Construct',)),
    ('Eternal Radiance', 'eternal-radiance.png', False, ('Nightmare: Mourning Aix',)),
    ('Midnight Veil', 'midnight-veil.png', False, ('Lorelei', 'Nightmare: Impermanence Heron')),
    ('Empyrean Anthem', 'empyrean-anthem.png', False, ('Hecate', 'Nightmare: Hecate')),
    ('Tidebreaking Courage', 'tidebreaking-courage.png', False, ('Dragon of Dirge',)),
    ('Gusts of Welkin', 'gusts-of-welkin.png', False, ('Reminiscence: Fleurdelys', 'Fleurdelys')),
    ('Windward Pilgrimage', 'windward-pilgrimage.png', False, ('Fleurdelys', 'Nightmare: Kelpie', 'Kelpie')),
    ('Flaming Clawprint', 'flaming-clawprint.png', False, ('Lioness of Glory', 'Nightmare: Inferno Rider')),
    ('Dream of the Lost', 'dream-of-the-lost.png', True, ('Nightmare: Hecate', 'Fenrico')),
    ('Crown of Valor', 'crown-of-valor.png', True, ('Lady of the Sea', 'Lioness of Glory')),
    ('Law of Harmony', 'law-of-harmony.png', True, ('Fenrico',)),
    ("Flamewing's Shadow", 'flamewings-shadow.png', True, ('Lioness of Glory',)),
    ('Thread of Severed Fate', 'thread-of-severed-fate.png', True, ('Scar', 'Hecate')),
    ('Pact of Neonlight Leap', 'pact-of-neonlight-leap.png', False, ('Hyvatia',)),
    ('Rite of Gilded Revelation', 'rite-of-gilded-revelation.png', False, ('Hyvatia',)),
    ('Halo of Starry Radiance', 'halo-of-starry-radiance.png', False, ('Reactor Husk',)),
    ('Trailblazing Star', 'trailblazing-star.png', False, ('Reactor Husk',)),
    ('Chromatic Foam', 'chromatic-foam.png', False, ('Nameless Explorer',)),
    ('Sound of True Name', 'sound-of-true-name.png', False, ('Spacetrek Explorer',)),
    ('Thorns of Ambition', 'thorns-of-ambition.png', False, ('Polemos',)),
    ('Heart of Sworn Vigil', 'heart-of-sworn-vigil.png', False, ('Formrender',)),
    ('Flower of Tinged Yearning', 'flower-of-tinged-yearning.png', False, ('Abyssal Gladius',)),
    ('Vow for Tomorrow', 'vow-for-tomorrow.png', False, ('Nameless Explorer',)),
    ('Endless Resonance', 'endless-resonance.png', False, ('Mech Abomination',)),
    ('Reel of Spliced Memories', 'reel-of-spliced-memories.png', False, ('Hecate',)),
    ('Echoes of Silence', 'echoes-of-silence.svg', False, ('Dreamless',)),
    ('Radiant Dawn', 'radiant-dawn.svg', False, ('Jué',)),
    ('Gilded Reverie', 'gilded-reverie.svg', False, ('Sentry Construct',)),
    ('Ashen Vow', 'ashen-vow.svg', False, ('Inferno Rider',)),
    ('Azure Tempest', 'azure-tempest.svg', False, ('Tempest Mephis',)),
)


def _build_catalog() -> dict[str, SonataInfo]:
    catalog: dict[str, SonataInfo] = {}
    for canonical, icon_file, is_3pc, bosses in _SONATA_SPECS:
        aliases = SONATA_LOCALIZATION.get(canonical, (canonical, canonical))
        zh_tw = aliases[0] if len(aliases) >= 1 else canonical
        zh_cn = aliases[1] if len(aliases) >= 2 else zh_tw
        catalog[canonical] = SonataInfo(
            canonical_en=canonical,
            zh_tw=zh_tw,
            zh_cn=zh_cn,
            icon_file=icon_file,
            is_3pc=is_3pc,
            nightmare_only=canonical in NIGHTMARE_ONLY_SONATAS,
            bosses_4c=bosses,
        )
    return catalog


_CATALOG: dict[str, SonataInfo] = _build_catalog()


def list_sonata_sets() -> list[SonataInfo]:
    return list(_CATALOG.values())


def get_sonata_info(canonical_en: str) -> SonataInfo | None:
    return _CATALOG.get(str(canonical_en or '').strip())


def sonata_display_name(canonical_en: str, locale: str = 'en_US') -> str:
    info = get_sonata_info(canonical_en)
    if info is None:
        return str(canonical_en or '')
    loc = str(locale or '').lower()
    if 'tw' in loc or 'hk' in loc or 'hant' in loc:
        return info.zh_tw
    if 'cn' in loc or 'zh' in loc:
        return info.zh_cn
    return info.canonical_en


def echo_display_name(canonical_en: str, locale: str = 'en_US') -> str:
    name = str(canonical_en or '').strip()
    if name == 'Any':
        loc = str(locale or '').lower()
        if 'tw' in loc or 'hk' in loc or 'hant' in loc:
            return '任意 4C 聲骸'
        if 'cn' in loc or 'zh' in loc:
            return '任意 4C 声骸'
        return 'Any'
    aliases = ECHO_LOCALIZATION.get(name)
    if not aliases:
        return name
    loc = str(locale or '').lower()
    if 'tw' in loc or 'hk' in loc or 'hant' in loc:
        return aliases[0]
    if 'cn' in loc or 'zh' in loc:
        return aliases[1] if len(aliases) > 1 else aliases[0]
    return name


def sonata_icon_path(canonical_en: str) -> str:
    """Resolve absolute path to bundled Sonata icon, preferring .png then .svg."""
    info = get_sonata_info(canonical_en)
    if info is None:
        return ''
    candidate = _ICON_DIR / info.icon_file
    if candidate.exists():
        return str(candidate)
    stem = candidate.stem
    for ext in ('.png', '.svg'):
        alt = _ICON_DIR / f'{stem}{ext}'
        if alt.exists():
            return str(alt)
    return str(candidate)


def boss_groups_for_sonata(canonical_en: str) -> tuple[list[str], list[str]]:
    """Return (matching_4c_bosses, remaining_known_4c_bosses) for UI separator grouping."""
    info = get_sonata_info(canonical_en)
    matching = [b for b in (info.bosses_4c if info else ()) if b in ECHO_LOCALIZATION]
    matching_set = set(matching)
    others = [b for b in ECHO_LOCALIZATION.keys() if b not in matching_set]
    return matching, others


def bosses_for_sonata(canonical_en: str) -> list[str]:
    """Return ['Any', *matching_bosses, *other_known_4c_bosses]."""
    matching, others = boss_groups_for_sonata(canonical_en)
    return ['Any', *matching, *others]


__all__ = [
    'MainStatId',
    'SonataInfo',
    'boss_groups_for_sonata',
    'bosses_for_sonata',
    'default_main_stat_for_cost',
    'echo_display_name',
    'get_sonata_info',
    'list_sonata_sets',
    'sonata_display_name',
    'sonata_icon_path',
    'valid_main_stats_for_cost',
]
