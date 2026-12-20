#!/usr/bin/env python3
"""Generate a FlClash / Mihomo config: your front proxy -> VPN Gate home exit.

The front proxies come from a local Clash YAML file that YOU provide
(your own subscription exported to a file). This script never uploads
anything; the generated config contains your front credentials, so keep
it private and never commit it to a public repository.

Example:
    python3 generate.py --front front.yaml --scores scores.json \
        --countries JP,KR --min-trust 90 --out home-exit.yaml
"""
import argparse
import base64
import csv
import io
import json
import re
import sys
import urllib.request

try:
    import yaml
except ImportError:
    sys.exit("PyYAML is required:  pip install pyyaml")

TEST_URL = "https://www.gstatic.com/generate_204"
COUNTRY_NAMES = {"JP": "日本", "KR": "韩国", "VN": "越南", "TH": "泰国", "RU": "俄罗斯", "TW": "台湾", "HK": "香港", "SG": "新加坡", "US": "美国"}
# Front nodes whose name looks like a nearby (JP) node are preferred for the
# automatic front group, so home-exit traffic does not detour via far regions.
NEAR_FRONT_HINT = re.compile(r"日本|东京|大阪|JP|Japan|Tokyo|Osaka", re.I)


def load_front_proxies(path):
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    proxies = data.get("proxies") or []
    # Drop anything that is already a chained node or a placeholder.
    return [p for p in proxies if isinstance(p, dict) and p.get("name") and not p.get("dialer-proxy")]


def pick_front_auto(fronts, exclude_types):
    """Nodes allowed in the automatic front group.

    anytls fronts cannot carry the OpenVPN dialer chain (verified in real
    use: every home node timed out while the front itself was green), so
    they are excluded by default. Among the rest, nearby JP vless nodes
    are preferred; if none match, all remaining fronts are used.
    """
    usable = [p for p in fronts if str(p.get("type", "")).lower() not in exclude_types]
    near_vless = [p for p in usable if str(p.get("type", "")).lower() == "vless" and NEAR_FRONT_HINT.search(str(p["name"]))]
    chosen = near_vless or usable
    return [p["name"] for p in chosen]


def read_vpngate_rows(csv_path, url):
    if csv_path:
        text = open(csv_path, encoding="utf-8", errors="replace").read()
    else:
        req = urllib.request.Request(url, headers={"User-Agent": "vpngate-home-exit"})
        text = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    lines = [l for l in text.splitlines() if not l.startswith("*")]
    return list(csv.DictReader(io.StringIO("\n".join(lines))))


def parse_openvpn(row):
    """Return a Mihomo openvpn proxy dict, or None if not usable over TCP."""
    try:
        cfg = base64.b64decode(row["OpenVPN_ConfigData_Base64"]).decode(errors="replace")
    except Exception:
        return None
    if not re.search(r"^proto\s+tcp\b", cfg, re.M):
        return None  # most front proxies do not forward UDP; TCP only
    remote = re.search(r"^remote\s+(\S+)\s+(\d+)", cfg, re.M)
    ca = re.search(r"<ca>\s*(.*?)\s*</ca>", cfg, re.S)
    if not remote or not ca:
        return None
    cipher = re.search(r"^cipher\s+(\S+)", cfg, re.M)
    auth = re.search(r"^auth\s+(\S+)", cfg, re.M)
    cipher = cipher.group(1) if cipher else "AES-128-CBC"
    # Note: the shared dummy client <cert>/<key> from VPN Gate configs is
    # intentionally NOT copied. Some Mihomo/FlClash cores refuse to build
    # nodes that carry it, which leaves the whole group empty.
    return {
        "type": "openvpn",
        "server": row["IP"],
        "port": int(remote.group(2)),
        "proto": "tcp",
        "udp": False,
        "username": "vpn",
        "password": "vpn",
        "cipher": cipher,
        "data-ciphers": [cipher],
        "data-ciphers-fallback": cipher,
        "auth": auth.group(1) if auth else "SHA1",
        "comp-lzo": "no",
        "ca": ca.group(1).strip() + "\n",
        "dialer-proxy": "前置",
    }


def select_home_nodes(rows, countries, scores, min_trust):
    selected = []
    for row in rows:
        cc = (row.get("CountryShort") or "").upper()
        if cc not in countries:
            continue
        trust = None
        if scores is not None:
            entry = scores.get(row.get("IP")) or {}
            trust = entry.get("trust_score")
            if min_trust > 0 and (not isinstance(trust, (int, float)) or trust < min_trust):
                continue
        proxy = parse_openvpn(row)
        if proxy is None:
            continue
        selected.append({
            "cc": cc,
            "host": row.get("#HostName", "node"),
            "trust": trust if isinstance(trust, (int, float)) else 0,
            "speed": int(row.get("Speed") or 0),
            "score": int(row.get("Score") or 0),
            "proxy": proxy,
        })
    # Cleaner IP first, then reported bandwidth. This also decides each
    # country's numbering and default member.
    selected.sort(key=lambda x: (-x["trust"], -x["speed"], -x["score"]))
    return selected


