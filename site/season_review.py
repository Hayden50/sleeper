"""
Builds the "Regular Season in Review" brief shown once the regular season
is over: a luck table, a schedule-swap heatmap, and a few superlatives.

Everything comes from the weekly matchup data generate.py already fetched
(each team's score, starters, and every rostered player's points that week)
plus the cached player catalog for positions. No extra API calls.

- All-play: each week, a team "plays" all 13 other teams; expected wins is
  the all-play win rate times the 14 games actually played. Luck is actual
  wins minus expected wins.
- Lineup efficiency: actual points / best possible lineup from that week's
  roster, in hindsight. "Lineup losses" are losses where the team's best
  possible lineup would have outscored what the opponent actually put up.
- Schedule swap: team A's record if it had played team B's schedule
  (A's own weekly scores against B's opponents; when B's opponent was A
  itself, A plays B instead).
"""

from __future__ import annotations

import statistics

from generate import FIRST_NAME_TO_USERNAME, USERNAME_TO_FIRST_NAME, esc, render_avatar

FLEX_MAP = {
    "FLEX": {"RB", "WR", "TE"},
    "SUPER_FLEX": {"QB", "RB", "WR", "TE"},
    "REC_FLEX": {"WR", "TE"},
    "WRRB_FLEX": {"WR", "RB"},
}
NON_POSITION_SLOTS = {"BN", "IR", "TAXI"}


def _pairs(matchups: list[dict]) -> list[list[dict]]:
    by_matchup: dict[int, list[dict]] = {}
    for m in matchups:
        by_matchup.setdefault(m["matchup_id"], []).append(m)
    return [v for v in by_matchup.values() if len(v) == 2]


def _position(pid: str, players: dict) -> str | None:
    p = players.get(pid)
    if p:
        return p.get("position")
    return "DEF" if not pid.isdigit() else None  # team defenses are keyed by abbreviation


def best_lineup_points(roster_positions: list[str], entry: dict, players: dict) -> float:
    """Best possible score from everyone on the roster that week. Slots fill
    from narrowest to widest eligibility (QB/RB/WR/TE/K/DEF, then FLEX, then
    SUPER_FLEX), which is optimal because each wider slot's eligible set
    contains the narrower ones."""
    pts = entry.get("players_points") or {}
    slots = [s for s in roster_positions if s not in NON_POSITION_SLOTS]
    slots.sort(key=lambda s: len(FLEX_MAP.get(s, {s})))
    available = set(entry.get("players") or [])
    total = 0.0
    for slot in slots:
        eligible = FLEX_MAP.get(slot, {slot})
        candidates = [p for p in available if _position(p, players) in eligible]
        if not candidates:
            continue
        best = max(candidates, key=lambda p: pts.get(p, 0.0))
        available.discard(best)
        total += pts.get(best, 0.0)
    return total


def compute(matchups_for, league: dict, through_week: int, team_lookup: dict, players: dict) -> dict:
    rid_to_username = {v["roster_id"]: k for k, v in team_lookup.items()}
    rids = sorted(rid_to_username)
    weeks = range(1, through_week + 1)
    roster_positions = league["roster_positions"]

    score = {w: {} for w in weeks}
    best = {w: {} for w in weeks}
    opp = {w: {} for w in weeks}
    entries = {w: {} for w in weeks}
    for w in weeks:
        for a, b in _pairs(matchups_for(w)):
            for x, y in ((a, b), (b, a)):
                r = x["roster_id"]
                score[w][r] = x.get("points") or 0.0
                best[w][r] = best_lineup_points(roster_positions, x, players)
                opp[w][r] = y["roster_id"]
                entries[w][r] = x

    teams = {}
    for r in rids:
        wins = sum(score[w][r] > score[w][opp[w][r]] for w in weeks)
        all_play = sum(score[w][r] > score[w][o] for w in weeks for o in rids if o != r)
        games = len(weeks) * (len(rids) - 1)
        expected = all_play / (len(rids) - 1)
        actual_pts = sum(score[w][r] for w in weeks)
        best_pts = sum(best[w][r] for w in weeks)
        lineup_losses = sum(
            score[w][r] < score[w][opp[w][r]] < best[w][r] for w in weeks
        )
        teams[r] = {
            "username": rid_to_username[r],
            "wins": wins,
            "losses": len(weeks) - wins,
            "all_play": (all_play, games - all_play),
            "expected": expected,
            "luck": wins - expected,
            "efficiency": 100 * actual_pts / best_pts if best_pts else 0.0,
            "bench_left": best_pts - actual_pts,
            "lineup_losses": lineup_losses,
            "pf": actual_pts,
        }

    swap = {}
    for a in rids:
        for b in rids:
            n = 0
            for w in weeks:
                o = opp[w][b]
                if o == a:
                    o = b
                n += score[w][a] > score[w][o]
            swap[(a, b)] = n

    # Superlatives
    all_scores = [(score[w][r], w, r) for w in weeks for r in rids]
    games_list = [
        (abs(score[w][a] - score[w][opp[w][a]]), w, a, opp[w][a])
        for w in weeks for a in rids if score[w][a] > score[w][opp[w][a]]
    ]
    starter_games, bench_games = [], []
    for w in weeks:
        for r, e in entries[w].items():
            pts = e.get("players_points") or {}
            starters = set(e.get("starters") or [])
            for pid in e.get("players") or []:
                row = (pts.get(pid, 0.0), w, r, pid)
                (starter_games if pid in starters else bench_games).append(row)

    def player_name(pid):
        p = players.get(pid) or {}
        return p.get("full_name") or pid

    hi = max(all_scores)
    lo = min(all_scores)
    close = min(games_list)
    blowout = max(games_list)
    top_player = max(starter_games)
    top_bench = max(bench_games)
    superlatives = [
        ("Highest score", f"{hi[0]:.2f}", hi[2], f"Week {hi[1]}"),
        ("Lowest score", f"{lo[0]:.2f}", lo[2], f"Week {lo[1]}"),
        ("Closest game", f"{close[0]:.2f}", close[2], f"Week {close[1]} win over {{{close[3]}}}"),
        ("Biggest blowout", f"{blowout[0]:.2f}", blowout[2], f"Week {blowout[1]} win over {{{blowout[3]}}}"),
        ("Best starter game", f"{top_player[0]:.1f}", top_player[2], f"{player_name(top_player[3])}, week {top_player[1]}"),
        ("Best game on a bench", f"{top_bench[0]:.1f}", top_bench[2], f"{player_name(top_bench[3])}, week {top_bench[1]}"),
    ]

    return {"teams": teams, "swap": swap, "superlatives": superlatives, "weeks": len(weeks)}


