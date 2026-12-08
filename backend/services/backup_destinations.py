"""Local Windows destinations; no cloud API, credentials, or scheduling."""
import json
import os
import shutil
from pathlib import Path
from uuid import uuid4
from contextlib import contextmanager


@contextmanager
def exclusive_file(path):
    """Deny Windows readers until writing/flushing finishes (including Dropbox)."""
    if os.name != 'nt':
        with Path(path).open('xb') as stream:
            yield stream
        return
    import ctypes
    import msvcrt
    from ctypes import wintypes
    create = ctypes.windll.kernel32.CreateFileW
    create.argtypes = [wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    handle = create(str(path), 0x40000000, 0, None, 1, 128, None)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError('exclusive_destination_unavailable')
    fd = msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
    with os.fdopen(fd, 'wb') as stream:
        yield stream


def directory(value):
    path = Path(value)
    if not value or not path.is_absolute():
        raise ValueError('absolute_directory_required')
    if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        raise ValueError('unsafe_directory')
    return path


def check(value, minimum=0):
    path = directory(value)
    if not path.is_dir():
        raise ValueError('directory_missing')
    free = shutil.disk_usage(path).free
    if free < minimum:
        raise ValueError('insufficient_disk_space')
    probe = path / ('.rm-write-check-' + uuid4().hex)
    try:
        with probe.open('xb') as stream:
            stream.write(b''); stream.flush(); os.fsync(stream.fileno())
    finally:
        probe.unlink(missing_ok=True)
    return free


def validate(profile):
    enabled = profile.get('secondary_enabled', False)
    if type(enabled) is not bool:
        raise ValueError('invalid_secondary_flag')
    value = profile.get('secondary_destination', '')
    if not value:
        if enabled:
            raise ValueError('secondary_destination_required')
        return
    secondary = directory(value).resolve()
    root = Path(profile['source_root'])
    protected = [Path(profile[k]) for k in ('destination', 'state_dir', 'restore_root')]
    protected += [root / 'backend/static', root / 'data/media/public']
    protected += [root / n for n in profile['files'] + profile['trees']]
    for path in protected:
        path = path.resolve()
        if secondary.is_relative_to(path) or path.is_relative_to(secondary):
            raise ValueError('secondary_overlaps_protected_path')


def suggestion():
    for base in (os.environ.get('LOCALAPPDATA'), os.environ.get('APPDATA')):
        if not base:
            continue
        path = Path(base) / 'Dropbox/info.json'
        try:
            if path.stat().st_size > 65536:
                continue
            data = json.loads(path.read_text(encoding='utf-8'))
            for account in ('personal', 'business'):
                folder = directory(data.get(account, {}).get('path', ''))
                if folder.is_dir():
                    return str(folder / 'Backups/RentalManager')
        except (OSError, ValueError, TypeError):
            continue
    return None


def copy_verified(profile, row):
    """Publish verified ciphertext only. A local copy is not cloud confirmation."""
    from backend.services.integral_backup import atomic, sha, now
    validate(profile)
    target = directory(profile['secondary_destination'])
    check(str(target), row['size'] + 1024 * 1024)
    source = Path(profile['destination'])
    marker = target / '.rentalmanager-backups'
    if marker.exists():
        if marker.is_symlink() or json.loads(marker.read_text()) != {'manager_id': profile['manager_id']}:
            raise ValueError('secondary_owner_mismatch')
    else:
        if any(target.iterdir()):
            raise ValueError('secondary_must_be_empty_or_owned')
        atomic(marker, {'manager_id': profile['manager_id']})
    # Windows readers cannot access an incomplete staged payload. Rename on
    # the same volume publishes the final name; metadata marks completion.
    staged = target / ('~rm-copy-' + uuid4().hex + '.tmp')
    final = target / (row['id'] + '.rmbak')
    try:
        with (source / final.name).open('rb') as src, exclusive_file(staged) as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
            dst.flush(); os.fsync(dst.fileno())
        if sha(staged) != row['sha256']:
            raise ValueError('secondary_hash_mismatch')
        if final.exists():
            raise ValueError('secondary_copy_exists')
        os.replace(staged, final)
        atomic(target / (row['id'] + '.json'), row)
        result = {'ok': True, 'id': row['id'], 'at': now().isoformat(),
                  'destination': str(target), 'cloud_sync_confirmed': False}
        atomic(Path(profile['state_dir']) / 'secondary-last-success.json', result)
        return result
    finally:
        staged.unlink(missing_ok=True)