def build_config(fronts, front_auto_names, selected, countries):
    by_cc = {cc: [x for x in selected if x["cc"] == cc] for cc in countries}
    # A country with a single node is useless as an auto group; drop it.
    by_cc = {cc: v for cc, v in by_cc.items() if len(v) >= 2}

    home_proxies, names_by_cc = [], {}
    for cc, items in by_cc.items():
        names = []
        for i, item in enumerate(items, 1):
            name = f"{cc}-{i:02d}-{item['host']}-{item['proxy']['port']}"
            names.append(name)
            home_proxies.append({"name": name, **item["proxy"]})
        names_by_cc[cc] = names

    all_names = [p["name"] for p in home_proxies]
    front_names = [p["name"] for p in fronts]

    # Gentle delay testing: hammering dozens of nodes through one front
    # every minute gets the front rate-limited and everything goes red.
    groups = [
        {"name": "前置-自动", "type": "url-test", "proxies": front_auto_names,
         "url": TEST_URL, "interval": 600, "tolerance": 50, "hidden": True},
        {"name": "前置", "type": "select", "proxies": ["前置-自动"] + front_names},
        {"name": "安全最快-自动", "type": "url-test", "proxies": all_names,
         "url": TEST_URL, "interval": 900, "tolerance": 50, "lazy": True, "hidden": True},
        {"name": "安全最快", "type": "select", "proxies": ["安全最快-自动"] + all_names},
    ]
    country_group_names = []
    for cc, names in names_by_cc.items():
        label = COUNTRY_NAMES.get(cc, cc)
        groups.append({"name": f"{label}最快-自动", "type": "url-test", "proxies": names,
                       "url": TEST_URL, "interval": 600, "tolerance": 50, "hidden": True})
        # Select group wrapping the hidden auto group: first entry = auto
        # fastest, but you can also click any single node to pin it.
        groups.append({"name": f"{label}最快", "type": "select",
                       "proxies": [f"{label}最快-自动"] + names})
        country_group_names.append(f"{label}最快")
    groups.append({"name": "节点选择", "type": "select",
                   "proxies": ["安全最快"] + country_group_names + ["前置"] + all_names})

    return {
        "mixed-port": 7890,
        "allow-lan": False,
        "mode": "rule",
        "log-level": "info",
        "ipv6": False,
        "proxies": fronts + home_proxies,
        "proxy-groups": groups,
        "rules": [
            "GEOIP,LAN,DIRECT,no-resolve",
            "GEOSITE,cn,DIRECT",
            "GEOIP,CN,DIRECT",
            "MATCH,节点选择",
        ],
    }, {cc: len(v) for cc, v in names_by_cc.items()}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Front proxy -> VPN Gate home-exit config generator for FlClash/Mihomo")
    ap.add_argument("--front", required=True, help="local Clash YAML file containing your front proxies (private, never commit)")
    ap.add_argument("--csv", help="local VPN Gate CSV file (otherwise fetched from --vpngate-url)")
    ap.add_argument("--vpngate-url", default="https://www.vpngate.net/api/iphone/", help="VPN Gate server list URL")
    ap.add_argument("--scores", help="JSON file mapping IP -> {trust_score: n} (e.g. from ip.net.coffee)")
    ap.add_argument("--min-trust", type=float, default=90, help="minimum trust_score when --scores is given (default 90; 0 disables)")
    ap.add_argument("--countries", default="JP,KR", help="comma-separated country codes (default JP,KR)")
    ap.add_argument("--front-exclude-type", default="anytls", help="comma-separated front types kept out of the auto front group")
    ap.add_argument("--out", default="home-exit.yaml", help="output config path (contains your front credentials: keep private)")
    args = ap.parse_args(argv)

    fronts = load_front_proxies(args.front)
    if not fronts:
        sys.exit(f"no front proxies found in {args.front}")
    exclude = {t.strip().lower() for t in args.front_exclude_type.split(",") if t.strip()}
    front_auto = pick_front_auto(fronts, exclude)
    if not front_auto:
        sys.exit("no usable front nodes left after exclusions")

    scores = json.load(open(args.scores, encoding="utf-8")) if args.scores else None
    if scores is None and args.min_trust > 0:
        print("warning: no --scores file, trust filtering skipped", file=sys.stderr)

    countries = [c.strip().upper() for c in args.countries.split(",") if c.strip()]
    rows = read_vpngate_rows(args.csv, args.vpngate_url)
    selected = select_home_nodes(rows, countries, scores, args.min_trust)
    config, counts = build_config(fronts, front_auto, selected, countries)
    if not counts:
        sys.exit("no country ended up with >=2 usable home nodes; try a fresher list or lower --min-trust")

    with open(args.out, "w", encoding="utf-8") as f:
        yaml.safe_dump(config, f, allow_unicode=True, sort_keys=False, width=1000000)
    print(f"fronts: {len(fronts)} (auto group: {len(front_auto)})  home nodes: {counts}")
    print(f"wrote {args.out}  -- it embeds your front credentials, do not share it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
