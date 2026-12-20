"""
Builds the "All-Time Regular Season" brief: every manager's combined
regular-season record, all-play record, points for, and points against
across every season of the league.

Walks back through previous_league_id from the current league. Earlier
seasons count all of their regular-season weeks; the current season counts
only weeks 1..through_week, so a page shows the totals as they stood when
its report was written. Managers are matched across seasons by owner_id
(config/league.yaml), so a renamed team still adds up to one row.
"""

from __future__ import annotations

from generate import USERNAME_TO_FIRST_NAME, esc, render_avatar


def _pairs(matchups: list[dict]) -> list[list[dict]]:
    by_matchup: dict[int, list[dict]] = {}
    for m in matchups:
        by_matchup.setdefault(m["matchup_id"], []).append(m)
    return [v for v in by_matchup.values() if len(v) == 2]


def compute(client, config: dict, league: dict, matchups_for, through_week: int) -> dict:
    """{"seasons": [..oldest first..], "teams": {username: {...}}}"""
    owner_to_username = config["teams"]["ids"]
    teams: dict[str, dict] = {}
    seasons: list[str] = []

    current = league
    while current:
        season = current["season"]
        last_reg_week = current["settings"]["playoff_week_start"] - 1
        is_current = current["league_id"] == league["league_id"]
        weeks = range(1, (through_week if is_current else last_reg_week) + 1)
        rid_to_owner = {
            r["roster_id"]: r["owner_id"] for r in client.get(f"league/{current['league_id']}/rosters")
        }

        week_scores = []
        for w in weeks:
            matchups = matchups_for(w) if is_current else client.get(f"league/{current['league_id']}/matchups/{w}")
            games = _pairs(matchups)
            scores = {x["roster_id"]: x.get("points") or 0.0 for g in games for x in g}
            week_scores.append(scores)
            for a, b in games:
                for x, y in ((a, b), (b, a)):
                    username = owner_to_username.get(rid_to_owner.get(x["roster_id"]))
                    if username is None:
                        continue
                    t = teams.setdefault(username, dict.fromkeys(
                        ("w", "l", "t", "ap_w", "ap_l", "ap_t", "pf", "pa"), 0))
                    xp, yp = x.get("points") or 0.0, y.get("points") or 0.0
                    t["pf"] += xp
                    t["pa"] += yp
                    t["w" if xp > yp else "l" if xp < yp else "t"] += 1

        for scores in week_scores:
            for rid, pts in scores.items():
                username = owner_to_username.get(rid_to_owner.get(rid))
                if username is None:
                    continue
                t = teams[username]
                for other, opts in scores.items():
                    if other == rid:
                        continue
                    t["ap_w" if pts > opts else "ap_l" if pts < opts else "ap_t"] += 1

        seasons.append(season)
        prev_id = current.get("previous_league_id")
        current = client.get(f"league/{prev_id}") if prev_id and prev_id != "0" else None

    return {"seasons": sorted(seasons), "teams": teams}


def _record(w: int, l: int, t: int) -> str:
    return f"{w}-{l}-{t}" if t else f"{w}-{l}"


def render_section(data: dict, team_lookup: dict) -> str:
    teams = data["teams"]
    if not teams:
        return ""

    def ap_pct(t):
        games = t["ap_w"] + t["ap_l"] + t["ap_t"]
        return (t["ap_w"] + 0.5 * t["ap_t"]) / games if games else 0.0

    max_pf = max(t["pf"] for t in teams.values())
    max_pa = max(t["pa"] for t in teams.values())
    rows = []
    for i, (username, t) in enumerate(sorted(teams.items(), key=lambda kv: ap_pct(kv[1]), reverse=True), 1):
        info = team_lookup.get(username, {})
        nickname = info.get("nickname", username)
        first = USERNAME_TO_FIRST_NAME.get(username, username)
        pf_cls = ' class="all-time-max"' if t["pf"] == max_pf else ""
        pa_cls = ' class="all-time-max"' if t["pa"] == max_pa else ""
        rows.append(
            "<tr>"
            f"<td>{i}</td>"
            f'<td class="review-team">{render_avatar(info.get("avatar_url"), nickname, "avatar-sm")}'
            f'<span>{esc(first)}<span class="all-time-nick">{esc(nickname)}</span></span></td>'
            f'<td>{_record(t["w"], t["l"], t["t"])}</td>'
            f'<td>{_record(t["ap_w"], t["ap_l"], t["ap_t"])}</td>'
            f"<td>{ap_pct(t):.3f}</td>"
            f'<td{pf_cls}>{t["pf"]:,.2f}</td>'
            f'<td{pa_cls}>{t["pa"]:,.2f}</td>'
            "</tr>"
        )

    seasons = data["seasons"]
    span = f"{seasons[0]}–{seasons[-1]}" if len(seasons) > 1 else seasons[0]
    return f"""
    <section class="brief-section">
      <h2 class="brief-title">All-Time Regular Season ({esc(span)})</h2>
      <p class="odds-intro">Every regular-season game since the league started, all {len(seasons)} seasons combined. All-play is each manager's record if they had played every other team every week, and the list is sorted by all-play win percentage. Playoff and toilet bowl games aren't included.</p>
      <div class="review-table-wrap"><table class="review-table all-time-table">
        <thead><tr><th>#</th><th>Manager</th><th>Record</th><th>All-play</th><th>All-play %</th><th>PF</th><th>PA</th></tr></thead>
        <tbody>{"".join(rows)}</tbody>
      </table></div>
    </section>"""
