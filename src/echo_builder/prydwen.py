"""Cloudflare-safe Prydwen data repository, HTML/Next.js parser, and offline snapshot loader."""

from __future__ import annotations

import gzip
import html as html_lib
import json
import os
import re
import ssl
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from src.echo_builder.glossary import match_echo_name, match_sonata_name, normalize_main_stat, normalize_substat
from src.echo_builder.models import (
    SUBSTAT_ROLL_RANGES,
    CharacterBuild,
    CharacterSummary,
    EchoCatalogEntry,
    MainStatId,
    SlotRecommendation,
    SonataBuildOption,
    SubstatId,
    SubstatPriorityEntry,
    SubstatRollRange,
)

DEFAULT_GITHUB_SNAPSHOT_URL = (
    'https://raw.githubusercontent.com/imagineOvO/ok-ww-mac-test/main/assets/prydwen_ww_snapshot.json'
)
DEFAULT_SNAPSHOT_PATH = Path(__file__).resolve().parents[2] / 'assets' / 'prydwen_ww_snapshot.json'

_NEXT_F_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:\\.|[^"\\])*)"\]\)')
_TAG_RE = re.compile(r'<[^>]+>')
_WHITESPACE_RE = re.compile(r'\s+')

_CHAR_CARD_RE = re.compile(
    r'<a[^>]+href="/wuthering-waves/characters/([a-z0-9\-]+)"[^>]*>(.*?)</a>',
    re.DOTALL | re.IGNORECASE,
)
_RARITY_RE = re.compile(r'\brarity-([45])\b', re.IGNORECASE)
_EMP_NAME_RE = re.compile(r'<span[^>]*class="[^"]*emp-name[^"]*"[^>]*>(.*?)</span>', re.DOTALL | re.IGNORECASE)
_ELEMENT_RE = re.compile(
    r'<span[^>]*class="[^"]*floating-element[^"]*"[^>]*>.*?alt="([^"]+)"',
    re.DOTALL | re.IGNORECASE,
)
_IMG_ALT_RE = re.compile(r'<img[^>]+alt="([^"]+)"', re.IGNORECASE)

_SONATA_OPTION_RE = re.compile(
    r'<div[^>]*class="[^"]*\boption\b[^"]*"[^>]*>.*?<h6>(.*?)</h6>',
    re.DOTALL | re.IGNORECASE,
)
_ECHO_CARD_RE = re.compile(
    r'<div[^>]*class="[^"]*ww-data[^"]*"[^>]*>\s*<h4>(.*?)</h4>(.*?)</div>\s*</div>',
    re.DOTALL | re.IGNORECASE,
)
_ECHO_CARD_ALT_RE = re.compile(
    r'<div[^>]*class="[^"]*ww-data[^"]*"[^>]*>\s*<h4>(.*?)</h4>(.*?)(?=<div[^>]*class="[^"]*ww-data|\Z)',
    re.DOTALL | re.IGNORECASE,
)
_ECHO_CLASS_RE = re.compile(r'Class:\s*(?:<[^>]+>\s*)*([A-Za-z]+)', re.IGNORECASE)
_ECHO_COST_RE = re.compile(r'Cost:\s*(?:<[^>]+>\s*)*([134])', re.IGNORECASE)

_SLOT_ROW_RE = re.compile(r'([134])\s*cost\s*:\s*([^<\n]+)', re.IGNORECASE)
_SUBSTATS_LINE_RE = re.compile(r'Substats?\s*:\s*([^<\n]+)', re.IGNORECASE)
_TOKEN_SPLIT_RE = re.compile(r'\s*(>=|≥|>|=)\s*')
_PAREN_NOTE_RE = re.compile(r'\(([^)]+)\)')


def _build_ssl_context() -> ssl.SSLContext:
    """Create an SSL context using macOS system CA bundle when available."""
    ca_file = '/etc/ssl/cert.pem'
    if os.path.exists(ca_file):
        try:
            return ssl.create_default_context(cafile=ca_file)
        except Exception:
            pass
    return ssl.create_default_context()


