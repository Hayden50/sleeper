"""
Builds the "Next Year's First Round" brief: every 1st-round slot in next
season's rookie draft, who holds it, and which slots are already locked.

Draft order rules match how the 2026 rookie draft was set from the 2025
season (checked against that draft's draft_order):
- Non-playoff teams pick 1-8 in reverse regular-season standings (wins,
  then PF as the tiebreaker). The toilet bowl doesn't change this, so these
  slots lock as soon as the regular season ends.
- Playoff teams pick 9-14 by where they finish: 6th place (loser of the
  5th-place game) picks 9th, 5th place 10th, 4th 11th, 3rd 12th, runner-up
  13th and the champion 14th.

Who holds each pick comes from the league's traded_picks (the original
roster's pick unless a trade moved it).
"""

from __future__ import annotations

from generate import USERNAME_TO_FIRST_NAME, esc, render_avatar
from playoff_odds import _season_state

# Owners holding 2+ firsts get a color, so the big pick hoards stand out.
OWNER_COLORS = ["var(--tier-champions)", "var(--tier-rebuild)", "var(--tier-solid)", "var(--tier-deep)"]


def _placement_groups(winners_bracket: list[dict], seeds_in_bracket: list[int], first: int) -> list[tuple[list[int], list[int]]]:
    """[(slots, candidate roster_ids)] for the playoff teams' picks (first
    through first + 5). A group with one slot and one candidate is locked."""
    by_place = {m["p"]: m for m in winners_bracket if m.get("p")}
    round1_losers = [m["l"] for m in winners_bracket if m["r"] == 1 and m.get("l")]
    semis = [m for m in winners_bracket if m["r"] == 2 and not m.get("p")]

    groups: list[tuple[list[int], list[int]]] = []

    def place_game(p: int, slots: tuple[int, int], fallback: list[int]):
        m = by_place.get(p)
        if m and m.get("w"):
            groups.append(([slots[0]], [m["l"]]))
            groups.append(([slots[1]], [m["w"]]))
        else:
            teams = [t for t in ((m or {}).get("t1"), (m or {}).get("t2")) if t] or fallback
            groups.append((list(slots), teams))

    # The round-1 losers' picks, settled by the 5th-place game.
    place_game(5, (first, first + 1), round1_losers or seeds_in_bracket[2:])

    # The semifinalists' picks.
    if semis and all(m.get("w") for m in semis):
        place_game(3, (first + 2, first + 3), [m["l"] for m in semis])
        place_game(1, (first + 4, first + 5), [m["w"] for m in semis])
    else:
        alive = [t for m in semis for t in (m.get("t1"), m.get("t2")) if t]
        groups.append(([first + 2, first + 3, first + 4, first + 5], alive or seeds_in_bracket[:4]))
    return groups


def compute(client, matchups_for, rosters: list[dict], league: dict) -> dict:
    """{"season", "groups": [{"slots", "picks": [{"original", "owner"}], "label"}],
    "holdings": {owner_roster_id: first-round picks held}}."""
    last_reg_week = league["settings"]["playoff_week_start"] - 1
    playoff_teams = league["settings"]["playoff_teams"]
    rids, wins, pf, *_ = _season_state(matchups_for, rosters, league, last_reg_week)
    order = sorted(rids, key=lambda r: (wins[r], pf[r]), reverse=True)
    in_bracket, out = order[:playoff_teams], order[playoff_teams:][::-1]

    season = str(int(league["season"]) + 1)
    owner = {
        p["roster_id"]: p["owner_id"]
        for p in client.get_traded_picks()
        if p["season"] == season and p["round"] == 1
    }

    groups = [
        {"slots": [i + 1], "picks": [{"original": r, "owner": owner.get(r, r)}], "label": "Locked"}
        for i, r in enumerate(out)
    ]
    winners_bracket = client.get(f"league/{league['league_id']}/winners_bracket")
    first = len(out) + 1
    for slots, teams in _placement_groups(winners_bracket, in_bracket, first):
        label = (
            "Locked" if len(slots) == 1
            else "5th-place game" if slots[0] == first
            else "Final four"
        )
        groups.append({
            "slots": slots,
            "picks": [{"original": r, "owner": owner.get(r, r)} for r in teams],
            "label": label,
        })

    holdings: dict[int, int] = {}
    for g in groups:
        for p in g["picks"]:
            holdings[p["owner"]] = holdings.get(p["owner"], 0) + 1
    return {"season": season, "groups": groups, "holdings": holdings}


