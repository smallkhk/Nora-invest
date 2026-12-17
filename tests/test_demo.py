import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import time
import unittest
from urllib.parse import urlencode
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import main
import bot


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        changes = patch.multiple(main, DB=Path(self.folder.name) / "test.sqlite", TOKEN="test-only", ADMIN=91, PREVIEW=False)
        changes.start()
        self.addCleanup(changes.stop)
        main.launch_attempts.clear()
        self.client = TestClient(main.app)

    def launch(self, user=10, age=0):
        data = {"auth_date": str(int(time.time())-age), "user": json.dumps({"id":user,"first_name":"Demo"})}
        key = hmac.digest(b"WebAppData", b"test-only", "sha256")
        data["hash"] = hmac.new(key,"\n".join(f"{k}={v}" for k,v in sorted(data.items())).encode(),hashlib.sha256).hexdigest()
        return urlencode(data)

    def headers(self,user=10):
        response=self.client.post("/api/auth/telegram",json={"init_data":self.launch(user)})
        self.assertEqual(response.status_code,200,response.text)
        return {"Authorization":"Bearer "+response.json()["token"]}

    def test_authentication_and_replay(self):
        signed=self.launch()
        self.assertEqual(self.client.get("/api/me").status_code,401)
        self.assertEqual(self.client.post("/api/auth/local-preview").status_code,404)
        for invalid in (signed.replace("Demo","Other"), self.launch(age=400),signed+"&user=invalid"):
            self.assertEqual(self.client.post("/api/auth/telegram",json={"init_data":invalid}).status_code,401)
        self.assertEqual(self.client.post("/api/auth/telegram",json={"init_data":signed}).status_code,200)
        self.assertEqual(self.client.post("/api/auth/telegram",json={"init_data":signed}).status_code,409)

    def test_wallet_reserve_and_ownership(self):
        h=self.headers()
        other=self.headers(11)
        staff=self.headers(91)
        deposit={"network":"ETH","amount":"1.000000000000000001","key":"deposit-key-01"}
        first=self.client.post("/api/demo/deposits",json=deposit,headers=h)
        self.assertEqual(first.status_code,200,first.text)
        self.assertEqual(first.json(),self.client.post("/api/demo/deposits",json=deposit,headers=h).json())
        self.assertEqual(self.client.get(f"/api/requests/{first.json()['id']}",headers=other).status_code,404)
        self.assertEqual(self.client.get("/api/ops",headers=other).status_code,403)
        draft=self.client.post("/api/demo/withdrawals/preview",json={**deposit,"key":"withdraw-key-01","amount":"0.25","destination":"demo:wallet"},headers=h).json()
        path=f"/api/demo/withdrawals/{draft['id']}/confirm"
        self.assertEqual(self.client.post(path,headers=other).status_code,404)
        self.assertEqual(self.client.post(path,headers=h).json()["state"],"pending")
        self.assertEqual(self.client.post(path,headers=h).json()["state"],"pending")
        held=self.client.get("/api/portfolio",headers=h).json()["assets"][1]
        self.assertEqual((held["available"],held["reserved"]),("0.750000000000000001","0.25"))
        self.assertEqual(self.client.post(f"/api/ops/review/payout/{draft['id']}/decline",headers=staff).status_code,200)
        self.assertEqual(self.client.get("/api/portfolio",headers=h).json()["assets"][1]["available"],deposit["amount"])
        self.assertTrue(self.client.get("/api/statements/all/pdf",headers=h).content.startswith(b"%PDF"))
        self.assertIn("SIMULATED",self.client.get("/api/statements/all/csv",headers=h).text)

    def test_support_and_legacy(self):
        h=self.headers()
        other=self.headers(11)
        staff=self.headers(91)
        ticket=self.client.post("/api/support/tickets",headers=h,json={"subject":"A demo issue","body":"Please help"}).json()
        self.assertEqual(self.client.get(f"/api/support/tickets/{ticket['id']}",headers=other).status_code,404)
        reply=self.client.post(f"/api/ops/tickets/{ticket['id']}/resolve",headers=staff,json={"body":"Resolved in demo."})
        self.assertEqual(reply.json()["status"],"resolved")
        self.assertEqual(self.client.post(f"/api/support/tickets/{ticket['id']}/messages",headers=h,json={"body":"another"}).status_code,409)
        db=bot.open_store(":memory:")
        self.assertIn("NORA INVEST",bot.reply(db,2,1,"/portfolio")[0])
        self.assertIn("Operations dashboard",bot.reply(db,1,1,"/admin")[0])
        db.close()

    def test_linked_ledger_and_live_claim(self):
        path=Path(self.folder.name)/"bot.sqlite"
        bot_db=bot.open_store(path)
        address="0x"+"12"*20
        with bot_db:
            bot_db.execute("INSERT INTO users VALUES (10),(11)")
            bot_db.execute("INSERT INTO wallets VALUES ('ETH',?)",(address,))
            bot.finance.entry(bot_db,10,"ETH",2*10**18,"deposit","fixture-real-ledger","test")
        with patch.multiple(main,LEDGER=str(path),DEPOSITS=True):
            h=self.headers()
            other=self.headers(11)
            view=self.client.get("/api/portfolio",headers=h).json()
            self.assertFalse(view["demo"])
            self.assertEqual(view["assets"][1]["available"],"2")
            self.assertIsNone(view["assets"][1]["estimated_usd"])
            self.assertEqual(self.client.get("/api/linked/wallets",headers=h).json()["wallets"][0]["address"],address)
            claim={"network":"ETH","address":address,"txid":"0x"+"fa"*32}
            self.assertEqual(self.client.post("/api/linked/deposits",headers=h,json={**claim,"address":"changed"}).status_code,409)
            self.assertEqual(self.client.post("/api/linked/deposits",headers=h,json=claim).status_code,200)
            self.assertEqual(bot_db.execute("SELECT state FROM requests WHERE id=1").fetchone()[0],"pending")
            self.assertEqual(self.client.get("/api/requests/1",headers=other).status_code,404)
            self.assertEqual(self.client.post("/api/demo/deposits",headers=h,json={"network":"ETH","amount":"1","key":"demo-only-key"}).status_code,403)
            self.assertEqual(bot.finance.balance(bot_db,10,"ETH"),2*10**18)
        bot_db.close()

    def test_linked_withdrawal_reuses_bot_reserve(self):
        path=Path(self.folder.name)/"bot-withdraw.sqlite"
        connection=bot.open_store(path)
        address="0x"+"12"*20
        with connection:
            connection.execute("INSERT INTO users VALUES (10),(11)")
            bot.finance.entry(connection,10,"ETH",10**18,"deposit","initial","test")
        with patch.object(main,"LEDGER",str(path)):
            h=self.headers()
            other=self.headers(11)
            fields={"network":"ETH","address":address}
            saved=self.client.put("/api/linked/withdrawal-addresses",headers=h,json=fields)
            self.assertEqual(saved.json()["addresses"],[fields])
            self.assertEqual(self.client.get("/api/linked/withdrawal-addresses",headers=other).json()["addresses"],[])
            body={**fields,"amount":"0.25"}
            preview=self.client.post("/api/linked/withdrawals/preview",headers=h,json=body)
            self.assertEqual(preview.status_code,200,preview.text)
            rid=preview.json()["id"]
            self.assertEqual(self.client.post("/api/linked/withdrawals/preview",headers=h,json=body).json()["id"],rid)
            action=f"/api/linked/withdrawals/{rid}/confirm"
            self.assertEqual(self.client.post(action,headers=other).status_code,404)
            with connection:
                connection.execute("INSERT INTO account_controls VALUES (10,1)")
            self.assertEqual(self.client.post(action,headers=h).status_code,409)
            with connection:
                connection.execute("DELETE FROM account_controls WHERE user_id=10")
            self.assertEqual(self.client.post(action,headers=h).json()["state"],"pending")
            self.assertEqual(self.client.post(action,headers=h).json()["state"],"pending")
            self.assertEqual(bot.finance.balance(connection,10,"ETH"),75*10**16)
            self.assertIn("withdrawals",bot.reply(connection,91,91,"/admin")[0])
            bot.finance.settle(connection,rid,"reject","test decline")
            self.assertEqual(bot.finance.balance(connection,10,"ETH"),10**18)
            self.assertEqual(self.client.post(action,headers=h).json()["state"],"reject")
            second=self.client.post("/api/linked/withdrawals/preview",headers=h,json=body).json()["id"]
            self.assertEqual(self.client.post(f"/api/linked/withdrawals/{second}/cancel",headers=h).json()["state"],"expired")
            self.assertEqual(self.client.post(f"/api/linked/withdrawals/{second}/confirm",headers=h).status_code,409)
        connection.close()

    def test_branding_is_admin_only_and_shared(self):
        path=Path(self.folder.name)/"brands.sqlite"
        db=bot.open_store(path)
        with patch.object(main,"LEDGER",str(path)):
            staff=self.headers(91)
            other=self.headers(10)
            endpoint="/api/linked/branding"
            self.assertEqual(self.client.put(endpoint,headers=other,json={"name":"Other Brand"}).status_code,403)
            self.assertEqual(self.client.put(endpoint,headers=staff,json={"name":"Bad\nName"}).status_code,422)
            self.assertEqual(self.client.put(endpoint,headers=staff,json={"name":"Nora & Markets"}).json()["name"],"Nora & Markets")
            self.assertEqual(self.client.get("/api/me",headers=other).json()["brand"],"Nora & Markets")
            bot.reply(db,91,91,"/admin_brand")
            bot.reply(db,91,91,"North & Stone")
            self.assertEqual(self.client.get("/api/me",headers=staff).json()["brand"],"North & Stone")
            self.assertIn("NORTH &amp; STONE",bot.branding.heading("<b>NORA INVEST  /  ACCOUNT</b>",bot.branding.name(db)))
        db.close()

    def test_theme_default_and_admin_only_save(self):
        path=Path(self.folder.name)/"appearance.sqlite"
        bot.open_store(path).close()
        with patch.object(main,"LEDGER",str(path)):
            staff=self.headers(91)
            other=self.headers(10)
            endpoint="/api/linked/theme"
            self.assertEqual(self.client.get("/api/me",headers=other).json()["theme"],"obsidian")
            self.assertEqual(self.client.put(endpoint,headers=other,json={"theme":"pearl"}).status_code,403)
            self.assertEqual(self.client.put(endpoint,headers=staff,json={"theme":"unknown"}).status_code,422)
            self.assertEqual(self.client.put(endpoint,headers=staff,json={"theme":"pearl"}).json()["theme"],"pearl")
            self.assertEqual(self.client.get("/api/me",headers=other).json()["theme"],"pearl")
        self.assertEqual(len(bot.branding.THEME_IDS),10)

    def test_linked_inbox_and_support_thread(self):
        path=Path(self.folder.name)/"inbox.sqlite"
        db=bot.open_store(path)
        address="0x"+"12"*20
        with db:
            db.execute("INSERT INTO users VALUES (10),(11),(91)")
            db.execute("INSERT INTO wallets VALUES ('ETH',?)",(address,))
            bot.finance.entry(db,10,"ETH",10**18,"deposit","opening","test")
        with patch.object(main,"LEDGER",str(path)):
            staff,owner,other=self.headers(91),self.headers(10),self.headers(11)
            self.assertEqual(self.client.get("/api/linked/inbox",headers=other).status_code,403)
            fields={"network":"ETH","address":address,"amount":"0.25"}
            rid=self.client.post("/api/linked/withdrawals/preview",headers=owner,json=fields).json()["id"]
            self.client.post(f"/api/linked/withdrawals/{rid}/confirm",headers=owner).raise_for_status()
            overview=self.client.get("/api/linked/inbox",headers=staff).json()
            self.assertEqual(overview["counts"]["withdrawal"],1)
            ticket=self.client.post("/api/linked/support",headers=owner,json={"message":"Need help","request_id":rid}).json()
            url=f"/api/linked/support/{ticket['id']}"
            self.assertEqual(self.client.get(url,headers=other).status_code,404)
            self.assertEqual(self.client.post(url,headers=owner,json={"message":"close please","resolve":True}).status_code,403)
            reply=self.client.post(url,headers=staff,json={"message":"Request reviewed.","resolve":True})
            self.assertEqual(reply.json()["status"],"resolved")
            self.assertTrue(self.client.get(url,headers=owner).json()["messages"][-1]["staff"])
            decision=f"/api/linked/inbox/requests/{rid}"
            self.assertEqual(self.client.post(decision,headers=staff,json={"action":"reject","proof":"Requested by customer"}).status_code,200)
            self.assertEqual(self.client.post(decision,headers=staff,json={"action":"reject","proof":"Already closed"}).status_code,409)
            self.assertEqual(bot.finance.balance(db,10,"ETH"),10**18)
        db.close()

    def test_refuses_legacy_database(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"legacy.sqlite"
            bot.open_store(path).close()
            with patch.object(main,"DB",path),self.assertRaises(RuntimeError):
                main.connect()


if __name__ == "__main__":
    unittest.main()
