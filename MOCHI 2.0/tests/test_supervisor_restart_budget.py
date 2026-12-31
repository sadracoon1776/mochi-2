"""Fault isolation for repeated reconnects and stale health observations."""
import test_supervisor as base
from test_supervisor import FakeCameraAdapter
import threading,time,unittest

class RestartBudgetTests(unittest.TestCase):
    setUp=base.SupervisorTests.setUp
    tearDown=base.SupervisorTests.tearDown
    def test_synchronous_disconnect_is_not_reported_as_successful_start(self):
        s=self.supervisor.adapters
        class Flaky(FakeCameraAdapter):
            def start(self,on_observation,on_disconnect):
                super().start(on_observation,on_disconnect)
                self.running=False
                on_disconnect("disconnect inside start")
        a=Flaky()
        s.register("flaky","camera-agent",a,enabled=True,consent=True,operator_authorized=True)
        self.supervisor.start(host_start_authorized=True)
        deadline=time.monotonic()+2
        while time.monotonic()<deadline:
            with s._lock:recovering="flaky" in s._recovering
            if not recovering:break
            time.sleep(.01)
        result=s.status("flaky")
        self.assertEqual(result["status"],"failed")
        self.assertEqual(result["last_error"],"automatic_restart_budget_exhausted")
        self.assertEqual(result["restarts"],3)

    def test_repeated_disconnects_are_bounded_and_other_adapter_remains_running(self):
        s=self.supervisor.adapters
        a,b=FakeCameraAdapter(),FakeCameraAdapter()
        for name,adapter in (("unstable",a),("healthy",b)):
            s.register(name,"camera-agent",adapter,enabled=True,consent=True,operator_authorized=True)
        self.supervisor.start(host_start_authorized=True)
        for _ in range(8):
            a.on_disconnect("temporary failure")
            deadline=time.monotonic()+2
            while time.monotonic()<deadline:
                with s._lock:recovering="unstable" in s._recovering
                if not recovering:break
                time.sleep(.005)
        result=s.status("unstable")
        self.assertEqual(result["restarts"],3)
        self.assertEqual(result["status"],"failed")
        self.assertEqual(result["last_error"],"automatic_restart_budget_exhausted")
        self.assertEqual(s.status("healthy")["status"],"running")
        self.assertEqual(s.start("unstable")["status"],"running")

    def test_health_from_old_generation_cannot_degrade_restarted_adapter(self):
        s=self.supervisor.adapters
        a=FakeCameraAdapter()
        s.register("camera","camera-agent",a,enabled=True,consent=True,operator_authorized=True)
        self.supervisor.start(host_start_authorized=True)
        entered=threading.Event();release=threading.Event();count=[0]
        def health():
            count[0]+=1
            if count[0]==1:
                entered.set()
                release.wait(2)
                return False
            return True
        a.health=health
        worker=threading.Thread(target=lambda:s.status("camera"))
        worker.start()
        try:
            self.assertTrue(entered.wait(1))
            s.stop("camera")
            self.assertEqual(s.start("camera")["status"],"running")
        finally:
            release.set();worker.join(2)
        self.assertEqual(s.status("camera")["status"],"running")
        self.assertTrue(s.status("camera")["healthy"])