def _pick_label(slot: int) -> str:
    return f"1.{slot:02d}"


def render_section(data: dict, team_lookup: dict) -> str:
    rid_to_username = {v["roster_id"]: k for k, v in team_lookup.items()}

    def who(rid):
        username = rid_to_username.get(rid)
        info = team_lookup.get(username, {})
        return info, info.get("nickname", username or "?"), USERNAME_TO_FIRST_NAME.get(username, username or "?")

    hoarders = sorted(
        (r for r, n in data["holdings"].items() if n >= 2),
        key=lambda r: -data["holdings"][r],
    )
    color = {r: OWNER_COLORS[i % len(OWNER_COLORS)] for i, r in enumerate(hoarders)}

    def holder_line(pick: dict, show_original: bool) -> str:
        info, nickname, first = who(pick["owner"])
        _, _, orig_first = who(pick["original"])
        own = pick["owner"] == pick["original"]
        if show_original:
            # Open slot: name whose pick it is, then who holds it.
            label = esc(f"{orig_first}'s pick" + ("" if own else f" → {first}"))
            sub = ""
        else:
            label = esc(nickname)
            via = "own pick" if own else f"via {orig_first}"
            sub = f'<span class="draft-pick-via">{esc(first)} · {esc(via)}</span>'
        style = f' style="--owner-color:{color[pick["owner"]]}"' if pick["owner"] in color else ""
        return (
            f'<div class="draft-pick-holder{" draft-pick-holder-hoard" if style else ""}"{style}>'
            f'{render_avatar(info.get("avatar_url"), nickname, "avatar-sm")}'
            f'<div class="draft-pick-id"><span class="draft-pick-name">{label}</span>{sub}</div>'
            '</div>'
        )

    cards = []
    for g in data["groups"]:
        slots = g["slots"]
        locked = len(slots) == 1
        number = _pick_label(slots[0]) if locked else f"{_pick_label(slots[0])}–{_pick_label(slots[-1])}"
        holders = "".join(holder_line(p, not locked) for p in g["picks"])
        style = ""
        if locked and g["picks"][0]["owner"] in color:
            style = f' style="--owner-color:{color[g["picks"][0]["owner"]]}"'
        cls = "draft-slot draft-slot-locked" if locked else "draft-slot draft-slot-open"
        cards.append(
            f'<div class="{cls}"{style}>'
            '<div class="draft-slot-head">'
            f'<span class="draft-slot-pick">{number}</span>'
            f'<span class="draft-slot-label">{esc(g["label"])}</span>'
            '</div>'
            f'<div class="draft-slot-holders">{holders}</div>'
            '</div>'
        )

    tally = []
    for r in sorted(data["holdings"], key=lambda r: (-data["holdings"][r], who(r)[2])):
        info, nickname, first = who(r)
        style = f' style="--owner-color:{color[r]}"' if r in color else ""
        n = data["holdings"][r]
        tally.append(
            f'<div class="draft-tally-item{" draft-tally-hoard" if r in color else ""}"{style}>'
            f'{render_avatar(info.get("avatar_url"), nickname, "avatar-sm")}'
            f'<span class="draft-tally-name">{esc(first)}</span>'
            f'<span class="draft-tally-count">{n}</span>'
            '</div>'
        )

    locked_count = sum(1 for g in data["groups"] if len(g["slots"]) == 1)
    return f"""
    <section class="brief-section">
      <h2 class="brief-title">{esc(data["season"])} First Round</h2>
      <p class="odds-intro">The non-playoff teams pick 1-8 in reverse order of the regular-season standings, and the toilet bowl doesn't change that, so those slots are already locked. The six playoff teams pick 9-14 by where they finish. {locked_count} of the 14 first-round picks are locked, and here's who holds every one of them.</p>
      <div class="draft-tally">{"".join(tally)}</div>
      <div class="draft-grid">{"".join(cards)}</div>
    </section>"""
