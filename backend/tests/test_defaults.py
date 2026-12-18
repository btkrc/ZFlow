"""公开默认配置、旧库保护和按市场隔离的查询参数。"""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.__main__ import main
from backend.api import create_app
from backend.storage import Store


class PublicDefaults(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"test.sqlite"
        env = {k:v for k,v in os.environ.items() if not k.startswith("ZFLOW_")}
        env["ZFLOW_DB"] = str(self.path)
        config = patch.dict(os.environ,env,clear=True)
        config.start()
        self.addCleanup(config.stop)
        self.client = TestClient(create_app())
        self.addCleanup(self.client.close)

    def cli(self,*args):
        with patch("sys.argv",["backend",*args]),redirect_stdout(io.StringIO()):
            main()

    def test_display_without_subscription(self):
        self.cli("list")
        status = self.client.get("/api/v1/system").json()
        self.assertEqual(status["default_product"],"BTC-USD")
        self.assertEqual(status["markets"],[])
        os.environ.update(ZFLOW_DEFAULT="ALEO-USD",ZFLOW_MONITORS="ETH-USD")
        self.cli("list")
        self.assertEqual(self.client.get("/api/v1/system").json()["default_product"],"ALEO-USD")
        self.assertEqual(self.client.get("/api/v1/monitors").json(),{})
        os.environ["ZFLOW_ADMIN_TOKEN"] = "x"*32
        result = self.client.post("/api/v1/monitors/BTC-USD/add",headers={"Authorization":"Bearer "+"x"*32})
        self.assertEqual(result.json(),{"BTC-USD":"active"})

    def test_initial_list_and_existing_states(self):
        os.environ["ZFLOW_MONITORS"]="ALEO-USD, ETH-USD,BTC-USD,ALEO-USD"
        self.cli("list")
        self.cli("pause","ALEO-USD")
        self.cli("remove","BTC-USD")
        os.environ["ZFLOW_MONITORS"]="NEW-USD,BTC-USD"
        self.cli("list")
        with Store(self.path,"",3).db() as db:
            self.assertEqual(dict(db.execute("SELECT * FROM monitors")),
                             {"ALEO-USD":"paused","BTC-USD":"removed","ETH-USD":"active"})

    def test_invalid_list_can_be_corrected(self):
        for value in ("BAD","A-USD,B-USD,C-USD,D-USD"):
            with self.assertRaises(ValueError):
                Store(self.path,value,3)
        self.assertEqual(Store(self.path,"BTC-USD",3).monitors(),{"BTC-USD":"active"})

    def test_market_filters(self):
        self.cli("list")
        os.environ.update(ZFLOW_MINIMUM_ALEO_USD="1.2",ZFLOW_LARGE_SIZE_ALEO_USD="10000",
                          ZFLOW_LARGE_VALUE_BTC_USD="50000",ZFLOW_DEPTH_FRACTION_BTC_USD="0.05")
        def flow(p,**kw):
            return self.client.get("/api/v1/flow",params=dict(product=p,**kw)).json()
        a,b,c = map(flow,["ALEO-USD","BTC-USD","ETH-USD"])
        self.assertEqual((a["minimum"],a["thresholds"]["quantity"]),("1.2","10000"))
        self.assertEqual(b["thresholds"],dict(quantity=None,notional="50000",fraction="0.05"))
        self.assertEqual(b["minimum"],"0")
        self.assertFalse(any(c["thresholds"].values()))
        self.assertEqual(flow("ALEO-USD",minimum=0)["data"]["minimum"],"0")
        self.assertEqual(flow("BTC-USD",large_value=3)["thresholds"]["notional"],"3")
        os.environ["ZFLOW_MINIMUM_BTC_USD"]="NaN"
        self.assertEqual(self.client.get("/api/v1/flow?product=BTC-USD").status_code,422)

    def test_preview_does_not_filter_shared_cache(self):
        os.environ["ZFLOW_MINIMUM_BTC_USD"]="10"
        original = dict(trades=[dict(value=1),dict(value=10)])
        with patch("backend.api.public",return_value=original):
            url = "/api/v1/public?product=BTC-USD&preview=true"
            self.assertEqual(self.client.get(url).json()["trades"],[dict(value=10)])
            self.assertEqual(self.client.get(url+"&minimum=0").json()["trades"],original["trades"])
            self.assertEqual(len(original["trades"]),2)

    def test_unfiltered_minutes(self):
        self.cli("list")
        os.environ["ZFLOW_MINIMUM_BTC_USD"]="10"
        url = "/api/v1/minutes?product=BTC-USD"
        with patch("backend.api.summary",return_value={}):
            self.assertEqual(self.client.get(url).json()["minimum"],"0")
            self.assertEqual(self.client.get(url+"&minimum=5").status_code,422)
