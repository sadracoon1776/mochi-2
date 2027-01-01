import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from mochi_model import local_clock,talk
from mochi.application import MochiApplication
from run import build_runtime
class LiveWeatherBoundary(unittest.TestCase):
    def test_current_weather_requests(self):
        for q in ("hows the weather","How's the weather today?","What's the weather like in Ottawa today?","what is the forecast tomorrow","is it raining outside","what is the current temperature in Toronto"):
            x=local_clock.live_weather_reply(q)
            self.assertIsNotNone(x,q);self.assertIn("don't have live weather",x);self.assertIn("won't guess",x)
    def test_nonlive_questions_not_intercepted(self):
        for q in ("what is weather","What is weathering?","what is the weather like in winter","what is the weather like in July","tell me a story about rain","quote: hows the weather","remember the forecast is sunny","how does weather work","what is the temperature at which water boils","what is the weather like in 1950"):
            self.assertIsNone(local_clock.live_weather_reply(q),q)
    def test_no_native_or_provider_generation_or_memory(self):
        class NoCall:
            def generate(self,**kw):raise AssertionError("weather route should not call a model")
        with tempfile.TemporaryDirectory() as t,patch.dict('os.environ',{'MOCHI_BRAIN':'off','MOCHI_OFFLINE_LOCK':'1'}):
            app=MochiApplication(build_runtime(Path(t)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=NoCall(),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            before=app.runtime.memory.records_for_agent("mochi-local")
            for q in ("hows the weather","what is the weather today in Ottawa","is it snowing"):
                r=talk.respond(app,"mochi-local",q,session_id="weather-test")
                self.assertIn("offline knowledge",r["text"]);self.assertTrue(r["private_turn"])
                self.assertFalse(r["history_retained"])
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)
