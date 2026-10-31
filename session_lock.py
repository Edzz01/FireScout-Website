import time

from database import db
from models import SystemLock


ACTIVE_SESSION_TIMEOUT = 300  # 5 minutes


def acquire_system_lock(user_id):

    now = time.time()

    lock = SystemLock.query.first()

    # No lock exists yet
    if lock is None:

        lock = SystemLock(
            user_id=user_id,
            last_seen=now
        )

        db.session.add(lock)
        db.session.commit()

        return True

    # Existing lock expired
    if now - lock.last_seen > ACTIVE_SESSION_TIMEOUT:

        lock.user_id = user_id
        lock.last_seen = now

        db.session.commit()

        return True

    # Same user is already using FireScout
    if lock.user_id == user_id:

        lock.last_seen = now

        db.session.commit()

        return True

    # Another user is using FireScout
    return False


def refresh_system_lock(user_id):

    lock = SystemLock.query.first()

    if lock is None:
        return False

    if lock.user_id != user_id:
        return False

    lock.last_seen = time.time()

    db.session.commit()

    return True


def release_system_lock(user_id):

    lock = SystemLock.query.first()

    if lock is None:
        return

    if lock.user_id == user_id:

        db.session.delete(lock)

        db.session.commit()
