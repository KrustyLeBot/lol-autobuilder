"""Split a champion's popular builds into play styles (on-hit, lethality, crit, AP...).

OP.GG lists the most played item builds and the most played rune pages separately, never which page goes with which
items. Taking the first of each list mixes two builds (Varus in ARAM: lethality runes with on-hit items). Here item
builds are grouped by style from their Data Dragon tags, then each style gets a rune page whose keystone suits it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .ddragon import ItemCatalog, ItemInfo

ONHIT, CRIT, LETHALITY, AP, TANK, FIGHTER, SUPPORT = "onhit", "crit", "lethality", "ap", "tank", "fighter", "support"

STYLE_LABELS = {ONHIT: "On-hit", CRIT: "Critique", LETHALITY: "Létalité", AP: "AP", TANK: "Tank",
                FIGHTER: "Combattant", SUPPORT: "Soutien"}

MIN_STYLE_PICK = 0.05  # a style is offered when its builds make up at least 5 % of the champion's games
MIN_STYLE_GAMES = 5  # ARAM samples of complete builds are tiny (tens of games)
SMALL_SAMPLE = 100  # below: flagged as a small sample in the UI
MIN_PAGE_PICK = 0.10  # a rune page competes on winrate from 10 % of the games...
CLEAR_WINRATE_GAP = 0.02  # ...and replaces the most played one when it wins 2 points more

COLLECTOR = 6676
WORLD_ATLAS = 3865

# Keystones that suit each style.
KEYSTONES = {
    ONHIT: {8005, 8008, 8010, 8021, 9923},  # Press the Attack, Lethal Tempo, Conqueror, Fleet Footwork, Hail of Blades
    CRIT: {8005, 8008, 8010, 8021, 9923, 8128, 8360, 8369},
    LETHALITY: {8112, 8128, 9923, 8229, 8369, 8230, 8351, 8010, 8021},
    AP: {8112, 8128, 8229, 8214, 8230, 8369, 8351, 8010, 8021, 8360},
    TANK: {8437, 8439, 8465, 8351, 8230, 8229},
    FIGHTER: {8010, 8005, 8008, 8021, 8437, 8230, 8369, 8439, 9923},
    SUPPORT: {8214, 8465, 8351, 8229, 8360, 8439},
}
BOOTS = {
    ONHIT: {3006, 3008}, CRIT: {3006, 3008}, LETHALITY: {3158}, AP: {3020, 3158},
    TANK: {3047, 3111, 3158, 3009}, FIGHTER: {3047, 3111, 3006, 3158, 3008}, SUPPORT: {3158, 3009, 3111, 3020},
}


# Items whose tags are misleading.
ITEM_STYLES = {
    3071: {FIGHTER},  # Black Cleaver (armor penetration, but a fighter item)
    3814: {LETHALITY},  # Edge of Night (gives health)
    6657: {AP},  # Rod of Ages (mana regeneration)
    3039: {TANK},  # Atma's Reckoning
}


# Usual items of each style, most useful first: they complete the situational items of a champion whose own statistics
# list too few. Picked among the most played items of OP.GG (patch 16.24: Vayne, Kog'Maw, Jinx, Zed, Syndra, Ornn, Darius,
# Soraka), without those that need mana, melee or a ranged attack.
SUGGESTED = {
    # Blade of the Ruined King, Guinsoo's Rageblade, Terminus, Wit's End, Kraken Slayer, Jak'Sho, Statikk Shiv, Phantom Dancer
    ONHIT: (3153, 3124, 3302, 3091, 6672, 6665, 3087, 3046),
    # Infinity Edge, Lord Dominik's Regards, Phantom Dancer, Mortal Reminder, Bloodthirster, Guardian Angel,
    # Mercurial Scimitar, Immortal Shieldbow
    CRIT: (3031, 3036, 3046, 3033, 3072, 3026, 3139, 6673),
    # Serylda's Grudge, Edge of Night, Serpent's Fang, Axiom Arc, Hubris, Maw of Malmortius, Youmuu's Ghostblade, Guardian Angel
    LETHALITY: (6694, 3814, 6695, 6696, 6697, 3156, 3142, 3026),
    # Rabadon's Deathcap, Zhonya's Hourglass, Shadowflame, Void Staff, Banshee's Veil, Morellonomicon, Cryptbloom, Liandry's Torment
    AP: (3089, 3157, 4645, 3135, 3102, 3165, 3137, 6653),
    # Thornmail, Kaenic Rookern, Jak'Sho, Randuin's Omen, Unending Despair, Force of Nature, Frozen Heart, Spirit Visage
    TANK: (3075, 2504, 6665, 3143, 2502, 4401, 3110, 3065),
    # Death's Dance, Sterak's Gage, Spear of Shojin, Black Cleaver, Maw of Malmortius, Randuin's Omen, Guardian Angel, Force of Nature
    FIGHTER: (6333, 3053, 3161, 3071, 3156, 3143, 3026, 4401),
    # Redemption, Mikael's Blessing, Locket of the Iron Solari, Ardent Censer, Staff of Flowing Water, Dawncore,
    # Knight's Vow, Shurelya's Battlesong
    SUPPORT: (3107, 3222, 3190, 3504, 6616, 6621, 3109, 2065),
}
MIN_SITUATIONAL = 5  # situational items are completed up to this number

# Items the game doesn't let you own together (only one per group).
EXCLUSIVE = (
    {3071, 3036, 3033, 6694, 3302},  # Fatality: Black Cleaver, Lord Dominik's, Mortal Reminder, Serylda's, Terminus
    {8010, 3137, 3302, 3135},  # Blight: Bloodletter's Curse, Cryptbloom, Terminus, Void Staff
    {3003, 3040, 6673, 3156, 3053},  # Lifeline: Archangel's, Seraph's, Immortal Shieldbow, Maw of Malmortius, Sterak's
    {3102, 3814},  # Annul: Banshee's Veil, Edge of Night
)


# Styles that can be assembled from single items, each with a hand-picked usual page for champions whose own pages
# never suit the style (OP.GG has no on-hit page for Thresh).
ASSEMBLED_PAGES = {
    ONHIT: (8000, 8100, (8008, 9111, 9104, 8014, 8135, 8139, 5005, 5008, 5001)),
    CRIT: (8000, 8100, (8008, 9111, 9104, 8014, 8135, 8139, 5005, 5008, 5001)),
    LETHALITY: (8100, 8000, (8128, 8139, 8140, 8135, 8009, 8014, 5008, 5008, 5001)),
    AP: (8100, 8200, (8112, 8143, 8140, 8106, 8210, 8226, 5008, 5008, 5001)),
}
MIN_ASSEMBLED_PICK = 0.015  # share of the games with the style's first item...
MIN_ASSEMBLED_GAMES = 40
MIN_ASSEMBLED_THIRD = 0.007  # ...and with its third one


def item_styles(info: ItemInfo | None) -> set[str]:
    """Styles an item belongs to; hybrid items count for several, neutral ones (Manamune) for none.

    The `OnHit` tag is too broad to be used alone (Trinity Force, Essence Reaver and Manamune have it)."""
    if not info:
        return set()
    if info.id in ITEM_STYLES:
        return ITEM_STYLES[info.id]
    t = info.tags
    if "SpellDamage" in t and not {"Damage", "AttackSpeed"} <= t:  # Guinsoo and Statikk also give AP
        return {SUPPORT} if "ManaRegen" in t and "Mana" not in t else {AP}
    if "CriticalStrike" in t:
        return {CRIT, LETHALITY} if info.id == COLLECTOR else {CRIT}
    if "Damage" in t and "Health" in t:
        return {FIGHTER}
    if "AttackSpeed" in t:
        return {ONHIT} if t & {"Damage", "OnHit"} else {SUPPORT}
    if "ArmorPenetration" in t:
        return {LETHALITY}
    if "Damage" in t:
        return set() if "Mana" in t else {FIGHTER}
    if "ManaRegen" in t:
        return {SUPPORT}
    return {TANK} if t & {"Health", "Armor", "SpellBlock"} else set()


def build_style(ids: Iterable[int], items: ItemCatalog) -> str | None:
    """Dominant style of an item build. An item shared by n styles weighs 1/n for each."""
    score: Counter[str] = Counter()
    for iid in ids:
        styles = item_styles(items.find(iid))
        for s in styles:
            score[s] += 1 / len(styles)  # type: ignore[assignment]
    return max(STYLE_LABELS, key=lambda s: score[s]) if score else None


@dataclass
class StyleGroup:
    style: str
    builds: list[dict[str, Any]] = field(default_factory=list)  # most played first
    games: int = 0
    wins: float = 0.0
    pick_rate: float = 0.0

    @property
    def winrate(self) -> float:
        return round(self.wins / self.games, 4) if self.games else 0.0


def completed_ids(build: dict[str, Any], items: ItemCatalog) -> list[int]:
    """OP.GG sometimes counts a component (Serrated Dirk, Tear) as the first item: keep finished items only."""
    return [i for i in build.get("ids") or [] if (info := items.find(i)) and info.completed and not info.boots]


def group_builds(builds: Sequence[dict[str, Any]], items: ItemCatalog) -> list[StyleGroup]:
    """Styles that are really played, most played first. `builds`: {ids, play, win, pick_rate}."""
    groups: dict[str, StyleGroup] = {}
    for b in sorted(builds, key=lambda b: b["play"], reverse=True):
        ids = completed_ids(b, items)
        style = build_style(ids, items)
        if len(ids) < 2 or not style:
            continue
        g = groups.setdefault(style, StyleGroup(style))
        g.builds.append({**b, "ids": ids})
        g.games += b["play"]
        g.wins += b["win"]
        g.pick_rate += b["pick_rate"]
    # A complete three-item build beats a two-item one cut by the component filter.
    for g in groups.values():
        g.builds.sort(key=lambda b: (len(b["ids"]) >= 3, b["play"]), reverse=True)
    ranked = sorted(groups.values(), key=lambda g: g.games, reverse=True)
    return [g for i, g in enumerate(ranked)
            if i == 0 or (g.pick_rate >= MIN_STYLE_PICK and g.games >= MIN_STYLE_GAMES)]


def rune_page(style: str, pages: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """Page for a style: the most played one that suits it, unless another popular one wins clearly more; if none suits,
    the champion's most played page. `pages`: {perks, primary, sub, play, win, pick_rate}."""
    if not pages:
        return None
    suited = [p for p in pages if p["perks"][0] in KEYSTONES[style]]
    best = max(suited or pages, key=lambda p: p["play"])
    for p in suited:
        if p["pick_rate"] >= MIN_PAGE_PICK and _winrate(p) >= _winrate(best) + CLEAR_WINRATE_GAP:
            best = p
    return best


