"""Private archive resume tests. Only synthetic SQLite fixtures and local readers."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from msw_engine import msw_hermes_0234_cutover_preflight as check


READER = """
import sqlite3
class Reader:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.execute(SQL)
        self.db.commit()
    def get_messages(self,ident):
        return list(self.db.execute("SELECT id FROM messages WHERE session_id=?", (ident,)))
def acquire(path):
    return Reader(path)
def release_or_close(reader):
    reader.db.close()
"""


class Rehearsal(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name).resolve()
        self.saved=self.base/"state-before.sqlite"
        with closing(sqlite3.connect(self.saved)) as db:
            db.executescript("""
                CREATE TABLE sessions(id INTEGER);
                INSERT INTO sessions VALUES (1);
                CREATE TABLE messages(id,session_id,role,content,tool_calls,timestamp,active,finish_reason);
                INSERT INTO messages VALUES (1,1,'user','fixture',NULL,0,1,NULL);
            """)
        self.saved.chmod(0o600)
        self.original=self.saved.read_bytes()
        new=self.base/"new"
        old=self.base/"old"
        new.mkdir()
        old.mkdir()
        self.reader(new,"ALTER TABLE messages ADD COLUMN migrated INTEGER")
        self.reader(old,"SELECT migrated FROM messages")
        self.enterContext(patch.multiple(check,BASE=self.base,DEST=self.base,NEW=new,OLD=old,
            NEWPY=Path(sys.executable),OLDPY=Path(sys.executable),REVIEWED=(len(self.original),1,1)))
        self.enterContext(patch.object(check,"note"))
        self.available=self.enterContext(patch.object(check.shutil,"disk_usage",
            return_value=SimpleNamespace(free=check.RESERVE+check.SLACK+check.MAX_DB+len(self.original))))

    def reader(self,path,sql):
        (path/"hermes_state_registry.py").write_text("SQL="+repr(sql)+"\n"+READER)

    def test_both_runtimes_share_migrated_copy_without_archive_writes(self):
        before,digest=check.rehearse(self.saved)
        self.assertEqual(before["messages"],1)
        self.assertEqual(digest,check.sha(self.original))
        self.assertEqual(self.saved.read_bytes(),self.original)
        self.assertEqual(sorted(p.name for p in self.base.iterdir()),["new","old","state-before.sqlite"])

    def test_unapproved_or_unsafe_archive(self):
        with patch.object(check,"REVIEWED",(len(self.original),2,1)):
            with self.assertRaisesRegex(ValueError,"archive_counts"):
                check.rehearse(self.saved)
        self.saved.chmod(0o644)
        with self.assertRaisesRegex(ValueError,"unreviewed_archive"):
            check.rehearse(self.saved)
        alias=self.base/"alias"
        alias.symlink_to(self.saved)
        with self.assertRaisesRegex(ValueError,"file"):
            check.rehearse(alias)

    def test_invalid_archive_or_unmerged_transaction(self):
        journal=Path(str(self.saved)+"-wal")
        journal.write_bytes(b"pending")
        with self.assertRaisesRegex(ValueError,"file"):
            check.rehearse(self.saved)
        journal.unlink()
        self.saved.write_bytes(bytes(len(self.original)))
        with self.assertRaises(sqlite3.DatabaseError):
            check.rehearse(self.saved)

    def test_out_of_room_before_copy(self):
        self.available.return_value.free-=1
        with self.assertRaisesRegex(ValueError,"disk_reserve"):
            check.rehearse(self.saved)
        self.assertEqual(self.saved.read_bytes(),self.original)

    def test_out_of_room_during_probe_stops_child(self):
        self.available.side_effect=[self.available.return_value,SimpleNamespace(free=check.RESERVE)]
        with patch.object(check.subprocess,"Popen") as start:
            with self.assertRaisesRegex(ValueError,"disk_reserve"):
                check.probe(check.NEWPY,check.NEW,self.base,"forward")
            start.return_value.__enter__.return_value.kill.assert_called_once()

    def test_changed_messages_and_incompatible_reader_fail_closed(self):
        self.reader(check.NEW,"UPDATE messages SET content='changed'")
        with self.assertRaisesRegex(ValueError,"historical_message_identity_changed"):
            check.rehearse(self.saved)
        self.reader(check.NEW,"SELECT * FROM messages")
        with self.assertRaisesRegex(ValueError,"rollback_reader_failed"):
            check.rehearse(self.saved)
        self.assertEqual(self.saved.read_bytes(),self.original)
