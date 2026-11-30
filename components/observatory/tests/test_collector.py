"""Behavior tests: boundaries, incrementality, provenance and read-only export."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1]))
from turn_lengths import daily_counts, numeric_records
from collector import collect, grouped_history, live_count, memory_window, scan_rollout, apply_history_start, volume_summary
from server import handler
from io import BytesIO

UTC = timezone.utc


class CollectorTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).parents[1] / ".cache/tests"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=scratch)
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def row(self, timestamp, kind="user_message", **extra):
        return (json.dumps({"timestamp": timestamp, "type": "event_msg",
                            "payload": {"type": kind, "message": "PRIVATE_CANARY", **extra}})+"\n").encode()

    def rollout(self, name="thread-one"):
        path = self.root / f"{name}.jsonl"
        path.write_bytes((json.dumps({"type": "session_meta", "payload": {"id": name}})+"\n").encode())
        return path

    def test_memory_boundary_and_dst_use_local_day(self):
        before = datetime.fromisoformat("2026-10-31T02:59:59+00:00")
        after = datetime.fromisoformat("2026-10-31T03:00:00+00:00")
        self.assertEqual(memory_window(before,"Europe/London","03:00:00")[0],"2026-10-30")
        self.assertEqual(memory_window(after,"Europe/London","03:00:00")[0],"2026-10-31")
        # On the autumn clock-change day the local interval is 25 hours.
        _, start = memory_window(datetime.fromisoformat("2026-10-24T12:00:00+01:00"),"Europe/London","03:00:00")
        _, end = memory_window(datetime.fromisoformat("2026-10-25T12:00:00+00:00"),"Europe/London","03:00:00")
        self.assertEqual(end.timestamp()-start.timestamp(),25*3600)

    def test_backupvolume_mount_capacity_missing_and_permission_failure(self):
        volume = self.root / 'volume'
        volume.mkdir()
        self.assertEqual(volume_summary(volume)['backupvolume'], 'unmounted', 'an ordinary directory is not a mounted volume')
        self.assertEqual(volume_summary(volume / 'missing')['backupvolume'], 'unmounted')
        with patch('collector.Path.stat', side_effect=PermissionError):
            result = volume_summary(volume)
        self.assertEqual(result['backupvolume'], 'unknown')
        self.assertIn('PermissionError', result['backupvolume_reason'])
        with patch('collector.Path.stat', side_effect=[SimpleNamespace(st_dev=2), SimpleNamespace(st_dev=1)]), patch('collector.shutil.disk_usage', return_value=SimpleNamespace(free=123, total=456)):
            result = volume_summary(volume)
        self.assertEqual(result, {'backupvolume':'mounted', 'backupvolume_free_bytes':123, 'backupvolume_total_bytes':456})

    def test_index_counts_users_and_preserves_zero_and_gaps(self):
        path=self.root/"recall.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("CREATE TABLE documents(id INTEGER,memory_date TEXT,persona_id TEXT); CREATE TABLE excerpts(document_id INTEGER,ordinal INTEGER,role TEXT,timestamp TEXT,time_precision TEXT,message_type TEXT,content TEXT);")
            db.executemany("INSERT INTO documents VALUES (?,?,?)",[(1,"2026-10-27","system"),(2,"2026-10-28","system"),(3,"2026-10-30","system"),(4,"2026-10-26","other"),(5,"2026-10-29","system")])
            db.executemany("INSERT INTO excerpts VALUES (?,?,?,?,?,?,?)",[(1,0,"user",None,"day","text","PRIVATE_CANARY"),(1,1,"assistant",None,"day","text","PRIVATE_CANARY"),(2,0,"assistant",None,"day","text","PRIVATE_CANARY"),(3,0,"user",None,"day","text","PRIVATE_CANARY")])
            db.commit()
        rows,_=numeric_records(path,self.root/"copy","system","2026-10-30")
        values=grouped_history(daily_counts(rows),{"2026-10-27":{"status":"complete"}})
        self.assertEqual(values,[{"date":"2026-10-27","count":1,"kind":"complete"},{"date":"2026-10-28","count":0,"kind":"indexed"},{"date":"2026-10-29","count":0,"kind":"indexed"}])
        self.assertNotIn("PRIVATE_CANARY",json.dumps(values))
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM excerpts").fetchone()[0],4)

    def test_confirmed_birth_boundary_is_not_a_zero_day(self):
        raw=[{'date':'2026-03-20','count':0,'kind':'indexed'},
             {'date':'2026-03-21','count':6,'kind':'indexed'},
             {'date':'2026-08-02','count':0,'kind':'indexed'}]
        result=apply_history_start({'id':'coding','history':raw})
        self.assertEqual(result['history_start'],'2026-03-21')
        self.assertIsNone(result['history'][0]['count'])
        self.assertEqual(result['history'][0]['kind'],'not_born')
        self.assertEqual(raw[0]['count'],0,'source input is retained for provenance')
        self.assertEqual([p['count'] for p in result['history'][1:]],[6,0])
        self.assertEqual(apply_history_start(result),result)

    def test_append_does_not_recount_or_count_tools(self):
        path=self.rollout()
        with path.open("ab") as stream:
            stream.write(self.row("2026-10-30T12:00:00Z"))
            stream.write(self.row("2026-10-30T12:00:01Z","agent_message"))
        cache={}
        start=datetime.fromisoformat("2026-10-30T03:00:00Z").timestamp()
        first=scan_rollout(path,"thread-one",start,float("inf"),cache,8192)
        again=scan_rollout(path,"thread-one",start,float("inf"),cache,8192)
        with path.open("ab") as stream: stream.write(self.row("2026-10-30T13:00:00Z"))
        appended=scan_rollout(path,"thread-one",start,float("inf"),cache,8192)
        self.assertEqual(first[0],1)
        self.assertEqual(again[:3],(1,True,0))
        self.assertEqual(appended[0],2)
        self.assertTrue(appended[1])
        self.assertNotIn("PRIVATE_CANARY",json.dumps(cache))

    def test_bounded_backfill_reports_pending_until_complete(self):
        path=self.rollout()
        with path.open("ab") as stream:
            for index in range(150):
                stream.write(self.row(f"2026-10-30T12:{index//60:02}:{index%60:02}Z"))
        cache={}
        start=datetime.fromisoformat("2026-10-30T03:00:00Z").timestamp()
        first=scan_rollout(path,"thread-one",start,float("inf"),cache,1024)
        self.assertFalse(first[1]);self.assertLessEqual(first[2],1024)
        for _ in range(50):
            result=scan_rollout(path,"thread-one",start,float("inf"),cache,1024)
            self.assertLessEqual(result[2],1024)
            if result[1]: break
        self.assertTrue(result[1]);self.assertEqual(result[0],150)

    def test_partial_append_waits_for_newline(self):
        path=self.rollout()
        with path.open("ab") as stream: stream.write(self.row("2026-10-30T12:00:00Z"))
        cache={};start=datetime.fromisoformat("2026-10-30T03:00:00Z").timestamp()
        scan_rollout(path,"thread-one",start,float("inf"),cache,8192)
        raw=self.row("2026-10-30T13:00:00Z")
        with path.open("ab") as stream: stream.write(raw[:20])
        pending=scan_rollout(path,"thread-one",start,float("inf"),cache,8192)
        self.assertFalse(pending[1]);self.assertEqual(pending[0],1)
        with path.open("ab") as stream: stream.write(raw[20:])
        self.assertEqual(scan_rollout(path,"thread-one",start,float("inf"),cache,8192)[:2],(2,True))

    def test_thread_identity_and_replacement(self):
        path=self.rollout()
        with self.assertRaisesRegex(ValueError,"identity"):
            scan_rollout(path,"wrong-thread",0,float("inf"),{},8192)

    def test_epoch_switch_counts_each_event_once_and_ignores_forks(self):
        (self.root/"state/router").mkdir(parents=True)
        (self.root/"home/sessions").mkdir(parents=True)
        switch=datetime.fromisoformat("2026-10-30T12:00:00Z").timestamp()
        with closing(sqlite3.connect(self.root/"state/router/router.db")) as db:
            db.executescript("CREATE TABLE main_epochs(generation INTEGER,thread_id TEXT,effective_from_ns INTEGER); CREATE TABLE main_history_baseline(generation INTEGER,thread_id TEXT,observed_from_ns INTEGER);")
            db.executemany("INSERT INTO main_epochs VALUES(?,?,?)",[(1,"old",int((switch-86400)*1e9)),(2,"new",int(switch*1e9))]);db.commit()
        with closing(sqlite3.connect(self.root/"home/state_5.sqlite")) as db:
            db.execute("CREATE TABLE threads(id TEXT,rollout_path TEXT)")
            for name in ("old","new","fork"):
                source=self.rollout(name)
                with source.open("ab") as stream:
                    stream.write(self.row("2026-10-30T11:59:59Z"))
                    stream.write(self.row("2026-10-30T12:00:00Z"))
                target=self.root/"home/sessions"/source.name;source.rename(target)
                db.execute("INSERT INTO threads VALUES(?,?)",(name,str(target)))
            db.commit()
        now=datetime.fromisoformat("2026-10-30T13:00:00Z")
        start=datetime.fromisoformat("2026-10-30T03:00:00Z")
        value=live_count(self.root,now,start,{},8192)
        self.assertEqual(value["count"],2);self.assertEqual(value["kind"],"provisional")

    def test_voice_is_not_falsely_reported_as_full_text_count(self):
        path=self.rollout()
        with path.open("ab") as stream:
            stream.write((json.dumps({"timestamp":"2026-10-30T12:00:00Z","type":"realtime_item","payload":{"type":"transcript_segment","role":"user","text":"PRIVATE_CANARY"}})+"\n").encode())
        count, complete, _, voice=scan_rollout(path,"thread-one",0,float("inf"),{},8192)
        self.assertEqual(count,0);self.assertTrue(complete);self.assertTrue(voice)

    def test_export_does_not_copy_private_fields_or_read_unselected_personas(self):
        root=self.root/".codex-system"
        (root/"config").mkdir(parents=True)
        (root/"state").mkdir()
        (root/"config/deployment.json").write_text(json.dumps({"persona":"system","root":str(root),"memory_root":str(root/"memory"),"private":"PRIVATE_CANARY","memory":{"enabled":True},"backup":{"enabled":False},"cleanup":{"enabled":True}}))
        (root/"config/mqelite.toml").write_text('timezone="Europe/London"\nday_boundary="03:00:00"\n')
        for name, value in {"runtime-health.json":{"main":{"generation":3,"thread_id":"canonical"},"status":"passed","sampled_at":1,"PRIVATE_CANARY":"PRIVATE_CANARY"},"gui-host.json":{"main":{"generation":3,"thread_id":"canonical"},"phase":"running"},"maintenance.json":{"components":{},"payload":"PRIVATE_CANARY"},"memory-coverage.json":{"days":{}}}.items():
            (root/"state"/name).write_text(json.dumps(value))
        index = root/'memory/personas/system/index/recall.sqlite3'
        index.parent.mkdir(parents=True)
        with closing(sqlite3.connect(index)) as db:
            db.executescript("CREATE TABLE documents(id INTEGER,persona_id TEXT,memory_date TEXT); CREATE TABLE excerpts(document_id INTEGER,ordinal INTEGER,role TEXT,timestamp TEXT,time_precision TEXT,message_type TEXT,content TEXT);")
            db.execute("INSERT INTO documents VALUES(1,'system','2026-10-27')")
            for i,role in enumerate(('user','assistant','user')):
                db.execute('INSERT INTO excerpts VALUES(?,?,?,?,?,?,?)',(1,i,role,'2026-10-27T12:00:00Z','second','text','PRIVATE_CANARY'))
            db.commit()
        value=collect({"system":root},self.root/"output.json",self.root/"cache",4096)
        self.assertTrue(value["personas"][0]["connected"])
        self.assertTrue(all(not p["connected"] for p in value["personas"][1:]))
        self.assertNotIn("PRIVATE_CANARY",json.dumps(value))
        self.assertNotIn('"content":',json.dumps(value))
        self.assertEqual(value['personas'][0]['history'][0]['count'],2)
        self.assertEqual(len(value['turn_lengths']['personas'][0]['points']),1)
        with patch('collector.turn_lengths.numeric_records') as scan:
            warm=collect({"system":root},self.root/"output.json",self.root/"cache",4096)
        scan.assert_not_called()
        self.assertTrue(warm['turn_lengths']['personas'][0]['cache_hit'])

    def test_preview_routes_only_serve_explicit_assets_and_snapshot(self):
        snapshot=self.root/"snapshot.json";snapshot.write_text('{"schema":1}')
        Preview=handler(snapshot)
        def request(path,host="127.0.0.1:8768"):
            instance=object.__new__(Preview)
            instance.path=path;instance.headers={"Host":host};instance.wfile=BytesIO();instance.code=None
            instance.send_response=lambda code:setattr(instance,"code",code)
            instance.send_error=lambda code,*args:setattr(instance,"code",code)
            instance.send_header=lambda *args:None;instance.end_headers=lambda:None
            instance.do_GET();return instance
        self.assertEqual(request("/api/summary").wfile.getvalue(),b'{"schema":1}')
        self.assertEqual(request("/collector.py").code,404)
        self.assertEqual(request("/data/snapshot.json").code,404)
        self.assertEqual(request("/../../config/deployment.json").code,404)
        self.assertEqual(request("/","unexpected.example").code,403)
        domain="homehost.example.ts.net"
        self.assertEqual(request("/api/summary",domain).code,200)
        self.assertEqual(request("/api/summary",domain.upper()+".:443").code,200)
        self.assertEqual(request("/api/summary",domain+".evil.example").code,403)
        self.assertEqual(request("/api/summary","another-device.example.ts.net").code,403)

    def test_offline_preview_embeds_diagrams_for_display_and_export(self):
        from export_preview import export
        fixture=Path(__file__).parent/'fixtures/snapshot.json'
        output=export(fixture,self.root/'preview.html').read_text()
        self.assertIn('href="#architecture"',output)
        self.assertIn('id="architecture-map" src="data:image/svg+xml;base64,',output)
        self.assertIn('id="architecture-download" href="data:image/svg+xml;base64,',output)
        self.assertNotIn('"/system-map.svg"',output)
        self.assertIn('href="#system"',output)
        self.assertIn('id="system-map" src="data:image/svg+xml;base64,',output)
        self.assertIn('id="system-download" href="data:image/svg+xml;base64,',output)
        self.assertNotIn('"/system-workspace.svg"',output)


if __name__ == "__main__": unittest.main()