def _default_fetcher(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            'User-Agent': 'OK-WW-EchoBuilder/1.0 (+https://github.com/imagineOvO/ok-ww-mac-test)',
            'Accept': 'application/json,text/plain,*/*',
            'Accept-Encoding': 'gzip, deflate',
        },
    )
    with urllib.request.urlopen(req, timeout=15, context=_build_ssl_context()) as resp:
        data = resp.read()
        encoding = resp.headers.get('Content-Encoding', '').lower()
        if encoding == 'gzip':
            data = gzip.decompress(data)
        return data.decode('utf-8', errors='replace')


def _strip_tags(fragment: str) -> str:
    return _WHITESPACE_RE.sub(' ', html_lib.unescape(_TAG_RE.sub(' ', fragment))).strip()


def extract_next_f_payloads(html: str) -> list[str]:
    """Extract and decode Next.js App Router self.__next_f.push([1, ...]) chunks."""
    chunks: list[str] = []
    for match in _NEXT_F_RE.finditer(html or ''):
        raw = match.group(1)
        try:
            decoded = json.loads(f'"{raw}"')
        except Exception:
            decoded = raw
        chunks.append(decoded)
    return chunks


def _combined_sources(html: str) -> str:
    chunks = extract_next_f_payloads(html)
    if chunks:
        return '\n'.join(chunks) + '\n' + html
    return html


def parse_characters_html(html: str) -> list[CharacterSummary]:
    """Parse character summaries from a Prydwen /wuthering-waves/characters HTML page."""
    source = _combined_sources(html)
    seen: dict[str, CharacterSummary] = {}
    for match in _CHAR_CARD_RE.finditer(source):
        slug = match.group(1).strip().lower()
        if slug in seen or not slug:
            continue
        body = match.group(2)
        name_m = _EMP_NAME_RE.search(body) or _IMG_ALT_RE.search(body)
        if not name_m:
            continue
        name = _strip_tags(name_m.group(1))
        if not name:
            continue
        elem_m = _ELEMENT_RE.search(body)
        element = _strip_tags(elem_m.group(1)) if elem_m else 'Unknown'
        rarity_m = _RARITY_RE.search(body)
        rarity = int(rarity_m.group(1)) if rarity_m else 5
        seen[slug] = CharacterSummary(slug=slug, name=name, element=element, rarity=rarity)
    return list(seen.values())


def parse_substat_priority(line: str) -> tuple[SubstatPriorityEntry, ...]:
    """Parse a Prydwen substat priority string supporting >, =, >=, ≥ and parenthetical notes."""
    text = html_lib.unescape(line or '').strip()
    text = re.sub(r'^Substats?\s*:\s*', '', text, flags=re.IGNORECASE).strip()
    if not text:
        return ()
    parts = _TOKEN_SPLIT_RE.split(text)
    entries: list[SubstatPriorityEntry] = []
    rank = 0
    prev_op: str | None = None
    for idx in range(0, len(parts), 2):
        raw_token = parts[idx].strip()
        op = parts[idx - 1].strip() if idx > 0 else None
        if not raw_token:
            continue
        note_m = _PAREN_NOTE_RE.search(raw_token)
        note = note_m.group(1).strip() if note_m else None
        label = _PAREN_NOTE_RE.sub('', raw_token).strip()
        value_hint = '%' if '%' in label else ''
        stat = normalize_substat(label, value_hint)
        if stat is None:
            continue
        tied = op == '='
        soft_greater = op in ('≥', '>=')
        if entries and not tied:
            rank += 1
        entries.append(
            SubstatPriorityEntry(
                stat=stat,
                rank=rank,
                tied_with_prev=tied,
                soft_greater=soft_greater,
                threshold_note=note,
            )
        )
        prev_op = op
    _ = prev_op
    return tuple(entries)