def _fmt_signed(x: float) -> str:
    return f"{x:+.1f}" if round(x, 1) != 0 else "0.0"


def render_section(data: dict, team_lookup: dict, standings_order: list[int]) -> str:
    teams = data["teams"]
    if not teams:
        return ""

    def nickname(r):
        return team_lookup.get(teams[r]["username"], {}).get("nickname", teams[r]["username"])

    def first(r):
        return USERNAME_TO_FIRST_NAME.get(teams[r]["username"], nickname(r))

    def avatar(r):
        info = team_lookup.get(teams[r]["username"], {})
        return render_avatar(info.get("avatar_url"), nickname(r), "avatar-sm")

    # ---- luck table
    rows = []
    for r in sorted(teams, key=lambda r: teams[r]["luck"], reverse=True):
        t = teams[r]
        luck_cls = "luck-pos" if t["luck"] >= 0.5 else "luck-neg" if t["luck"] <= -0.5 else ""
        rows.append(
            "<tr>"
            f'<td class="review-team">{avatar(r)}<span>{esc(nickname(r))}</span></td>'
            f'<td>{t["wins"]}-{t["losses"]}</td>'
            f'<td>{t["all_play"][0]}-{t["all_play"][1]}</td>'
            f'<td>{t["expected"]:.1f}</td>'
            f'<td class="{luck_cls}">{_fmt_signed(t["luck"])}</td>'
            f'<td>{t["efficiency"]:.1f}%</td>'
            f'<td>{t["lineup_losses"]}</td>'
            "</tr>"
        )
    luck_html = (
        '<div class="review-table-wrap"><table class="review-table">'
        "<thead><tr><th>Team</th><th>Record</th><th>All-play</th><th>Exp. wins</th>"
        "<th>Luck</th><th>Lineup eff.</th><th>Lineup losses</th></tr></thead>"
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )

    # ---- schedule swap heatmap (rows/cols in final standings order)
    swap = data["swap"]
    n_weeks = data["weeks"]
    head = "".join(f'<th class="swap-col" title="{esc(nickname(c))}\'s schedule">{esc(first(c))}</th>' for c in standings_order)
    body = []
    for a in standings_order:
        cells = []
        for b in standings_order:
            w = swap[(a, b)]
            # 0 wins -> transparent, all wins -> full accent
            alpha = w / n_weeks
            own = " swap-own" if a == b else ""
            cells.append(
                f'<td class="swap-cell{own}" style="--heat:{alpha:.2f}" '
                f'title="{esc(nickname(a))} with {esc(nickname(b))}\'s schedule: {w}-{n_weeks - w}">{w}</td>'
            )
        n_good = sum(swap[(a, b)] >= 8 for b in standings_order)
        body.append(
            f'<tr><th class="swap-row">{esc(first(a))}</th>{"".join(cells)}'
            f'<td class="swap-sum">{n_good}</td></tr>'
        )
    swap_html = (
        '<div class="review-table-wrap"><table class="swap-table">'
        f'<thead><tr><th class="swap-corner">Team ↓ / Schedule →</th>{head}<th class="swap-sum-head" title="Schedules that give this team 8+ wins">8+ wins</th></tr></thead>'
        f'<tbody>{"".join(body)}</tbody></table></div>'
    )

    # ---- superlatives
    cards = []
    for label, value, r, detail in data["superlatives"]:
        # detail may reference another team as {roster_id}
        for other in teams:
            detail = detail.replace("{" + str(other) + "}", nickname(other))
        cards.append(
            '<div class="superlative">'
            f'<div class="superlative-label">{esc(label)}</div>'
            f'<div class="superlative-value">{esc(value)}</div>'
            f'<div class="superlative-team">{avatar(r)}<span>{esc(nickname(r))}</span></div>'
            f'<div class="superlative-detail">{esc(detail)}</div>'
            '</div>'
        )

    return f"""
    <section class="brief-section">
      <h2 class="brief-title">Regular Season in Review</h2>
      <h3 class="review-subtitle">Luck and lineups</h3>
      <p class="odds-intro">All-play is every team's record if it had played all 13 other teams every week. Expected wins turns that into a 14-game record, and luck is actual wins minus expected wins. Lineup efficiency is points scored out of the best possible lineup each week (in hindsight), and lineup losses are losses where that best lineup would have outscored the opponent.</p>
      {luck_html}
      <h3 class="review-subtitle">Schedule swap</h3>
      <p class="odds-intro">Each row is a team's record if it had played the column team's schedule with its own weekly scores (the diagonal is the real record). Rows and columns are in final standings order. The last column counts how many of the 14 schedules get that team to 8 wins: every playoff team won at least 8 this year, and no 7-win team got in.</p>
      {swap_html}
      <h3 class="review-subtitle">Superlatives</h3>
      <div class="superlative-grid">{"".join(cards)}</div>
    </section>"""
