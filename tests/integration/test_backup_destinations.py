import json
from pathlib import Path
import pytest
from tests.integration.test_integral_backup import recovery
from backend.services import backup_destinations as d, integral_backup as b


@pytest.fixture
def profile(tmp_path):
    root = tmp_path / 'source'; root.mkdir()
    state = tmp_path / 'state'; state.mkdir()
    local = tmp_path / 'local'; local.mkdir()
    secondary = tmp_path / 'secondary'; secondary.mkdir()
    p = b.new_profile(root, 'db.sqlite', local, state, tmp_path / 'restore')
    p.update(secondary_destination=str(secondary), secondary_enabled=True)
    return p


def test_complete_secondary_copy_and_cloud_distinction(profile):
    source = Path(profile['destination']) / 'example.rmbak'
    source.write_bytes(b'encrypted synthetic bytes')
    row = dict(id='example', size=source.stat().st_size, sha256=b.sha(source))
    result = d.copy_verified(profile, row)
    assert result['ok'] and result['cloud_sync_confirmed'] is False
    target = Path(profile['secondary_destination'])
    assert (target / source.name).read_bytes() == source.read_bytes()
    assert json.loads((target / 'example.json').read_text()) == row
    assert not list(target.parent.glob('.rm-copy-*'))


def test_secondary_failure_preserves_local(profile):
    source = Path(profile['destination']) / 'example.rmbak'; source.write_bytes(b'local')
    Path(profile['secondary_destination']).rmdir()
    with pytest.raises(ValueError, match='directory_missing'):
        d.copy_verified(profile, dict(id='example', size=5, sha256=b.sha(source)))
    assert source.read_bytes() == b'local'


@pytest.mark.parametrize('field', ['state_dir', 'destination', 'restore_root'])
def test_no_key_or_backup_overlap(profile, field):
    profile['secondary_destination'] = profile[field]
    with pytest.raises(ValueError, match='secondary_overlaps'):
        d.validate(profile)


def test_space_and_write_probe_cleanup(profile):
    path = profile['destination']
    assert d.check(path) > 0
    assert not list(Path(path).iterdir())
    with pytest.raises(ValueError, match='insufficient_disk_space'):
        d.check(path, 10**30)


def test_dropbox_suggestion_not_activation(profile, monkeypatch, tmp_path):
    appdata = tmp_path / 'appdata'; (appdata / 'Dropbox').mkdir(parents=True)
    (appdata / 'Dropbox/info.json').write_text(json.dumps({'personal': {'path': profile['secondary_destination']}}))
    monkeypatch.setenv('LOCALAPPDATA', str(appdata))
    assert d.suggestion() == str(Path(profile['secondary_destination']) / 'Backups/RentalManager')
    assert not (Path(profile['secondary_destination']) / 'Backups').exists()


def test_local_verified_when_secondary_unavailable(recovery):
    _, profile, key, _ = recovery
    profile.update(secondary_enabled=True, secondary_destination=str(Path(profile['source_root']) / 'missing-secondary'))
    row = b.run(profile, key=key)
    assert row['write_lock_seconds'] >= 0
    assert (Path(profile['destination']) / (row['id'] + '.rmbak')).is_file()
    state = json.loads((Path(profile['state_dir']) / 'run-state.json').read_text())
    assert state['ok'] and state['warnings'] == ['secondary_copy_failed']
    assert json.loads((Path(profile['state_dir']) / 'last-success.json').read_text())['id'] == row['id']


def test_windows_sync_cannot_read_incomplete_file(tmp_path):
    path=tmp_path/'~partial.tmp'
    with d.exclusive_file(path) as stream:
        stream.write(b'complete later');stream.flush()
        import os
        if os.name=='nt':
            with pytest.raises(PermissionError):path.read_bytes()
    assert path.read_bytes()==b'complete later'


def test_recovery_key_cannot_be_saved_with_backups(profile):
    (Path(profile['source_root'])/'db.sqlite').write_bytes(b'')
    with pytest.raises(ValueError,match='recovery_must_be_separate'):
        b.initialize(profile,'Synthetic phrase for tests only',Path(profile['destination'])/'recovery.rmkey')


def test_last_secondary_success_is_specific_to_destination(profile):
    from backend.services.system_status import secondary_success
    state=Path(profile['state_dir'])
    b.atomic(state/'secondary-last-success.json',{'ok':True,'destination':profile['secondary_destination'],'at':'2026-12-08'})
    assert secondary_success(profile,state)['ok']
    profile['secondary_destination'] += '-new'
    assert secondary_success(profile,state) is None
