import io
import os
import stat
import tarfile
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from lagrange_runtime import backup

class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.source = self.root/'source'; self.source.mkdir()
        (self.source/'memory.json').write_text('{"day":"synthetic"}')
        with closing(sqlite3.connect(self.source/'main.sqlite')) as db:
            db.execute('create table main(id text)'); db.execute("insert into main values ('synthetic-main')"); db.commit()
        self.includes = [dict(name='runtime', path=str(self.source))]
        self.receiver = dict(volume=str(self.root), destination=str(self.root/'receiver'))
    def snapshot(self): return backup.seal(self.includes, self.root/'spool')
    def deliver(self, path):
        with patch.object(Path, 'is_mount', return_value=True), backup.make_archive(path).open('rb') as stream:
            return backup.receive(stream, self.receiver)
    def test_snapshot_restore_sqlite_and_contents(self):
        snap=self.snapshot(); backup.restore(snap,self.root/'restored')
        with closing(sqlite3.connect(self.root/'restored/runtime/main.sqlite')) as db:
            self.assertEqual(db.execute('select id from main').fetchone()[0], 'synthetic-main')
        self.assertEqual((self.root/'restored/runtime/memory.json').read_text(), (self.source/'memory.json').read_text())
    def test_current_previous_and_failed_transfer(self):
        first=self.snapshot(); self.deliver(first)
        (self.source/'memory.json').write_text('new')
        second=self.snapshot(); self.deliver(second)
        pointer=self.root/'receiver/current_system.tar.gz'; before=pointer.read_bytes()
        self.assertEqual(backup.archive_manifest(self.root/'receiver/previous_system.tar.gz',10**8)['snapshot_id'],first.name)
        with patch.object(Path,'is_mount',return_value=True), self.assertRaises(Exception):
            backup.receive(io.BytesIO(b'broken upload'),self.receiver)
        self.assertEqual(pointer.read_bytes(),before)
    def test_missing_mount_and_checksum_preserve_commit(self):
        snap=self.snapshot(); self.deliver(snap); pointer=self.root/'receiver/current_system.tar.gz'; before=pointer.read_bytes()
        with patch.object(Path,'is_mount',return_value=False), self.assertRaises(ValueError): backup.receive(io.BytesIO(),self.receiver)
        (snap/'data/runtime/memory.json').write_text('corrupt')
        with self.assertRaises(ValueError): backup.verify(snap)
        self.assertEqual(pointer.read_bytes(),before)
    def test_symlink_preserved_and_spool_pruned(self):
        external=self.root/'outside'; external.mkdir(); (external/'must-not-copy').write_text('synthetic')
        (self.source/'link').symlink_to(external, target_is_directory=True)
        snapshot=backup.seal(self.includes,self.source/'spool')
        manifest=backup.verify(snapshot)
        self.assertEqual(manifest['symlinks'],[{'name':'runtime/link','target':str(external)}])
        self.assertFalse(any('spool' in f['name'] or 'must-not-copy' in f['name'] for f in manifest['files']))
        self.deliver(snapshot); backup.restore(self.root/'receiver/current_system.tar.gz',self.root/'restored-links')
        self.assertEqual(os.readlink(self.root/'restored-links/runtime/link'),str(external))
    def test_source_changes_after_capture_do_not_invalidate_snapshot(self):
        original=backup.capture_file
        def changed(source,target):
            result=original(source,target)
            source.write_bytes(b'changed after capture')
            (self.source/'extra').write_text('next snapshot')
            return result
        with patch.object(backup,'capture_file',side_effect=changed):snap=self.snapshot()
        manifest=backup.verify(snap)
        self.assertNotIn('runtime/extra',[f['name'] for f in manifest['files']])
        self.assertEqual((snap/'data/runtime/memory.json').read_text(),'{"day":"synthetic"}')
        with sqlite3.connect(snap/'data/runtime/main.sqlite') as db:
            self.assertEqual(db.execute('select id from main').fetchone()[0],'synthetic-main')
    def test_disappearing_file_is_recorded_without_rejecting_others(self):
        missing=self.source/'gone';missing.write_text('old')
        original=backup.inventory
        def enumerate_then_delete(*args,**kwargs):
            result=original(*args,**kwargs);missing.unlink();return result
        with patch.object(backup,'inventory',side_effect=enumerate_then_delete):snap=self.snapshot()
        self.assertEqual(backup.verify(snap)['vanished_before_capture'],['runtime/gone'])
    def test_file_clone_failure_is_not_silently_replaced_by_live_copy(self):
        with patch.object(backup,'clone_regular',side_effect=OSError('synthetic unsupported volume')):
            with self.assertRaises(OSError):self.snapshot()
        self.assertEqual(list((self.root/'spool').iterdir()),[])
    def test_partial_jsonl_tail_is_trimmed_only_in_clone(self):
        source=self.source/'rollout.jsonl';payload=b'{"complete":1}\n{"partial":'
        source.write_bytes(payload);snap=self.snapshot();manifest=backup.verify(snap)
        self.assertEqual(source.read_bytes(),payload)
        self.assertEqual((snap/'data/runtime/rollout.jsonl').read_bytes(),b'{"complete":1}\n')
        item=next(x for x in manifest['files'] if x['name']=='runtime/rollout.jsonl')
        self.assertEqual(item['jsonl_tail_bytes_omitted'],len(b'{"partial":'))
    def test_valid_jsonl_last_record_without_newline_is_retained(self):
        source=self.source/'record.jsonl';source.write_text('{"valid":true}')
        snap=self.snapshot();self.assertEqual((snap/'data/runtime/record.jsonl').read_bytes(),source.read_bytes())
    def test_active_wal_and_rollout_writers_allow_capture_and_restore(self):
        import threading,time
        database=self.source/'live.sqlite'
        with sqlite3.connect(database) as db:
            db.execute('PRAGMA journal_mode=WAL');db.execute('CREATE TABLE events(id INTEGER)')
        rollout=self.source/'live.jsonl';rollout.write_bytes(b'')
        ready=threading.Event();stop=threading.Event();errors=[];count=[0]
        def writer():
            try:
                with sqlite3.connect(database) as db,rollout.open('ab',buffering=0) as stream:
                    while not stop.is_set():
                        n=count[0];db.execute('INSERT INTO events VALUES (?)',(n,));db.commit()
                        stream.write(b'{"id":');time.sleep(.001)
                        stream.write(str(n).encode()+b'}\n');count[0]+=1;ready.set()
            except BaseException as exc:errors.append(exc);ready.set()
        thread=threading.Thread(target=writer);thread.start()
        original=backup.capture_file
        def overlap(source,target):
            time.sleep(.01);return original(source,target)
        try:
            self.assertTrue(ready.wait(5));before=count[0]
            with patch.object(backup,'capture_file',side_effect=overlap):snap=self.snapshot()
            self.assertGreater(count[0],before)
            self.deliver(snap)
            backup.restore(self.root/'receiver/current_system.tar.gz',self.root/'live-restored')
        finally:stop.set();thread.join(5)
        self.assertFalse(thread.is_alive());self.assertEqual(errors,[])
        restored=self.root/'live-restored/runtime'
        with sqlite3.connect(restored/'live.sqlite') as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertGreater(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
        for line in (restored/'live.jsonl').read_bytes().splitlines():self.assertIn('id',json.loads(line))

    def test_production_consistency_gate(self):
        config=dict(root=str(self.root),mode='production',backup=dict(enabled=True,policy='weekly-materials-v1',includes=self.includes))
        self.assertEqual(backup.run(config)['reason'],'production_restore_contract_not_verified')
    def test_repeat_receipt_preserves_previous(self):
        first=self.snapshot(); self.deliver(first)
        (self.source/'memory.json').write_text('next'); second=self.snapshot(); self.deliver(second)
        self.deliver(second)
        self.assertEqual(backup.archive_manifest(self.root/'receiver/previous_system.tar.gz',10**8)['snapshot_id'],first.name)
    def test_tar_traversal_rejected(self):
        import tarfile
        data=io.BytesIO()
        with tarfile.open(fileobj=data,mode='w:gz') as archive:
            member=tarfile.TarInfo('../escape'); member.size=1; archive.addfile(member,io.BytesIO(b'x'))
        data.seek(0)
        with patch.object(Path,'is_mount',return_value=True), self.assertRaises(ValueError): backup.receive(data,self.receiver)
        self.assertFalse((self.root/'escape').exists())



    def test_remote_commit_then_restore_correlated_state_and_rollout(self):
        # Real capture, tar, receive, pointer and restoration; only the external
        # mount predicate is substituted for an isolated local directory.
        (self.source/'rollout.jsonl').write_text('{"id":"synthetic-main"}\n')
        (self.source/'empty-workspace').mkdir()
        snapshot=self.snapshot(); self.deliver(snapshot)
        committed=self.root/'receiver/current_system.tar.gz'
        restored=self.root/'restored-remote'; backup.restore(committed,restored)
        with closing(sqlite3.connect(restored/'runtime/main.sqlite')) as db:
            main=db.execute('select id from main').fetchone()[0]
        self.assertEqual(json.loads((restored/'runtime/rollout.jsonl').read_text())['id'],main)
        self.assertTrue((restored/'runtime/empty-workspace').is_dir())
        self.assertEqual((restored/'runtime/memory.json').read_bytes(),(self.source/'memory.json').read_bytes())

    def test_empty_scope_directory_survives_roundtrip(self):
        empty=self.root/'empty'; empty.mkdir()
        snapshot=backup.seal([{'name':'empty','path':str(empty)}],self.root/'spool')
        self.deliver(snapshot)
        committed=self.root/'receiver/current_system.tar.gz'
        backup.restore(committed,self.root/'restored-empty')
        self.assertTrue((self.root/'restored-empty/empty').is_dir())
    def test_real_archive_truncated_mid_transfer_keeps_current(self):
        first=self.snapshot(); self.deliver(first)
        pointer=self.root/'receiver/current_system.tar.gz'; old=pointer.read_bytes()
        (self.source/'large-payload').write_bytes(b'x'*(2*1024*1024))
        second=self.snapshot(); archive=backup.make_archive(second).read_bytes()
        with patch.object(Path,'is_mount',return_value=True), self.assertRaises(Exception):
            backup.receive(io.BytesIO(archive[:len(archive)//2]),self.receiver)
        self.assertEqual(pointer.read_bytes(),old)
        self.assertEqual(backup.archive_manifest(self.root/'receiver/current_system.tar.gz',10**8)['snapshot_id'],first.name)

    def test_excluded_directory_is_never_descended_or_opened(self):
        excluded=self.source/'cache'; excluded.mkdir(); (excluded/'canary').write_text('excluded')
        real_walk=os.walk; visited=[]
        def observing(*args,**kwargs):
            for value in real_walk(*args,**kwargs):
                visited.append(Path(value[0])); yield value
        with patch.object(backup.os,'walk',side_effect=observing):
            snapshot=backup.seal([dict(name='runtime',path=str(self.source),exclude=['cache'])],self.root/'spool')
        self.assertNotIn(excluded,visited)
        self.assertFalse(any('cache' in f['name'] for f in backup.verify(snapshot)['files']))

    def test_symlink_parent_archive_cannot_write_outside_staging(self):
        data=io.BytesIO(); outside=self.root/'outside'; outside.mkdir()
        with tarfile.open(fileobj=data,mode='w:gz') as archive:
            link=tarfile.TarInfo('data/redirect'); link.type=tarfile.SYMTYPE; link.linkname=str(outside); archive.addfile(link)
            child=tarfile.TarInfo('data/redirect/stolen'); child.size=1; archive.addfile(child,io.BytesIO(b'x'))
        data.seek(0)
        with patch.object(Path,'is_mount',return_value=True), self.assertRaisesRegex(ValueError,'beneath symlink'):
            backup.receive(data,self.receiver)
        self.assertFalse((outside/'stolen').exists())

    def test_promote_failure_leaves_current_and_retry_succeeds(self):
        first=self.snapshot(); self.deliver(first)
        current=self.root/'receiver/current_system.tar.gz'; before=current.read_bytes()
        (self.source/'memory.json').write_text('second'); second=self.snapshot()
        original=os.replace
        def fail_current(src,dst):
            if Path(dst)==current: raise OSError('synthetic failure before commit')
            return original(src,dst)
        with patch.object(backup.os,'replace',side_effect=fail_current), self.assertRaises(OSError): self.deliver(second)
        self.assertEqual(current.read_bytes(),before)
        self.deliver(second)
        self.assertEqual(backup.archive_manifest(current,10**8)['snapshot_id'],second.name)
        self.assertEqual(backup.archive_manifest(self.root/'receiver/previous_system.tar.gz',10**8)['snapshot_id'],first.name)

    def test_two_slots_coexist_with_four_persona_archives_and_private_modes(self):
        root=self.root/'receiver'; root.mkdir()
        for name in ('current.tar.gz','previous.tar.gz'): (root/name).write_bytes(b'four-persona-canary')
        secret=self.source/'auth.json'; secret.write_text('{"synthetic_token":"DO-NOT-PRINT"}'); secret.chmod(0o600)
        first=self.snapshot(); self.deliver(first)
        (self.source/'memory.json').write_text('second'); self.deliver(self.snapshot())
        for name in ('current.tar.gz','previous.tar.gz'): self.assertEqual((root/name).read_bytes(),b'four-persona-canary')
        self.assertEqual({p.name for p in root.iterdir() if not p.name.startswith('.')},
                         {'current.tar.gz','previous.tar.gz','current_system.tar.gz','previous_system.tar.gz'})
        for name in ('current_system.tar.gz','previous_system.tar.gz'):
            self.assertEqual(stat.S_IMODE((root/name).stat().st_mode),0o600)
        backup.restore(root/'current_system.tar.gz',self.root/'restore-secret')
        self.assertEqual(stat.S_IMODE((self.root/'restore-secret/runtime/auth.json').stat().st_mode),0o600)



class ClosedWalSnapshotRegression(unittest.TestCase):
    def test_closed_wal_database_sidecars_do_not_invalidate_directory_inventory(self):
        import sqlite3
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / 'source'
            source.mkdir()
            db = sqlite3.connect(source / 'state.sqlite3')
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE evidence(value TEXT)')
            db.execute("INSERT INTO evidence VALUES ('fixture')")
            db.commit()
            db.close()
            snapshot = backup.seal([{'name': 'source', 'path': str(source)}], base / 'spool')
            backup.restore(snapshot, base / 'restored')
            with sqlite3.connect(base / 'restored/source/state.sqlite3') as restored:
                self.assertEqual(restored.execute('SELECT value FROM evidence').fetchone(), ('fixture',))