def assembled_groups(singles: Sequence[dict[str, Any]], items: ItemCatalog, known: Iterable[str]) -> list[StyleGroup]:
    """Damage styles seen in the single items but in none of the listed builds, most played first (ARAM).

    OP.GG lists 15 complete builds; in ARAM they cover a few hundred games, so a minority style (on-hit Lulu) is absent
    although thousands of games back its items. The build is made of the style's three most played items; its figures
    are those of its first item (games, pick) and of the three together (winrate)."""
    result = []
    rows = sorted((s for s in singles if s["ids"]), key=lambda s: s["play"], reverse=True)
    for style in ASSEMBLED_PAGES:
        if style in known:
            continue
        own = [(s, item_styles(items.find(s["ids"][0]))) for s in rows if completed_ids(s, items)]
        own = [(s, found) for s, found in own if style in found][:3]
        if (len(own) < 3 or own[0][0]["pick_rate"] < MIN_ASSEMBLED_PICK or own[0][0]["play"] < MIN_ASSEMBLED_GAMES
                or own[2][0]["pick_rate"] < MIN_ASSEMBLED_THIRD or sum(found == {style} for _, found in own) < 2):
            continue
        picked = [s for s, _ in own]
        games = picked[0]["play"]
        rate = sum(s["win"] for s in picked) / sum(s["play"] for s in picked)
        core = {"ids": [s["ids"][0] for s in picked], "play": games, "win": round(games * rate), "pick_rate": picked[0]["pick_rate"]}
        result.append(StyleGroup(style, [core], games, games * rate, core["pick_rate"]))
    return sorted(result, key=lambda g: g.games, reverse=True)


