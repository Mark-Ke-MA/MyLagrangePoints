from contextlib import contextmanager, closing
import hashlib
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from lagrange_runtime import backup, sqlite_snapshot


WRITER='''
import sqlite3,sys
db=sqlite3.connect(sys.argv[1])
db.execute('PRAGMA locking_mode=EXCLUSIVE')
db.execute('PRAGMA journal_mode='+sys.argv[2])
db.execute('PRAGMA cache_size=5')
db.execute('CREATE TABLE sample(id PRIMARY KEY,value)')
db.executemany('INSERT INTO sample VALUES (?,?)',[(n,'committed-'+('x'*4096)) for n in range(100)])
db.commit()
if sys.argv[3]=='pending':
    db.execute("UPDATE sample SET value='uncommitted-'||value")
print('ready',flush=True)
sys.stdin.readline()
db.rollback()
db.close()
'''


class ChromiumCaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.source=self.root/'profile'
        self.source.mkdir()
        self.db=self.source/'History'
        self.target=self.root/'captured.sqlite'

    @contextmanager
    def writer(self,mode='PERSIST',pending=False):
        child=subprocess.Popen([sys.executable,'-B','-u','-c',WRITER,str(self.db),mode,
                                'pending' if pending else 'idle'],
                               stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(),'ready')
            yield child
        finally:
            child.communicate('\n',timeout=10)
            self.assertEqual(child.returncode,0)

    def committed_rows(self,path):
        with closing(sqlite3.connect(path)) as db:
            rows=db.execute('SELECT id,value FROM sample ORDER BY id').fetchall()
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(),('ok',))
        self.assertEqual(len(rows),100)
        self.assertTrue(all(v.startswith('committed-') for _,v in rows))

    def family_hashes(self):
        return {p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.source.iterdir() if p.is_file()}

    def test_reproduces_exclusive_lock_and_captures_without_touching_source(self):
        with self.writer():
            with self.assertRaises(sqlite3.OperationalError) as error:
                sqlite_snapshot.export(self.db,self.root/'blocked.sqlite',timeout=0)
            self.assertEqual(error.exception.sqlite_errorcode,sqlite3.SQLITE_BUSY)
            before=self.family_hashes()
            result=backup.capture_file(self.db,self.target,chromium_sqlite=True)
            self.assertEqual(result['capture_method'],'sqlite-stable-chromium-clone')
            self.committed_rows(self.target)
            self.assertEqual(before,self.family_hashes())
            # The owner process still holds its lock after capture.
            with self.assertRaises(sqlite3.OperationalError):
                sqlite_snapshot.export(self.db,self.root/'still-locked.sqlite',timeout=0)

    def test_exclusive_wal_committed_rows_are_included(self):
        with self.writer('WAL'):
            before=self.family_hashes()
            backup.capture_file(self.db,self.target,chromium_sqlite=True)
            self.committed_rows(self.target)
            self.assertEqual(before,self.family_hashes())

    def test_uncommitted_wal_rows_are_not_included(self):
        with self.writer('WAL',pending=True):
            before=self.family_hashes()
            backup.capture_file(self.db,self.target,chromium_sqlite=True)
            self.committed_rows(self.target)
            self.assertEqual(before,self.family_hashes())

    def test_active_rollback_transaction_is_reported_busy_without_recovery(self):
        with self.writer(pending=True):
            before=self.family_hashes()
            with self.assertRaises(OSError) as error:
                backup.capture_file(self.db,self.target,chromium_sqlite=True)
            self.assertIn('active_rollback_journal',str(error.exception))
            self.assertEqual(before,self.family_hashes())
            self.assertFalse(self.target.exists())

    def test_source_change_retries_the_entire_family(self):
        with sqlite3.connect(self.db) as db:
            db.execute('CREATE TABLE sample(value)')
            db.execute('INSERT INTO sample VALUES (1)')
        clone=backup.clone_regular
        changes=[]
        def mutate_once(fd,target):
            clone(fd,target)
            if not changes:
                with sqlite3.connect(self.db) as db:
                    db.execute('INSERT INTO sample VALUES (2)')
                changes.append(True)
        with patch.object(backup,'clone_regular',side_effect=mutate_once):
            backup.capture_file(self.db,self.target,chromium_sqlite=True)
        with closing(sqlite3.connect(self.target)) as db:
            self.assertEqual(db.execute('SELECT value FROM sample ORDER BY value').fetchall(),[(1,),(2,)])

    def test_sidecar_symlink_is_not_followed(self):
        with sqlite3.connect(self.db) as db:
            db.execute('CREATE TABLE sample(value)')
        outside=self.root/'outside';outside.write_text('do not read')
        Path(str(self.db)+'-wal').symlink_to(outside)
        with self.assertRaisesRegex(ValueError,'must be regular'):
            backup.capture_file(self.db,self.target,chromium_sqlite=True)
        self.assertFalse(self.target.exists())

    def test_continuously_changing_family_never_produces_an_accepted_target(self):
        with sqlite3.connect(self.db) as db:
            db.execute('CREATE TABLE sample(value)')
        clone=backup.clone_regular
        def mutate(fd,target):
            clone(fd,target)
            with sqlite3.connect(self.db) as db:
                db.execute('INSERT INTO sample VALUES (1)')
        with patch.object(backup,'clone_regular',side_effect=mutate), self.assertRaises(OSError):
            backup.capture_file(self.db,self.target,chromium_sqlite=True)
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.root.glob('.sqlite-capture-*')),[])

    def test_invalid_database_is_not_accepted_as_a_regular_file(self):
        self.db.write_bytes(b'SQLite format 3\x00'+b'broken'*100)
        with self.assertRaises(sqlite3.DatabaseError):
            backup.capture_file(self.db,self.target,chromium_sqlite=True)

    def test_seal_restore_uses_clone_only_in_declared_gui_subtree(self):
        with self.writer():
            other=self.root/'backend.sqlite'
            with sqlite3.connect(other) as db:
                db.execute('CREATE TABLE main(id)');db.execute('INSERT INTO main VALUES (4)')
            snap=backup.seal([dict(name='root',path=str(self.root),
                                  exclude=['spool'],chromium_sqlite=['profile'])],self.root/'spool')
            manifest=backup.verify(snap)
            methods={x['name']:x['capture_method'] for x in manifest['files']}
            self.assertEqual(methods['root/profile/History'],'sqlite-stable-chromium-clone')
            self.assertEqual(methods['root/backend.sqlite'],'sqlite-read-transaction')
            restored=self.root/'restored'
            backup.restore(snap,restored)
            self.committed_rows(restored/'root/profile/History')


if __name__=='__main__':
    unittest.main()
