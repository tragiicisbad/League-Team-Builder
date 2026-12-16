"""One gateway owner for the single shared bot_queue_state row."""
import asyncio
import logging

from discord.ext import commands

from database import connect


# Session lock, two int32 keys. Never use a transaction-pooling connection.
KEY = (775408, 1)


def acquire(db):
    return db.execute("SELECT pg_try_advisory_lock(%s, %s)", KEY).fetchone()[0]


def owns(db):
    # Re-acquiring a held lock would increase the session lock count and
    # would allow a reconnect to resume with obsolete in-memory state.
    return db.execute("""SELECT EXISTS (
        SELECT 1 FROM pg_locks WHERE locktype='advisory' AND granted
        AND pid=pg_backend_pid() AND classid=%s AND objid=%s AND objsubid=2
    )""", KEY).fetchone()[0]


class QueueBot(commands.Bot):
    queue_owner = False

    async def start(self, token, *, reconnect=True):
        # Contenders wait before opening the gateway or any website endpoint.
        # Holding the session through disconnects also covers reconnects.
        db = await asyncio.to_thread(connect)
        try:
            db.autocommit = True
            waiting = False
            while not await asyncio.to_thread(acquire, db):
                if not waiting:
                    logging.warning("Queue worker standby: another session owns the queue")
                    waiting = True
                await asyncio.sleep(3)
            self.queue_owner = True
            logging.info("Queue worker acquired exclusive session")
            gateway = asyncio.create_task(super().start(token, reconnect=reconnect))
            try:
                while not gateway.done():
                    done, _ = await asyncio.wait([gateway], timeout=5)
                    if done:
                        break
                    if not await asyncio.wait_for(asyncio.to_thread(owns, db), 10):
                        raise RuntimeError("Queue worker ownership lost")
                await gateway
            finally:
                self.queue_owner = False
                if not gateway.done():
                    logging.warning("Queue worker stopping: session interrupted")
                    await self.close()
                    gateway.cancel()
                    await asyncio.gather(gateway, return_exceptions=True)
        finally:
            await asyncio.to_thread(db.close)
