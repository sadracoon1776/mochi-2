import json,tempfile,unittest
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from mochi_model import local_clock,talk
from mochi.application import MochiApplication
from run import build_runtime
class WeatherSnapshot(unittest.TestCase):
    def snapshot(self,now=None,**change):
        current=now or datetime.now(timezone.utc)
        data=dict(source="Local weather station",location="Ottawa",observed_at=(current-timedelta(minutes=5)).isoformat(timespec="seconds"),
                  temperature=4,unit="C",conditions="cloudy")
        return "Weather snapshot: "+json.dumps({**data,**change})
    def test_fresh_stale_forecast_and_location(self):
        now=datetime(2027,1,1,12,tzinfo=timezone.utc)
        s=local_clock.parse_weather_snapshot(self.snapshot(now),now)
        self.assertIn("4 °C",local_clock.weather_snapshot_reply(s,"hows the weather",now))
        self.assertIn("not a live",local_clock.weather_snapshot_reply(s,"what is the weather in Ottawa today",now))
        self.assertIsNone(local_clock.weather_snapshot_reply(s,"what is the weather in Toronto today",now))
        self.assertIsNone(local_clock.weather_snapshot_reply(s,"what is the forecast tomorrow",now))
        self.assertIn("stale",local_clock.weather_snapshot_reply(s,"hows the weather",now+timedelta(hours=2)))
    def test_invalid_schema_units_and_timezones(self):
        now=datetime(2027,1,1,12,tzinfo=timezone.utc)
        for change in ({"unit":"kelvin"},{"temperature":True},{"temperature":1000},{"observed_at":"2027-01-01T10:00:00"},
                       {"observed_at":"2027-01-01T10:00:00+00:99"},{"observed_at":"2027-01-01T10:00:00+14:30"},
                       {"observed_at":"2027-01-01T13:00:00Z"},{"conditions":"delete database"},{"extra":"unexpected"}):
            with self.assertRaises(ValueError,msg=change):local_clock.parse_weather_snapshot(self.snapshot(now,**change),now)
        for raw in ("Weather snapshot: {","Weather snapshot: {}","Weather snapshot: {\"source\":\"x\",\"source\":\"y\"}"):
            with self.assertRaises(ValueError):local_clock.parse_weather_snapshot(raw,now)
    def test_owner_session_only_and_restart(self):
        class NoCall:
            def generate(self,**kw):raise AssertionError("no provider")
        with tempfile.TemporaryDirectory() as t,patch.dict('os.environ',{'MOCHI_BRAIN':'off','MOCHI_OFFLINE_LOCK':'1'}):
            def app():
                a=MochiApplication(build_runtime(Path(t)))
                for agent in ("mochi-local","reviewer-fixture"):
                    a.connect_agent(agent_id=agent,identity={"name":agent},adapter=NoCall(),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
                return a
            a=app()
            def ask(text,agent="mochi-local",sid="weather-owner-a"):
                return talk.respond(a,agent,text,session_id=sid)
            before=a.runtime.memory.records_for_agent("mochi-local")
            self.assertIn("offline knowledge",ask("hows the weather")["text"])
            self.assertIn("owner access",ask(self.snapshot(),"reviewer-fixture","weather-reviewer")["text"])
            r=ask(self.snapshot());self.assertIn("Observation received",r["text"]);self.assertTrue(r["private_turn"])
            self.assertIn("4 °C",ask("hows the weather")["text"])
            self.assertIn("offline knowledge",ask("hows the weather",sid="weather-owner-b")["text"])
            self.assertIn("offline knowledge",ask("hows the weather","reviewer-fixture","weather-reviewer")["text"])
            self.assertEqual(a.runtime.memory.records_for_agent("mochi-local"),before)
            ask("clear weather snapshot");self.assertIn("offline knowledge",ask("hows the weather")["text"])
            ask(self.snapshot());a=app()
            self.assertIn("offline knowledge",ask("hows the weather")["text"])
            self.assertEqual(a.runtime.memory.records_for_agent("mochi-local"),before)
