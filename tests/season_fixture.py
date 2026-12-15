"""Fictional season configuration for isolated PostgreSQL tests."""

import season_management as seasons


def prepare(gid, members, name, policy="standard", ceremony="manual"):
    current = seasons.preview(gid, members)
    number = current["cfg"].get("number", 1)
    cfg = dict(
        name=name,
        number=number,
        next_name=f"Season {number + 1}",
        next_number=number + 1,
        channel=12,
        end=2208988800,
        policy=policy,
        ceremony=ceremony,
    )
    if "start" in current["cfg"]:
        cfg.update(start=current["cfg"]["start"], end=current["cfg"]["end"])
    seasons.configure(gid, current["board"]["id"], current["revision"], cfg, 10)
    return seasons.preview(gid, members)["token"]
