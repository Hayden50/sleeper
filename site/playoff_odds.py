"""
Builds the "Playoff Odds" brief shown at the top of a week page: for each
team, its chance to make the playoffs / earn a first-round bye if it wins
vs. loses its upcoming matchup.

Monte Carlo over the rest of the regular season. Each simulated week, every
team's score is drawn from a normal distribution fit to its own scores so
far (season mean / sample stdev). Standings are wins, then points for (PF)
as the tiebreaker. The top `playoff_teams` make it; the top 2 get byes.
"Win"/"Loss" odds are conditioned on the simulated result of the upcoming
week - so a win also tends to come with a higher score, like it would in
real life.

The seed is fixed and only completed weeks feed the model, so re-running
generate.py reproduces the same numbers for a given week.
"""

from __future__ import annotations

import random
import statistics

from generate import esc, render_avatar

SIMULATIONS = 50_000
SEED = 42
BYE_SPOTS = 2


def _pairs(matchups: list[dict]) -> list[list[dict]]:
    by_matchup: dict[int, list[dict]] = {}
    for m in matchups:
        by_matchup.setdefault(m["matchup_id"], []).append(m)
    return [v for v in by_matchup.values() if len(v) == 2]


def _season_state(matchups_for, rosters: list[dict], league: dict, through_week: int):
    """Wins, PF, and the per-team scoring model (season mean / sample stdev)
    through `through_week`, plus the remaining regular-season schedule."""
    last_reg_week = league["settings"]["playoff_week_start"] - 1
    rids = [r["roster_id"] for r in rosters]

    wins = {r: 0 for r in rids}
    pf = {r: 0.0 for r in rids}
    scores = {r: [] for r in rids}
    for week in range(1, through_week + 1):
        for a, b in _pairs(matchups_for(week)):
            for x in (a, b):
                pf[x["roster_id"]] += x["points"]
                scores[x["roster_id"]].append(x["points"])
            wins[(a if a["points"] > b["points"] else b)["roster_id"]] += 1

    mu = {r: statistics.mean(s) for r, s in scores.items()}
    sd = {r: statistics.stdev(s) for r, s in scores.items()}
    schedule = [
        [(a["roster_id"], b["roster_id"]) for a, b in _pairs(matchups_for(week))]
        for week in range(through_week + 1, last_reg_week + 1)
    ]
    return rids, wins, pf, mu, sd, schedule


def simulate(matchups_for, rosters: list[dict], league: dict, through_week: int) -> dict[int, dict]:
    """roster_id -> {"win": (playoff_pct, bye_pct), "loss": (...), "all": (...),
    "p_win": pct} for the week after `through_week`."""
    playoff_teams = league["settings"]["playoff_teams"]
    rids, wins, pf, mu, sd, schedule = _season_state(matchups_for, rosters, league, through_week)
    if not schedule:
        return {}

    rng = random.Random(SEED)
    # counts[rid][cond] = [sims, made_playoffs, got_bye]
    counts = {r: {k: [0, 0, 0] for k in ("all", "win", "loss")} for r in rids}
    for _ in range(SIMULATIONS):
        w, p, first = dict(wins), dict(pf), {}
        for k, week in enumerate(schedule):
            s = {r: rng.gauss(mu[r], sd[r]) for r in rids}
            for r in rids:
                p[r] += s[r]
            for i, j in week:
                winner, loser = (i, j) if s[i] > s[j] else (j, i)
                w[winner] += 1
                if k == 0:
                    first[winner], first[loser] = "win", "loss"
        order = sorted(rids, key=lambda r: (w[r], p[r]), reverse=True)
        for pos, r in enumerate(order):
            for cond in ("all", first.get(r, "all")):
                c = counts[r][cond]
                c[0] += 1
                c[1] += pos < playoff_teams
                c[2] += pos < BYE_SPOTS

    def pct(c):
        return (100 * c[1] / c[0], 100 * c[2] / c[0]) if c[0] else (None, None)

    return {
        r: {
            "all": pct(counts[r]["all"]),
            "win": pct(counts[r]["win"]),
            "loss": pct(counts[r]["loss"]),
            "p_win": 100 * counts[r]["win"][0] / SIMULATIONS,
        }
        for r in rids
    }


