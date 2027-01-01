import tempfile,unittest
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import patch
from mochi_model import local_clock,talk
from mochi.application import MochiApplication
from run import build_runtime

class SeasonCalendar(unittest.TestCase):
    def test_all_temperate_seasons_and_hemispheres(self):
        for name,north,south in [('summer','June through August','December through February'),('spring','March through May','September through November'),('winter','December through February','June through August'),('fall','September through November','March through May')]:
            self.assertIn(north,local_clock.season_reply(f"When is {name} in the northern hemisphere?"))
            s=local_clock.season_reply(f"When does {name} begin in the southern hemisphere?")
            self.assertIn(south,s);self.assertNotIn('Northern Hemisphere',s)
        x=local_clock.season_reply("When is summer?")
        self.assertIn('Which hemisphere',x);self.assertIn('approximate',x)
    def test_explicit_convention_and_now(self):
        x=local_clock.season_reply("When is astronomical fall?")
        self.assertNotIn('meteorological:',x);self.assertIn('equinox',x)
        x=local_clock.season_reply("When is meteorological spring?")
        self.assertNotIn('astronomical:',x)
        with tempfile.TemporaryDirectory() as t:
            c=local_clock.LocalClock(Path(t)/"clock.json")
            with patch.object(c,'local',return_value=datetime(2030,1,3,tzinfo=timezone.utc)):
                x=local_clock.season_reply("What season is it now?",c)
                self.assertIn("2030-01-03",x);self.assertIn("Northern Hemisphere: winter",x);self.assertIn("Southern Hemisphere: summer",x)
        self.assertIn("Northern Hemisphere: summer",local_clock.season_reply("What season is July?"))
    def test_not_a_forecast_or_other_statement(self):
        for q in ("summer is hot","when does summer start in Canada","when is summer 2030","tell me a story about summer","what is summer sausage","remember summer is fun","when is spring break","when is summer in the equatorial zone"):
            self.assertIsNone(local_clock.season_reply(q),q)
    def test_actual_native_entrypoint_no_durable_memory(self):
        class Tiny:
            def generate(self,**kw):return talk.UNKNOWN
        with tempfile.TemporaryDirectory() as t,patch.dict('os.environ',{'MOCHI_BRAIN':'off','MOCHI_OFFLINE_LOCK':'1'}):
            app=MochiApplication(build_runtime(Path(t)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=Tiny(),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            before=app.runtime.memory.records_for_agent("mochi-local")
            for q in ("when is summer","what season is December","when is meteorological winter in the southern hemisphere","when is astronomical spring"):
                r=talk.respond(app,"mochi-local",q,session_id="season-test-integration")
                self.assertIn("Hemisphere",r["text"]);self.assertTrue(r["private_turn"]);self.assertFalse(r["history_retained"])
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)
