import unittest
from unittest.mock import patch

import server


def status(simulated=True,count=1,state="PAUSED"):
    return dict(simulated=simulated,devices=[{}],nodes=[
        dict(source_id=i+1,state=state) for i in range(count)])


class ControlTests(unittest.TestCase):
    def setUp(self):
        obj = patch.object(server,"target")
        self.addCleanup(obj.stop)
        self.process = obj.start().return_value
        invoke = patch.object(server,"invoke")
        self.addCleanup(invoke.stop)
        self.invoke = invoke.start()

    def refused(self, current, source, op):
        self.invoke.return_value=current
        with self.assertRaises(ValueError):
            server.oceanview_control(source,op)
        self.invoke.assert_called_once_with(self.process,"status")

    def test_physical_never_controlled(self):
        self.refused(status(simulated=False),1,"play")

    def test_reject_ambiguous(self):
        self.refused(status(count=2),1,"play")

    def test_reject_missing(self):
        self.refused(status(count=0),1,"play")

    def test_wrong_source(self):
        self.refused(status(),22,"play")

    def test_step_only_when_paused(self):
        self.refused(status(state="FREE_RUNNING"),1,"step")

    def test_pause_idempotent(self):
        self.invoke.return_value=status()
        self.assertFalse(server.oceanview_control(1,"pause")["changed"])
        self.invoke.assert_called_once_with(self.process,"status")

    @patch("server.time.sleep")
    def test_no_automatic_control_retry(self, _):
        self.invoke.return_value=status()
        with self.assertRaises(RuntimeError):
            server.oceanview_control(1,"play")
        self.assertEqual([c.args[1] for c in self.invoke.call_args_list].count("play"),1)