def _fmt(p: float | None) -> str:
    if p is None:
        return "—"
    if p >= 99.95:
        return "100%"
    if p >= 99.5:
        return ">99%"
    if p == 0:
        return "0%"
    if p < 0.05:
        return "<0.1%"
    if p < 1:
        return f"{p:.1f}%"
    return f"{p:.0f}%"


def _outcome(label: str, cls: str, odds: tuple) -> str:
    playoff, bye = odds
    width = 0 if playoff is None else max(0.0, min(100.0, playoff))
    return (
        f'<div class="odds-outcome {cls}">'
        f'<div class="odds-outcome-label">{label}</div>'
        f'<div class="odds-outcome-main"><span class="odds-pct">{_fmt(playoff)}</span>'
        f'<span class="odds-pct-label">playoffs</span></div>'
        f'<div class="odds-bar"><span style="width:{width:.1f}%"></span></div>'
        f'<div class="odds-outcome-bye"><span>{_fmt(bye)}</span> bye</div>'
        f'</div>'
    )


def render_playoff_odds_section(
    odds: dict[int, dict], team_lookup: dict, opponents: dict, records: dict | None, week: int,
    min_pct: float = 0.1, long_shot_pct: float = 10.0,
) -> str:
    """One card per team that still has a realistic shot (any chance above
    `min_pct`), ordered by overall playoff odds; everyone else gets listed
    on one line at the bottom."""
    if not odds:
        return ""
    rid_to_username = {v["roster_id"]: k for k, v in team_lookup.items()}
    ranked = sorted(odds, key=lambda r: (odds[r]["all"][0] or 0, odds[r]["all"][1] or 0), reverse=True)

    cards, long_shots, out = [], [], []
    for rid in ranked:
        username = rid_to_username.get(rid)
        info = team_lookup.get(username, {})
        nickname = info.get("nickname", username or "?")
        o = odds[rid]
        if (o["win"][0] or 0) < min_pct and (o["loss"][0] or 0) < min_pct:
            out.append(nickname)
            continue
        opp = team_lookup.get(opponents.get(username), {}).get("nickname")
        record = (records or {}).get(username, "")
        swing = (o["win"][0] or 0) - (o["loss"][0] or 0)
        swing_html = (
            f'<span class="odds-swing">{swing:.0f}% swing</span>' if swing >= 1 else ""
        )
        target = cards if (o["all"][0] or 0) >= long_shot_pct else long_shots
        target.append(
            '<div class="odds-card">'
            '<div class="odds-card-head">'
            f'{render_avatar(info.get("avatar_url"), nickname, "avatar-sm")}'
            '<div class="odds-card-id">'
            f'<span class="odds-card-name">{esc(nickname)}</span>'
            f'<span class="odds-card-meta">{esc(record)}'
            + (f' · vs {esc(opp)}' if opp else "")
            + '</span></div>'
            f'{swing_html}'
            '</div>'
            '<div class="odds-outcomes">'
            f'{_outcome("Win", "odds-win", o["win"])}'
            f'{_outcome("Loss", "odds-loss", o["loss"])}'
            '</div>'
            '</div>'
        )

    out_html = (
        f'<p class="odds-footnote"><strong>Effectively eliminated:</strong> {esc(", ".join(out))}</p>'
        if out else ""
    )
    long_html = (
        '<details class="odds-more">'
        f'<summary>Long shots ({len(long_shots)}) <span>under {long_shot_pct:.0f}% overall</span></summary>'
        f'<div class="odds-grid">{"".join(long_shots)}</div>'
        '</details>'
        if long_shots else ""
    )
    return f"""
    <section class="brief-section">
      <h2 class="brief-title">Week {week} Playoff Odds</h2>
      <p class="odds-intro">What a win or a loss this week does to each team's chances of making the playoffs (top 6) and getting a first-round bye (top 2). Based on {SIMULATIONS:,} simulations of the rest of the regular season using each team's 2026 scoring.</p>
      <div class="odds-grid">{"".join(cards)}</div>
      {long_html}
      {out_html}
    </section>"""