def assembled_page(style: str, pages: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The champion's own page when one suits the style, else a common page of that style."""
    if any(p["perks"][0] in KEYSTONES[style] for p in pages):
        return rune_page(style, pages)  # type: ignore[return-value]
    primary, sub, perks = ASSEMBLED_PAGES[style]
    return {"perks": list(perks), "primary": primary, "sub": sub, "play": 0, "win": 0, "pick_rate": 0.0}


def _winrate(row: dict[str, Any]) -> float:
    return row["win"] / row["play"] if row["play"] else 0.0


def boots_for(style: str, boots: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    suited = [b for b in boots if set(b["ids"]) <= BOOTS[style]]
    return max(suited or boots, key=lambda b: b["play"], default=None)


def with_support_item(starter: dict[str, Any] | None, items: ItemCatalog) -> dict[str, Any] | None:
    """OP.GG lists the support quest item apart from the starts: put it back first."""
    if not starter or not items.find(WORLD_ATLAS) or WORLD_ATLAS in starter["ids"]:
        return starter
    return {**starter, "ids": [WORLD_ATLAS, *starter["ids"]]}


def starter_for(style: str, starters: Sequence[dict[str, Any]], items: ItemCatalog, aram: bool,
                strict: bool = False) -> dict[str, Any] | None:
    """Most played start. In ARAM it already holds components: one that leads to the style is preferred (`strict`: or none)."""
    suits: dict[str, Callable[[frozenset[str]], bool]] = {
        ONHIT: lambda t: "AttackSpeed" in t,
        CRIT: lambda t: bool(t & {"CriticalStrike", "AttackSpeed"}),
        LETHALITY: lambda t: "ArmorPenetration" in t,
        AP: lambda t: "SpellDamage" in t,
        TANK: lambda t: bool(t & {"Health", "Armor", "SpellBlock"}),
    }
    if aram and style in suits:
        fits = [s for s in starters if (strict or s["play"] >= MIN_STYLE_GAMES) and any((info := items.find(i)) and suits[style](info.tags) for i in s["ids"])]
        if fits:
            return max(fits, key=lambda s: s["play"])
    return None if strict else max(starters, key=lambda s: s["play"], default=None)


def suggested_for(style: str, core: Iterable[int], situational: Iterable[int], items: ItemCatalog, aram: bool) -> list[int]:
    """Usual items of the style that bring the situational items to `MIN_SITUATIONAL`, sold on the map and allowed
    with the core. Empty when the champion's own statistics are enough."""
    def base(iid: int) -> int:
        return items.canonical(iid % 10000 if iid >= 100000 else iid)  # 126697 is Hubris in the ARAM shop

    core = {base(i) for i in core}
    own = {base(i) for i in situational}
    banned = core | own
    for group in EXCLUSIVE:
        if core & group:
            banned |= group
    result = []
    for iid in SUGGESTED[style]:
        info = items.find(iid)
        if iid in banned or not info or not info.completed:
            continue
        sold = items.for_aram(iid) if aram else (iid if iid in items.items else None)
        if sold:
            result.append(sold)
    return result[:max(0, MIN_SITUATIONAL - len(own))]


def situational_for(group: StyleGroup, singles: Sequence[dict[str, Any]], items: ItemCatalog) -> list[int]:
    """Other items of the same style: those of its other builds first, then the most played single items."""
    def fits(iid: int) -> bool:
        # Attack speed and AP builds never want armor penetration or Manamune, even when a mixed build has them.
        found = item_styles(items.find(iid))
        return group.style not in (ONHIT, AP) or bool(found) and LETHALITY not in found

    pool = [i for b in group.builds[1:] for i in b["ids"] if fits(i)]
    pool += [s["ids"][0] for s in sorted(singles, key=lambda s: s["play"], reverse=True)
             if s["ids"] and group.style in item_styles(items.find(s["ids"][0]))]
    return [i for i in dict.fromkeys(pool) if (info := items.find(i)) and info.completed and not info.boots]
