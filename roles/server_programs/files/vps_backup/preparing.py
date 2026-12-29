"""Gets the storage ready on the first run, and notices when the backups are gone."""

from vps_backup.state import State
from vps_backup.storage import Restic, StorageError

GONE = (
    "the backups that this server made at {address} have disappeared. Someone may have "
    "hidden them. Nothing was changed. See 'After an attack' in docs/setup.md"
)


def prepare(storage: Restic, state: State, address: str) -> bool:
    """Create the storage if it is new, and return whether it was.

    Example: prepare(storage, state, "s3:https://storage.example.com/web1")
    """
    found = storage.identity()
    known = state.storage(address)
    if known and found != known:
        raise StorageError(GONE.format(address=address))
    if found:
        state.remember_storage(address, found)
        return False
    storage.create()
    created = storage.identity()
    if created is None:
        raise StorageError(f"the new storage at {address} is empty after creating it")
    state.remember_storage(address, created)
    return True