# --------------------------------------------------------------------------
# Full postseason: the rest of the regular season, then both brackets.
#
# Bracket rules match how Sleeper ran this league in 2025 (checked against
# that season's winners_bracket / losers_bracket):
# - Winners bracket: seeds 1-2 get byes, round 1 is 3v6 and 4v5, then it
#   reseeds - the 1 seed plays the lowest remaining seed.
# - Toilet bowl: every non-playoff team, seeded worst-first (worst record is
#   toilet seed 1). Round 1 is 1v8, 2v7, 3v6, 4v5 and the LOSER advances;
#   it reseeds the same way, and whoever loses all three finishes last.


def _play(rng, mu, sd, a, b):
    """(winner, loser) of one simulated game."""
    return (a, b) if rng.gauss(mu[a], sd[a]) > rng.gauss(mu[b], sd[b]) else (b, a)


def simulate_postseason(matchups_for, rosters: list[dict], league: dict, through_week: int) -> dict[int, dict]:
    """roster_id -> {"playoffs", "bye", "final", "champ", "last"} (percents)
    plus "seeds" ({seed: pct}), simulating every remaining regular-season
    week and then both brackets."""
    playoff_teams = league["settings"]["playoff_teams"]
    rids, wins, pf, mu, sd, schedule = _season_state(matchups_for, rosters, league, through_week)
    if playoff_teams != 6 or len(rids) - playoff_teams != 8:
        return {}  # the bracket shapes below are specific to a 6 + 8 split

    rng = random.Random(SEED)
    keys = ("playoffs", "bye", "final", "champ", "last")
    counts = {r: dict.fromkeys(keys, 0) for r in rids}
    seed_counts = {r: {} for r in rids}

    for _ in range(SIMULATIONS):
        w, p = dict(wins), dict(pf)
        for week in schedule:
            s = {r: rng.gauss(mu[r], sd[r]) for r in rids}
            for r in rids:
                p[r] += s[r]
            for i, j in week:
                w[i if s[i] > s[j] else j] += 1
        order = sorted(rids, key=lambda r: (w[r], p[r]), reverse=True)
        seed = {r: pos + 1 for pos, r in enumerate(order)}
        for r in rids:
            seed_counts[r][seed[r]] = seed_counts[r].get(seed[r], 0) + 1
        for r in order[:playoff_teams]:
            counts[r]["playoffs"] += 1
        for r in order[:BYE_SPOTS]:
            counts[r]["bye"] += 1

        # Winners bracket
        s1, s2, s3, s4, s5, s6 = order[:6]
        alive = sorted([_play(rng, mu, sd, s3, s6)[0], _play(rng, mu, sd, s4, s5)[0]], key=seed.get)
        f1 = _play(rng, mu, sd, s1, alive[1])[0]
        f2 = _play(rng, mu, sd, s2, alive[0])[0]
        counts[f1]["final"] += 1
        counts[f2]["final"] += 1
        counts[_play(rng, mu, sd, f1, f2)[0]]["champ"] += 1

        # Toilet bowl (losers advance)
        tb = order[playoff_teams:][::-1]
        while len(tb) > 1:
            tb = [_play(rng, mu, sd, tb[i], tb[-1 - i])[1] for i in range(len(tb) // 2)]
            tb.sort(key=lambda r: -seed[r])  # reseed: worst team stays toilet seed 1
        counts[tb[0]]["last"] += 1

    return {
        r: {
            **{k: 100 * v / SIMULATIONS for k, v in counts[r].items()},
            "seeds": {s: 100 * n / SIMULATIONS for s, n in sorted(seed_counts[r].items())},
        }
        for r in rids
    }


def _seed_range(seeds: dict[int, float]) -> str:
    """'Locked 1 seed', or the range of seeds that show up >=1% of the time."""
    likely = [s for s, pct in seeds.items() if pct >= 1]
    if len(likely) == 1:
        return f"Locked {likely[0]} seed"
    return f"Seed {min(likely)}–{max(likely)}"


def _postseason_row(info: dict, nickname: str, meta: str, pct: float, sub: str = "") -> str:
    return (
        '<div class="post-row">'
        f'{render_avatar(info.get("avatar_url"), nickname, "avatar-sm")}'
        '<div class="post-row-id">'
        f'<span class="odds-card-name">{esc(nickname)}</span>'
        f'<span class="odds-card-meta">{esc(meta)}</span>'
        '</div>'
        '<div class="post-row-stat">'
        f'<span class="post-row-pct">{_fmt(pct)}</span>'
        f'<div class="odds-bar"><span style="width:{max(0.0, min(100.0, pct)):.1f}%"></span></div>'
        + (f'<span class="post-row-sub">{esc(sub)}</span>' if sub else "")
        + '</div></div>'
    )


def render_postseason_section(odds: dict[int, dict], team_lookup: dict, records: dict | None, week: int) -> str:
    """Two panels: title odds for every team still alive for the playoffs,
    and last-place odds for every team that could land in the toilet bowl."""
    if not odds:
        return ""
    rid_to_username = {v["roster_id"]: k for k, v in team_lookup.items()}

    def ident(rid):
        username = rid_to_username.get(rid)
        info = team_lookup.get(username, {})
        meta = " · ".join(x for x in ((records or {}).get(username, ""), _seed_range(odds[rid]["seeds"])) if x)
        return info, info.get("nickname", username or "?"), meta

    title_rows = []
    for rid in sorted(odds, key=lambda r: (odds[r]["champ"], odds[r]["playoffs"]), reverse=True):
        o = odds[rid]
        if o["playoffs"] < 0.05:
            continue
        sub = (
            f'Makes the final {_fmt(o["final"])}' if o["playoffs"] >= 99.95
            else f'Makes playoffs {_fmt(o["playoffs"])}'
        )
        title_rows.append(_postseason_row(*ident(rid), o["champ"], sub))

    last_rows = []
    for rid in sorted(odds, key=lambda r: odds[r]["last"], reverse=True):
        o = odds[rid]
        if o["last"] < 0.05:
            continue
        last_rows.append(_postseason_row(*ident(rid), o["last"]))

    return f"""
    <section class="brief-section">
      <h2 class="brief-title">Postseason Odds</h2>
      <p class="odds-intro">With one week left, Sleeper already lists each team's exact routes into the playoffs. These are the odds for the rest of the way: winning the championship, and losing all three toilet bowl games to finish last. Based on {SIMULATIONS:,} simulations of week {week} and both brackets, using each team's 2026 scoring.</p>
      <div class="post-panels">
        <div class="post-panel post-panel-title">
          <h3 class="post-panel-title-text">Win the championship</h3>
          {"".join(title_rows)}
        </div>
        <div class="post-panel post-panel-last">
          <h3 class="post-panel-title-text">Finish last</h3>
          {"".join(last_rows)}
        </div>
      </div>
    </section>"""


# --------------------------------------------------------------------------
# Bracket odds: the regular season is over, so the seeds are final and only
# the brackets are left to simulate. Same bracket rules as above (reseeding
# winners bracket, losers-advance toilet bowl), round by round.


def simulate_brackets(matchups_for, rosters: list[dict], league: dict, through_week: int) -> dict:
    """{"teams": {roster_id: {...percents...}}, "finals": [((a, b), pct), ...],
    "last_games": [((a, b), pct), ...]}.

    Winners-bracket teams get "seed", "semis" (won round 1, or 100 for a
    bye), "final" and "champ"; toilet-bowl teams get "toilet_seed", "lose_r1",
    "last_game" (lost the first two) and "last"."""
    playoff_teams = league["settings"]["playoff_teams"]
    rids, wins, pf, mu, sd, schedule = _season_state(matchups_for, rosters, league, through_week)
    if schedule or playoff_teams != 6 or len(rids) - playoff_teams != 8:
        return {}  # only once the regular season is complete, 6 + 8 split

    order = sorted(rids, key=lambda r: (wins[r], pf[r]), reverse=True)
    seed = {r: pos + 1 for pos, r in enumerate(order)}
    bracket, toilet = order[:playoff_teams], order[playoff_teams:][::-1]

    rng = random.Random(SEED)
    counts = {r: {} for r in rids}
    finals, last_games = {}, {}

    def bump(r, key):
        counts[r][key] = counts[r].get(key, 0) + 1

    for _ in range(SIMULATIONS):
        s1, s2, s3, s4, s5, s6 = bracket
        alive = sorted([_play(rng, mu, sd, s3, s6)[0], _play(rng, mu, sd, s4, s5)[0]], key=seed.get)
        for r in alive:
            bump(r, "semis")
        f1 = _play(rng, mu, sd, s1, alive[1])[0]
        f2 = _play(rng, mu, sd, s2, alive[0])[0]
        for r in (f1, f2):
            bump(r, "final")
        pair = tuple(sorted((f1, f2), key=seed.get))
        finals[pair] = finals.get(pair, 0) + 1
        bump(_play(rng, mu, sd, f1, f2)[0], "champ")

        tb, rnd = list(toilet), 0
        while len(tb) > 1:
            if len(tb) == 2:
                pair = tuple(sorted(tb, key=lambda r: -seed[r]))
                last_games[pair] = last_games.get(pair, 0) + 1
            tb = [_play(rng, mu, sd, tb[i], tb[-1 - i])[1] for i in range(len(tb) // 2)]
            tb.sort(key=lambda r: -seed[r])  # reseed: worst team stays toilet seed 1
            rnd += 1
            for r in tb:
                bump(r, {1: "lose_r1", 2: "last_game", 3: "last"}[rnd])

    def pct(n):
        return 100 * n / SIMULATIONS

    teams = {}
    for r in bracket:
        c = counts[r]
        teams[r] = {
            "seed": seed[r],
            "semis": 100.0 if seed[r] <= BYE_SPOTS else pct(c.get("semis", 0)),
            "final": pct(c.get("final", 0)),
            "champ": pct(c.get("champ", 0)),
        }
    for i, r in enumerate(toilet):
        c = counts[r]
        teams[r] = {
            "seed": seed[r],
            "toilet_seed": i + 1,
            "lose_r1": pct(c.get("lose_r1", 0)),
            "last_game": pct(c.get("last_game", 0)),
            "last": pct(c.get("last", 0)),
        }
    return {
        "teams": teams,
        "finals": sorted(((p, pct(n)) for p, n in finals.items()), key=lambda x: -x[1]),
        "last_games": sorted(((p, pct(n)) for p, n in last_games.items()), key=lambda x: -x[1]),
    }


def _bracket_row(info: dict, nickname: str, meta: str, cells: list[tuple[str, float | None]], highlight: int) -> str:
    """One team row: avatar + name, then a pct cell per round. `cells` is
    [(label, pct or None for a bye)]; the cell at index `highlight` (the
    headline number for that bracket) gets a bar."""
    cell_html = []
    for i, (label, p) in enumerate(cells):
        if p is None:
            value = '<span class="bracket-bye">BYE</span>'
        else:
            value = f'<span class="bracket-pct">{_fmt(p)}</span>'
        bar = (
            f'<div class="odds-bar"><span style="width:{max(0.0, min(100.0, p or 0)):.1f}%"></span></div>'
            if i == highlight else ""
        )
        cls = "bracket-cell bracket-cell-main" if i == highlight else "bracket-cell"
        cell_html.append(f'<div class="{cls}" data-label="{esc(label)}">{value}{bar}</div>')
    return (
        '<div class="bracket-row">'
        f'{render_avatar(info.get("avatar_url"), nickname, "avatar-sm")}'
        '<div class="post-row-id">'
        f'<span class="odds-card-name">{esc(nickname)}</span>'
        f'<span class="odds-card-meta">{esc(meta)}</span>'
        '</div>'
        f'{"".join(cell_html)}'
        '</div>'
    )


def _bracket_head(labels: list[str]) -> str:
    cells = "".join(f'<div class="bracket-cell bracket-head-cell">{esc(l)}</div>' for l in labels)
    return f'<div class="bracket-row bracket-head"><div class="bracket-head-spacer"></div>{cells}</div>'


def render_bracket_section(odds: dict, team_lookup: dict, records: dict | None, week: int) -> str:
    """Two panels - the championship bracket and the toilet bowl - with
    each team's odds of getting through every round, plus the most likely
    title game and last-place game."""
    if not odds:
        return ""
    rid_to_username = {v["roster_id"]: k for k, v in team_lookup.items()}
    teams = odds["teams"]

    def ident(rid):
        username = rid_to_username.get(rid)
        info = team_lookup.get(username, {})
        return info, info.get("nickname", username or "?"), (records or {}).get(username, "")

    def short(rid):
        return ident(rid)[1]

    title_rows, toilet_rows = [], []
    for rid in sorted((r for r in teams if "champ" in teams[r]), key=lambda r: teams[r]["seed"]):
        o = teams[rid]
        info, nickname, record = ident(rid)
        meta = " · ".join(x for x in (f'{o["seed"]} seed', record) if x)
        semis = None if o["seed"] <= BYE_SPOTS else o["semis"]
        title_rows.append(_bracket_row(
            info, nickname, meta,
            [(f"Week {week}", semis), ("Final", o["final"]), ("Champion", o["champ"])], 2,
        ))
    for rid in sorted((r for r in teams if "last" in teams[r]), key=lambda r: teams[r]["toilet_seed"]):
        o = teams[rid]
        info, nickname, record = ident(rid)
        meta = " · ".join(x for x in (f'Toilet seed {o["toilet_seed"]}', record) if x)
        toilet_rows.append(_bracket_row(
            info, nickname, meta,
            [(f"Lose wk {week}", o["lose_r1"]), ("Last-place game", o["last_game"]), ("Finish last", o["last"])], 2,
        ))

    def pair_note(label, pairs):
        if not pairs:
            return ""
        (a, b), p = pairs[0]
        return f'<p class="bracket-note"><strong>{label}:</strong> {esc(short(a))} vs {esc(short(b))} ({_fmt(p)})</p>'

    return f"""
    <section class="brief-section">
      <h2 class="brief-title">Bracket Odds</h2>
      <p class="odds-intro">The seeds are set, so all that's left is the brackets. These are each team's odds of getting through every round: winning the title, or losing all three toilet bowl games to finish last (in the toilet bowl, the loser advances). Based on {SIMULATIONS:,} simulations of both brackets using each team's 2026 scoring.</p>
      <div class="post-panels">
        <div class="post-panel post-panel-title">
          <h3 class="post-panel-title-text">Championship bracket</h3>
          {_bracket_head([f"Week {week}", "Final", "Title"])}
          {"".join(title_rows)}
          {pair_note("Most likely final", odds["finals"])}
        </div>
        <div class="post-panel post-panel-last">
          <h3 class="post-panel-title-text">Toilet bowl</h3>
          {_bracket_head([f"Lose wk {week}", "Last game", "Last"])}
          {"".join(toilet_rows)}
          {pair_note("Most likely last-place game", odds["last_games"])}
        </div>
      </div>
    </section>"""
