import tempfile,unittest
from pathlib import Path
from datetime import date,datetime,timezone,timedelta
from unittest.mock import patch
from mochi_model import local_clock,talk
from mochi.application import MochiApplication
from run import build_runtime
class DateArithmetic(unittest.TestCase):
    def test_independent_calendar_oracle(self):
        for d,n,unit,direction in [(date(2024,2,28),2,"days",1),(date(2028,2,29),3,"weeks",-1),(date(2030,1,1),1,"day",-1),(date(2026,12,31),2,"weeks",1)]:
            p=f"What date is {n} {unit} {'after' if direction>0 else 'before'} {d.isoformat()}?"
            expected=d+timedelta(days=direction*n*(7 if unit=="weeks" else 1))
            self.assertIn(expected.isoformat(),local_clock.date_arithmetic_reply(p))
        self.assertIn("2028-02-08",local_clock.date_arithmetic_reply("What day of the week is three weeks before February 29, 2028?"))
        self.assertIn("Thursday",local_clock.date_arithmetic_reply("What weekday is 31 December 2026?"))
        self.assertIn("2 days",local_clock.date_arithmetic_reply("How many days between 2024-02-28 and 2024-03-01?"))
        self.assertIn("-2 days",local_clock.date_arithmetic_reply("How many days from 2024-03-01 to 2024-02-28?"))
    def test_relative_local_clock(self):
        with tempfile.TemporaryDirectory() as t:
            c=local_clock.LocalClock(Path(t)/"clock.json")
            with patch.object(c,"local",return_value=datetime(2030,1,31,tzinfo=timezone.utc)):
                for p,e in (("What day will it be in two days?","2030-02-02"),("What date was 2 weeks ago?","2030-01-17"),("What date will it be 3 days from now?","2030-02-03"),("How many days until February 2, 2030?","2 calendar days")):
                    self.assertIn(e,local_clock.date_arithmetic_reply(p,c))
    def test_invalid_and_non_calendar_boundary(self):
        for p in ("What date is two days after 2026-02-30?","What date is negative two days before 2026-01-01?","What date is 100000 weeks after 2026-01-01?"):
            self.assertIn("can't calculate",local_clock.date_arithmetic_reply(p))
        for p in ("what date is three business days after 2027-01-01","what date is 2 months after January 31, 2027","what date is 3 days after 02/03/2027","remember what date is 2 days after 2027-01-01","what date is 3 days after 2027-01-01 in Toronto"):
            self.assertIsNone(local_clock.date_arithmetic_reply(p),p)
    def test_native_no_model_or_memory(self):
        class NoCall:
            def generate(self,**kw):raise AssertionError("model cannot be called")
        with tempfile.TemporaryDirectory() as t,patch.dict('os.environ',{'MOCHI_BRAIN':'off','MOCHI_OFFLINE_LOCK':'1'}):
            app=MochiApplication(build_runtime(Path(t)))
            app.connect_agent(agent_id="mochi-local",identity={"name":"Mochi"},adapter=NoCall(),consent=True,operator_authorized=True,declared_capabilities=["text_generation"])
            before=app.runtime.memory.records_for_agent("mochi-local")
            r=talk.respond(app,"mochi-local","What date is 9 days after 2027-12-28?",session_id="date-fresh-session")
            self.assertIn("2028-01-06",r["text"]);self.assertTrue(r["private_turn"]);self.assertFalse(r["history_retained"])
            self.assertEqual(app.runtime.memory.records_for_agent("mochi-local"),before)
