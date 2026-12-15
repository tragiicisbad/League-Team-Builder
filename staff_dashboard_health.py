"""Process-local dashboard telemetry. Never include payloads, users or exception text."""
import asyncio
import json
import logging
import time
from uuid import uuid4

LOG = logging.getLogger("discord.pcl.staffpanel")
PREFIX = "pcl:staff:v1:"
DISPATCHED = "pcl.staffpanel.dispatched"
RECEIVED = "pcl.staffpanel.received"


class InteractionHealth:
    def __init__(self):
        self.last = {}

    def event(self, stage, *, ref=None, start=None, failure=False, error=None, scope="shared"):
        record = dict(event=stage, scope=scope, ref=str(ref or uuid4().hex[:12]), at=int(time.time()))
        if start is not None:
            record["ms"] = round((time.monotonic() - start)*1000)
        if error is not None:
            record["error"] = type(error).__name__
            code = getattr(error, "code", None)
            if isinstance(code, int):
                record["discord_code"] = code
        if failure:
            self.last["failure"] = record
        if scope == "shared":
            self.last[stage] = record
        LOG.log(logging.WARNING if failure else logging.INFO, json.dumps(record))

    def received(self, i):
        if RECEIVED not in i.extras:
            i.extras[RECEIVED] = time.monotonic()
            self.event("receipt", ref=i.id)

    async def observe(self, i):
        # discord.py schedules the callback and on_interaction independently.
        # This listener never responds or invokes a handler.
        if not (i.data or {}).get("custom_id", "").startswith(PREFIX):
            return
        self.received(i)
        if not i.extras.get(DISPATCHED):
            await asyncio.sleep(1)
            if not i.extras.get(DISPATCHED):
                self.event("dispatch_missing", ref=i.id, start=i.extras[RECEIVED], failure=True)

    def dispatch(self, i, scope):
        if scope == "shared" and hasattr(i, "extras"):
            i.extras[DISPATCHED] = True
            self.received(i)
        start = getattr(i, "extras", {}).get(RECEIVED, time.monotonic())
        self.event("dispatch", ref=i.id, start=start, scope=scope)
        return start

    def summary(self):
        lines = []
        for key, title in (("receipt", "Received"), ("dispatch", "Dispatched"), ("ack", "Acknowledged"),
                           ("success", "Completed"), ("failure", "Last failure")):
            row = self.last.get(key)
            if not row:
                lines.append(f"{title} · none observed")
                continue
            text = f"{title} · <t:{row['at']}:R>"
            if "ms" in row:
                text += f" · {row['ms']} ms"
            if key == "failure":
                text += f" · {row['scope']} {row['event']} {row.get('error', '')} · Ref {row['ref']}"
            lines.append(text)
        return "\n".join(lines)
