"""A minimal public PCL card for an explicitly shared player."""
from html import escape

from pcl_ratings import rank_for_rating


def render(row):
    name, rating, wins, losses, *ratings = row
    stats = ratings.pop() if ratings and isinstance(ratings[-1], dict) else None
    captain = ""
    if stats:
        captain = f"<h2>Captain Stats</h2><div>Captain MMR<b>{stats['rating']:,}</b></div>"
        if "coins" in stats:
            captain += f"<div>PCL Coins<b>{stats['coins']:,}</b></div>"
        if stats["games"]:
            streak = stats["streak"]
            run = f"{abs(streak)}{'W' if streak > 0 else 'L'}" if streak else "—"
            captain += (
                f"<div>{stats['games']} GP · {stats['wins']}W / {stats['losses']}L"
                f"<b>{stats['rate']}% WR</b></div>"
                f"<div>Change {stats['rating'] - 1000:+,}<b>Streak {run}</b></div>"
            )
        else:
            captain += "<p>No drafts yet</p>"
    player = escape(name or "Player")
    rate = f"{wins/(wins+losses):.0%}" if wins+losses else "—"
    roles = "".join(
        f"<div>{role}<b>{value if value is not None else '—'}</b></div>"
        for role, value in zip(("Top", "Jungle", "Mid", "ADC", "Support"), ratings)
    )
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{player} · PCL</title>
<style>
body{{background:#131519;color:#f4f6fb;font:1rem/1.6 system-ui;margin:0;padding:6vh 1rem}}
main{{margin:auto;max-width:28rem;padding:2rem;border-radius:1rem;background:#20232a;
border-top:4px solid #19c6b2;overflow-wrap:anywhere}}
h1{{margin:.4rem 0;font-size:2rem}}h2{{font-size:1rem;margin-top:2rem}}
strong,small{{color:#69e7d4}}strong{{font-size:1.5rem}}
div{{display:flex;justify-content:space-between;border-top:1px solid #393e49;padding:.55rem 0}}
</style>
<main><small>PRIM CUSTOMS LEAGUE · CURRENT SEASON</small>
<h1>{player}</h1><strong>{rating} · {escape(rank_for_rating(rating))}</strong>
<p>{wins}W · {losses}L · {rate} win rate</p>
<h2>Role ratings</h2>{roles}{captain}</main></html>"""