def _parse_sonata_options(source: str) -> tuple[SonataBuildOption, ...]:
    section_m = re.search(
        r'Best Echo Sets(.*?)(?:Best Echo Stats|Best Endgame Stats|\Z)',
        source,
        re.DOTALL | re.IGNORECASE,
    )
    section = section_m.group(1) if section_m else source
    options: list[SonataBuildOption] = []
    seen_names: set[str] = set()

    # Split into blocks anchored at <strong>Set Name</strong> or percentage/rank lines.
    block_re = re.compile(
        r'(?:(\d{1,3}(?:\.\d+)?)\s*%|(?:^|>|\s)([1-5])\s+)?<strong>([^<]+)</strong>(.*?)(?=(?:<div[^>]*>|<strong>|\Z))',
        re.DOTALL | re.IGNORECASE,
    )
    # Use a wider window between consecutive <strong> set headings.
    headings = list(re.finditer(r'(?:(\d{1,3}(?:\.\d+)?)\s*%\s*)?<strong>([^<]+)</strong>', section, re.IGNORECASE))
    _ = block_re
    for i, heading in enumerate(headings):
        raw_name = _strip_tags(heading.group(2))
        canonical = match_sonata_name(raw_name)
        if not canonical or canonical in seen_names:
            continue
        end = headings[i + 1].start() if i + 1 < len(headings) else len(section)
        window = section[heading.end():end]
        pct = float(heading.group(1)) if heading.group(1) else None
        rank = i + 1

        secondary: list[str] = []
        is_3pc = bool(re.search(r'Best combined with|2P\s+', window, re.IGNORECASE))
        if is_3pc:
            comb_m = re.search(
                r'Best combined with.*?(<ul>.*?</ul>)',
                window,
                re.DOTALL | re.IGNORECASE,
            )
            comb_text = comb_m.group(1) if comb_m else window
            for li_m in re.finditer(r'<li[^>]*>(.*?)</li>', comb_text, re.DOTALL | re.IGNORECASE):
                li_txt = _strip_tags(li_m.group(1))
                li_txt = re.sub(r'^2P\s+', '', li_txt, flags=re.IGNORECASE)
                li_txt = re.sub(r'\([^)]*\)', '', li_txt)
                for piece in re.split(r'\s*/\s*', li_txt):
                    s_name = match_sonata_name(piece.strip())
                    if s_name and s_name != canonical and s_name not in secondary:
                        secondary.append(s_name)

        main_echoes: list[str] = []
        me_m = re.search(r'Main Echo options:.*?<ul>(.*?)</ul>', window, re.DOTALL | re.IGNORECASE)
        if me_m:
            for li_m in re.finditer(r'<li[^>]*>(.*?)</li>', me_m.group(1), re.DOTALL | re.IGNORECASE):
                li_txt = _strip_tags(li_m.group(1))
                echo_part = re.split(r'\s+-\s+|\s+—\s+', li_txt, maxsplit=1)[0].strip()
                if echo_part:
                    canon_echo = match_echo_name(echo_part) or echo_part
                    if canon_echo not in main_echoes:
                        main_echoes.append(canon_echo)

        seen_names.add(canonical)
        options.append(
            SonataBuildOption(
                name=canonical,
                is_3pc=is_3pc,
                secondary_2pc_options=tuple(secondary),
                main_echoes=tuple(main_echoes),
                weight_pct=pct,
                rank=rank,
            )
        )
    return tuple(options)


def _parse_main_stat_options(text: str) -> tuple[MainStatId, ...]:
    cleaned = _strip_tags(text)
    out: list[MainStatId] = []
    for piece in re.split(r'\s*(?:/|≥|>=|>|,|\bor\b)\s*', cleaned, flags=re.IGNORECASE):
        stat = normalize_main_stat(piece.strip())
        if stat and stat not in out:
            out.append(stat)
    return tuple(out)


