from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"bin"))
import linkoding as link


class Linkoding(unittest.TestCase):
    def ladder(self, mode, answers):
        calls = []
        def attempt(flags):
            calls.append(flags)
            result = answers.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        result = link.dispatch(mode, 2, attempt)
        self.assertFalse(answers)
        return result, calls

    def test_ladders(self):
        self.assertEqual(self.ladder("rich",[link.OVERSIZE,"#r:abc"])[1],
                         [{"rich":True,"version":2},{"rich":True,"version":3,"b64Src":True}])
        self.assertEqual(self.ladder("safe",[subprocess.TimeoutExpired("encode",15),"#abc"])[1],
                         [{"safe":True,"version":2},{"version":4}])
        self.assertEqual(self.ladder("rich",[RuntimeError(),"#abc"])[1],
                         [{"rich":True,"version":2}]*2)
        self.assertEqual(self.ladder("make",["#share:abc"])[1],[{"make":True}])
        with self.assertRaises(ValueError):
            self.ladder("safe",[link.OVERSIZE,link.OVERSIZE])
        with self.assertRaises(ValueError):
            self.ladder("make",[link.OVERSIZE])

    def test_bases(self):
        for value in ["app.shel.sh/make","app.shel.sh/make/", "https://app.shel.sh/make///"]:
            self.assertEqual(link.base(value,"fallback"),"https://app.shel.sh/make/")
        self.assertEqual(link.base("http://localhost:8080/site","fallback"),"http://localhost:8080/site/")
        for value in ["javascript://nowhere","a.example/#fragment","user@host","a.example/?q","bad host"]:
            with self.assertRaises(ValueError):
                link.base(value,"fallback")
