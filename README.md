# 家宽出口生成器（vpngate-home-exit）

把你自己的前置代理（机场节点）和 VPN Gate 公益家宽串起来，生成一份 FlClash / Mihomo 能直接导入的配置：

```
你的设备 → 前置节点（你自己的机场）→ VPN Gate 家宽出口（日本 / 韩国）→ 目标网站
```

出口 IP 是志愿者家里的宽带 IP，不是机房 IP。日常浏览走「日本最快 / 韩国最快」自动选最快，也可以点开栏目手动固定某一个节点。

> 状态：v0.1。作者自己每天在用同类配置（日本最快实测 88ms），这个仓库是脱敏后的通用版。

## 它解决了什么

直接把 VPN Gate 节点塞进 Clash 经常全红，实测踩过的坑，这个生成器都处理了：

- **只用 TCP 节点**：多数前置不转发 UDP，混进 UDP 节点会整组超时。
- **去掉共享假证书**：VPN Gate 配置里的 dummy `<cert>/<key>` 会让部分 Mihomo/FlClash 内核拒绝建节点，整组只剩占位符。生成器只保留 CA + 账号密码。
- **前置自动组排除 anytls**：实测 anytls 前置带不动 OpenVPN 链式代理（前置全绿、家宽全红），自动组只放能用的前置，优先日本 vless 节点，避免绕远路。
- **IP 干净度筛选**：可按 ip.net.coffee 的 `trust_score ≥ 90` 过滤出口 IP。
- **栏目能点选**：「日本最快」是手动选择组，第一项是隐藏的自动测速组，后面是每个节点——既能自动，也能固定一个 IP（注册/登录类场景建议固定）。
- **测速别太勤**：几十个节点每分钟透过同一个前置测速，会把前置测到限流、全部变红。默认测速间隔 600–900 秒。
- **单节点国家不进配置**：只有一个节点的国家没有自动切换的意义，直接省略。
- **分流**：局域网和国内流量直连，其余走节点选择（FlClash 里用规则模式）。

## 用法

需要 Python 3 和 PyYAML：

```bash
pip install pyyaml
```

1. 把你的前置订阅导出成一个本地 Clash YAML 文件（里面有 `proxies:` 列表即可），命名 `front.yaml`。格式参考 `examples/front.example.yaml`。
2. （可选）准备 IP 评分文件 `scores.json`，格式是 `{ "1.2.3.4": {"trust_score": 95}, ... }`。
3. 生成：

```bash
python3 generate.py --front front.yaml --scores scores.json \
    --countries JP,KR --min-trust 90 --out home-exit.yaml
```

不给 `--csv` 时会从 VPN Gate 官方接口拉最新服务器列表；也可以用 `--csv` 指定本地列表文件。节点列表衰减很快（约两天），超时变多就重新生成一份。

4. 把 `home-exit.yaml` 导入 FlClash，模式选**规则**，在「节点选择」里选「日本最快」或「韩国最快」。

## ⚠️ 安全须知（必读）

- **生成的配置里嵌着你的前置凭据**，等于你的订阅本身。不要发给任何人，不要提交到公开仓库。`front.yaml` 同理。
- 出口是陌生志愿者的家宽：对方能看到你访问的目标 IP。**不要在这条线上登重要账号、不要付款、不要输密码。**
- 公益 IP 被很多人共用，可能被某些网站标记；IP 会漂移，固定节点也可能下线。注册/登录类用途请固定同一个节点，并做好 IP 变化的心理准备。
- 本项目只生成配置，不提供任何节点、订阅或服务器。

## 自动更新订阅（只导入一次）

VPN Gate 节点约两天衰减一批，天天重新导入很麻烦。把生成好的配置放到一个固定网址上，就能变成自动更新订阅：

1. 把 `home-exit.yaml` 上传到你自己的静态托管（如 Netlify / Cloudflare Pages / 自己的服务器），路径用一段猜不到的长随机串，例如 `https://你的域名/s/<随机串>.yaml`。
2. 在 FlClash 里用这个网址添加订阅，打开自动更新（建议 12 小时一轮）。
3. 之后每次重新生成配置，覆盖上传到同一个网址即可，客户端会自动拉新名单，不用再手动导入。

⚠️ 配置里嵌着你的前置节点凭据，这个网址等于你的订阅链接：不要公开、不要发到群里，路径随机串不要用生日、名字这类好猜的。泄露了就换一个随机串重新上传，旧网址作废。

## 参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--front` | 必填 | 本地前置 YAML 文件 |
| `--csv` | 无 | 本地 VPN Gate CSV；不给则在线拉取 |
| `--vpngate-url` | 官方接口 | VPN Gate 服务器列表地址 |
| `--scores` | 无 | IP 评分 JSON |
| `--min-trust` | 90 | 最低 trust_score，0 表示不过滤 |
| `--countries` | JP,KR | 要哪些国家的出口 |
| `--front-exclude-type` | anytls | 不进前置自动组的类型 |
| `--out` | home-exit.yaml | 输出文件 |

## 测试

```bash
python3 -m unittest discover -s tests
```

## 致谢与来源

- 链式代理的整体思路受 [erick-hj010/vpngate-auto-sub](https://github.com/erick-hj010/vpngate-auto-sub)（MIT）启发，本仓库为独立实现并增加了上述实测修正。
- 出口节点来自 [VPN Gate](https://www.vpngate.net/) 学术项目，感谢志愿者。
- IP 评分口径参考 ip.net.coffee 的 trust_score。

## License

MIT，见 [LICENSE](LICENSE)。