def parse_character_build_html(slug: str, html: str, *, fetched_at: str = '') -> CharacterBuild:
    """Parse a Prydwen character page HTML/RSC payload into a CharacterBuild."""
    source = _combined_sources(html)
    title_m = re.search(r'<h1[^>]*>(.*?)</h1>', source, re.DOTALL | re.IGNORECASE)
    name = _strip_tags(title_m.group(1)) if title_m else slug.replace('-', ' ').title()
    sonata_options = _parse_sonata_options(source)

    stats_m = re.search(
        r'Best Echo Stats(.*?)(?:Best Endgame Stats|\Z)',
        source,
        re.DOTALL | re.IGNORECASE,
    )
    stats_block = stats_m.group(1) if stats_m else source
    slots: list[SlotRecommendation] = []
    for idx, slot_m in enumerate(_SLOT_ROW_RE.finditer(stats_block)):
        if idx >= 5:
            break
        cost = int(slot_m.group(1))
        prefs = _parse_main_stat_options(slot_m.group(2))
        if prefs:
            slots.append(SlotRecommendation(slot_index=len(slots), cost=cost, preferred_main_stats=prefs))

    sub_m = _SUBSTATS_LINE_RE.search(stats_block) or _SUBSTATS_LINE_RE.search(source)
    substats = parse_substat_priority(html_lib.unescape(sub_m.group(1))) if sub_m else ()

    endgame_targets: dict[str, str] = {}
    eg_m = re.search(r'Best Endgame Stats.*?<ul>(.*?)</ul>', source, re.DOTALL | re.IGNORECASE)
    if eg_m:
        for li_m in re.finditer(r'<li[^>]*>(.*?)</li>', eg_m.group(1), re.DOTALL | re.IGNORECASE):
            li_txt = _strip_tags(li_m.group(1))
            if ':' in li_txt:
                k, v = li_txt.split(':', 1)
                endgame_targets[k.strip()] = v.strip()

    return CharacterBuild(
        slug=slug.lower(),
        name=name,
        element='Unknown',
        rarity=5,
        sonata_options=sonata_options,
        slots_43311=tuple(slots),
        substat_priority=substats,
        endgame_targets=endgame_targets,
        fetched_at=fetched_at or datetime.now(timezone.utc).isoformat(),
    )


def parse_echoes_html(html: str) -> tuple[list[EchoCatalogEntry], list[str]]:
    """Parse Echo catalog entries and Sonata set names from Prydwen /echoes HTML."""
    source = _combined_sources(html)
    sonata_sets: list[str] = []
    for m in _SONATA_OPTION_RE.finditer(source):
        s_name = _strip_tags(m.group(1))
        if not s_name or s_name.lower() == 'all echo sets':
            continue
        if s_name not in sonata_sets:
            sonata_sets.append(s_name)

    echoes: list[EchoCatalogEntry] = []
    seen: set[str] = set()
    matches = list(_ECHO_CARD_RE.finditer(source)) or list(_ECHO_CARD_ALT_RE.finditer(source))
    for m in matches:
        e_name = _strip_tags(m.group(1))
        if not e_name or e_name in seen:
            continue
        body = m.group(2)
        cls_m = _ECHO_CLASS_RE.search(body)
        cost_m = _ECHO_COST_RE.search(body)
        e_class = cls_m.group(1) if cls_m else 'Common'
        cost = int(cost_m.group(1)) if cost_m else 1
        seen.add(e_name)
        echoes.append(EchoCatalogEntry(name=e_name, cost=cost, echo_class=e_class, sonata_sets=()))
    return echoes, sonata_sets


def _build_to_dict(build: CharacterBuild) -> dict:
    return {
        'slug': build.slug,
        'name': build.name,
        'element': build.element,
        'rarity': build.rarity,
        'sonata_options': [
            {
                'name': o.name,
                'is_3pc': o.is_3pc,
                'secondary_2pc_options': list(o.secondary_2pc_options),
                'main_echoes': list(o.main_echoes),
                'weight_pct': o.weight_pct,
                'rank': o.rank,
            }
            for o in build.sonata_options
        ],
        'slots_43311': [
            {
                'slot_index': s.slot_index,
                'cost': s.cost,
                'preferred_main_stats': [m.name for m in s.preferred_main_stats],
            }
            for s in build.slots_43311
        ],
        'substat_priority': [
            {
                'stat': p.stat.name,
                'rank': p.rank,
                'tied_with_prev': p.tied_with_prev,
                'soft_greater': p.soft_greater,
                'threshold_note': p.threshold_note,
            }
            for p in build.substat_priority
        ],
        'endgame_targets': dict(build.endgame_targets),
        'fetched_at': build.fetched_at,
    }


