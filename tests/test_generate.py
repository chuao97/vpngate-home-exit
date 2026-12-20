import base64
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import generate as g


def fake_row(host, ip, cc, proto="tcp", port=1194, speed=1000):
    cfg = f"""client
dev tun
proto {proto}
remote {ip} {port}
cipher AES-128-CBC
auth SHA1
<ca>
-----BEGIN CERTIFICATE-----
FAKECA
-----END CERTIFICATE-----
</ca>
<cert>
FAKECERT
</cert>
<key>
FAKEKEY
</key>
"""
    return {
        "#HostName": host, "IP": ip, "CountryShort": cc,
        "Speed": str(speed), "Score": "100",
        "OpenVPN_ConfigData_Base64": base64.b64encode(cfg.encode()).decode(),
    }


FRONTS = [
    {"name": "日本01", "type": "vless", "server": "jp1.example.com", "port": 443},
    {"name": "日本02-anytls", "type": "anytls", "server": "jp2.example.com", "port": 443},
    {"name": "美国01", "type": "vless", "server": "us1.example.com", "port": 443},
]


class TestGenerate(unittest.TestCase):
    def setUp(self):
        self.rows = [
            fake_row("jp-a", "192.0.2.1", "JP"),
            fake_row("jp-b", "192.0.2.2", "JP"),
            fake_row("jp-udp", "192.0.2.3", "JP", proto="udp"),
            fake_row("jp-dirty", "192.0.2.4", "JP"),
            fake_row("kr-a", "192.0.2.5", "KR"),
            fake_row("kr-b", "192.0.2.6", "KR"),
            fake_row("vn-only", "192.0.2.7", "VN"),
        ]
        self.scores = {f"192.0.2.{i}": {"trust_score": 95} for i in range(1, 8)}
        self.scores["192.0.2.4"] = {"trust_score": 40}

    def test_front_auto_excludes_anytls_and_prefers_jp_vless(self):
        self.assertEqual(g.pick_front_auto(FRONTS, {"anytls"}), ["日本01"])

    def test_selection_filters_udp_and_low_trust(self):
        sel = g.select_home_nodes(self.rows, ["JP", "KR", "VN"], self.scores, 90)
        hosts = {x["host"] for x in sel}
        self.assertNotIn("jp-udp", hosts)
        self.assertNotIn("jp-dirty", hosts)
        self.assertEqual(len(sel), 5)

    def test_config_groups_and_no_dummy_cert(self):
        sel = g.select_home_nodes(self.rows, ["JP", "KR", "VN"], self.scores, 90)
        config, counts = g.build_config(FRONTS, ["日本01"], sel, ["JP", "KR", "VN"])
        # VN has a single node -> dropped entirely
        self.assertEqual(counts, {"JP": 2, "KR": 2})
        group_names = [x["name"] for x in config["proxy-groups"]]
        self.assertIn("日本最快", group_names)
        self.assertIn("韩国最快", group_names)
        self.assertNotIn("越南最快", group_names)
        jp_group = next(x for x in config["proxy-groups"] if x["name"] == "日本最快")
        self.assertEqual(jp_group["type"], "select")
        self.assertEqual(jp_group["proxies"][0], "日本最快-自动")
        home = [p for p in config["proxies"] if p.get("dialer-proxy")]
        self.assertEqual(len(home), 4)
        for p in home:
            self.assertNotIn("cert", p)
            self.assertNotIn("key", p)
            self.assertEqual(p["proto"], "tcp")


if __name__ == "__main__":
    unittest.main()