def _main_stat_from_str(val: str) -> MainStatId:
    if val in MainStatId.__members__:
        return MainStatId[val]
    norm = normalize_main_stat(val)
    if norm is not None:
        return norm
    return MainStatId.ATK_PCT


def _substat_from_str(val: str) -> SubstatId:
    if val in SubstatId.__members__:
        return SubstatId[val]
    norm = normalize_substat(val, '%' if 'PCT' in val or '%' in val else '')
    if norm is not None:
        return norm
    return SubstatId.ATK_PCT


def _dict_to_build(data: dict) -> CharacterBuild:
    return CharacterBuild(
        slug=data['slug'],
        name=data['name'],
        element=data.get('element', 'Unknown'),
        rarity=int(data.get('rarity', 5)),
        sonata_options=tuple(
            SonataBuildOption(
                name=o['name'],
                is_3pc=bool(o.get('is_3pc', False)),
                secondary_2pc_options=tuple(o.get('secondary_2pc_options', ())),
                main_echoes=tuple(o.get('main_echoes', ())),
                weight_pct=o.get('weight_pct'),
                rank=o.get('rank'),
            )
            for o in data.get('sonata_options', ())
        ),
        slots_43311=tuple(
            SlotRecommendation(
                slot_index=int(s['slot_index']),
                cost=int(s['cost']),
                preferred_main_stats=tuple(_main_stat_from_str(m) for m in s.get('preferred_main_stats', ())),
            )
            for s in data.get('slots_43311', ())
        ),
        substat_priority=tuple(
            SubstatPriorityEntry(
                stat=_substat_from_str(p['stat']),
                rank=int(p.get('rank', idx)),
                tied_with_prev=bool(p.get('tied_with_prev', False)),
                soft_greater=bool(p.get('soft_greater', False)),
                threshold_note=p.get('threshold_note'),
            )
            for idx, p in enumerate(data.get('substat_priority', ()))
        ),
        endgame_targets=dict(data.get('endgame_targets', {})),
        fetched_at=str(data.get('fetched_at', '')),
    )


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


class PrydwenRepository:
    """Cloudflare-safe Prydwen build repository.

    Resolution order:
      1. User local overrides / imported HTML builds (`cache_dir/custom_builds.json`).
      2. Fresh disk cache (`cache_dir/prydwen_cache.json`, TTL `cache_ttl_hours`).
      3. Optional HTTPS JSON mirror (`OK_WW_PRYDWEN_SNAPSHOT_URL` or `remote_snapshot_url`).
      4. Stale disk cache.
      5. Bundled offline snapshot (`assets/prydwen_ww_snapshot.json`).
    """

    def __init__(
        self,
        cache_dir: Path,
        snapshot_path: Path | None = None,
        remote_snapshot_url: str | None = DEFAULT_GITHUB_SNAPSHOT_URL,
        fetcher: Callable[[str], str] | None = None,
        cache_ttl_hours: float = 24.0,
    ):
        self.cache_dir = Path(cache_dir)
        self.cache_file = self.cache_dir / 'prydwen_cache.json'
        self.custom_builds_file = self.cache_dir / 'custom_builds.json'
        self.snapshot_path = Path(snapshot_path) if snapshot_path is not None else DEFAULT_SNAPSHOT_PATH
        env_url = os.environ.get('OK_WW_PRYDWEN_SNAPSHOT_URL')
        self.remote_snapshot_url = env_url if env_url else remote_snapshot_url
        self._fetcher = fetcher or _default_fetcher
        self.cache_ttl_seconds = max(0.0, float(cache_ttl_hours) * 3600.0)
        self._mem_snapshot: dict | None = None

    def _validate_snapshot(self, data: object) -> bool:
        return (
            isinstance(data, dict)
            and isinstance(data.get('characters'), list)
            and isinstance(data.get('builds'), dict)
            and isinstance(data.get('sonata_sets'), list)
            and isinstance(data.get('echoes'), list)
        )

    def _read_json(self, path: Path) -> dict | None:
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            return None

    def _is_cache_fresh(self) -> bool:
        if not self.cache_file.is_file() or self.cache_ttl_seconds <= 0:
            return False
        age = time.time() - self.cache_file.stat().st_mtime
        return age <= self.cache_ttl_seconds

    def _load_snapshot(self, force_refresh: bool = False) -> dict:
        if not force_refresh and self._mem_snapshot is not None:
            return self._mem_snapshot

        if not force_refresh and self._is_cache_fresh():
            cached = self._read_json(self.cache_file)
            if self._validate_snapshot(cached):
                self._mem_snapshot = cached
                return cached

        if self.remote_snapshot_url:
            try:
                raw = self._fetcher(self.remote_snapshot_url)
                parsed = json.loads(raw)
                if self._validate_snapshot(parsed):
                    _atomic_write_json(self.cache_file, parsed)
                    self._mem_snapshot = parsed
                    return parsed
            except Exception:
                pass

        stale = self._read_json(self.cache_file)
        if self._validate_snapshot(stale):
            self._mem_snapshot = stale
            return stale

        bundled = self._read_json(self.snapshot_path)
        if self._validate_snapshot(bundled):
            self._mem_snapshot = bundled
            return bundled

        raise FileNotFoundError(f'No valid Prydwen snapshot found at {self.snapshot_path}')

    def _load_custom_builds(self) -> dict:
        data = self._read_json(self.custom_builds_file)
        return data if isinstance(data, dict) else {}

    def list_characters(self, force_refresh: bool = False) -> list[CharacterSummary]:
        snap = self._load_snapshot(force_refresh=force_refresh)
        return [
            CharacterSummary(
                slug=c['slug'],
                name=c['name'],
                element=c.get('element', 'Unknown'),
                rarity=int(c.get('rarity', 5)),
            )
            for c in snap['characters']
        ]

    def get_build(self, slug: str, force_refresh: bool = False) -> CharacterBuild:
        key = slug.strip().lower()
        custom = self._load_custom_builds()
        if key in custom and isinstance(custom[key], dict):
            return _dict_to_build(custom[key])

        snap = self._load_snapshot(force_refresh=force_refresh)
        if key in snap['builds']:
            return _dict_to_build(snap['builds'][key])
        # Match by display name as convenience fallback.
        for c_slug, b_dict in snap['builds'].items():
            if b_dict.get('name', '').strip().lower() == key:
                return _dict_to_build(b_dict)
        raise KeyError(f'Character build not found for slug: {slug}')

    def get_echo_catalog(self, force_refresh: bool = False) -> list[EchoCatalogEntry]:
        snap = self._load_snapshot(force_refresh=force_refresh)
        return [
            EchoCatalogEntry(
                name=e['name'],
                cost=int(e['cost']),
                echo_class=e.get('echo_class', 'Common'),
                sonata_sets=tuple(e.get('sonata_sets', ())),
            )
            for e in snap['echoes']
        ]

    def get_sonata_sets(self, force_refresh: bool = False) -> list[str]:
        snap = self._load_snapshot(force_refresh=force_refresh)
        return list(snap['sonata_sets'])

    def get_substat_ranges(self) -> dict[SubstatId, SubstatRollRange]:
        return dict(SUBSTAT_ROLL_RANGES)

    def import_prydwen_html_file(self, slug: str, html_path: Path) -> CharacterBuild:
        """Import a browser-saved Prydwen character HTML file into custom_builds.json."""
        raw_html = Path(html_path).read_text(encoding='utf-8', errors='replace')
        build = parse_character_build_html(slug, raw_html)
        custom = self._load_custom_builds()
        custom[build.slug] = _build_to_dict(build)
        _atomic_write_json(self.custom_builds_file, custom)
        return build
