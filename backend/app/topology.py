import re

IFACE_RE = re.compile(r"^interface\s+(\S+)$", re.I)
DESC_RE = re.compile(r"^\s*description\s+(.+)$", re.I)
SYSNAME_RE = re.compile(r"^\s*sysname\s+(\S+)", re.I | re.M)

LLDP_ROW = re.compile(r"^(\S+)\s+(\S+)\s+(\S+)\s+(\d+)", re.M)
LLDP_SKIP = ("local intf", "neighbor dev", "-----", "interface", "neighbor")


PORT_ALIAS = (
    ("gigabitethernet", "ge"),
    ("ethernet", "eth"),
    ("xge", "xge"),
)


def _norm_port(port: str) -> str:
    p = str(port or "").strip().lower()
    for full, short in PORT_ALIAS:
        if p.startswith(full):
            p = short + p[len(full):]
            break
    return p


def _hostname(cfg: str, fallback: str) -> str:
    m = SYSNAME_RE.search(cfg or "")
    return (m.group(1) if m else fallback).upper()


def parse_lldp(text: str) -> list[dict]:
    out = []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or any(s.lower().startswith(k) for k in LLDP_SKIP):
            continue
        m = LLDP_ROW.match(s)
        if not m:
            continue
        out.append({"local_port": m.group(1), "peer": m.group(2), "peer_port": m.group(3)})
    return out


OSPF_RID_RE = re.compile(r"with Router ID\s+(\d+\.\d+\.\d+\.\d+)", re.I)
OSPF_PEER_RE = re.compile(r"^\s*(\d+\.\d+\.\d+\.\d+)\s+(\S+)\s+(\d+\.\d+\.\d+\.\d+)\s+(\S+)", re.M)
STP_ROW_RE = re.compile(r"^\s*(\d+)\s+(\S+)\s+(ROOT|DESI|ALTE|BACK|MSTR|DISA)\s+(\S+)", re.M)


def parse_ospf(text: str) -> dict:
    """解析 display ospf peer brief。"""
    rid = ""
    m = OSPF_RID_RE.search(text or "")
    if m:
        rid = m.group(1)
    peers = []
    for m in OSPF_PEER_RE.finditer(text or ""):
        peers.append(
            {"area": m.group(1), "interface": m.group(2), "rid": m.group(3), "state": m.group(4)}
        )
    return {"rid": rid, "peers": peers}


def parse_stp(text: str) -> list[dict]:
    """解析 display stp brief。"""
    out = []
    for m in STP_ROW_RE.finditer(text or ""):
        out.append({"mstid": m.group(1), "port": m.group(2), "role": m.group(3), "state": m.group(4)})
    return out


def _proto_summary(protocols: dict) -> tuple[dict, dict]:
    """整理每台设备的 OSPF / STP 摘要。"""
    ospf, stp = {}, {}
    for dev_id, blob in (protocols or {}).items():
        ospf[dev_id] = parse_ospf((blob or {}).get("ospf", ""))
        stp[dev_id] = parse_stp((blob or {}).get("stp", ""))
    return ospf, stp


def build_topology(
    devices: list[dict],
    configs: dict,
    lldp_map: dict | None = None,
    protocols: dict | None = None,
) -> dict:
    """链路来源优先级：LLDP > OSPF 邻居 > 接口描述。"""
    lldp_map = lldp_map or {}
    protocols = protocols or {}
    ospf_map, stp_map = _proto_summary(protocols)

    host = {}
    nodes: dict[str, dict] = {}
    for d in devices:
        h = _hostname(configs.get(d["id"], ""), d["id"])
        host[d["id"]] = h
        if h not in nodes:
            nodes[h] = {"key": h, "id": d["id"], "name": d.get("name", d["id"]), "aliases": []}
        else:
            nodes[h]["aliases"].append(d["id"])

    tokens = []
    for d in devices:
        for raw in (d.get("id"), d.get("name"), host.get(d["id"])):
            n = str(raw or "").strip().lower()
            if n:
                tokens.append((n, d["id"]))

    # OSPF Router ID -> 设备
    rid_to_dev = {}
    for dev_id, o in ospf_map.items():
        if o.get("rid"):
            rid_to_dev[o["rid"]] = dev_id

    for d in devices:
        node = nodes.get(host.get(d["id"]))
        if not node:
            continue
        o = ospf_map.get(d["id"]) or {}
        if o.get("rid"):
            node["ospf_rid"] = o["rid"]
        ports = stp_map.get(d["id"]) or []
        if ports:
            # MSTP 按实例分根：某实例下没有任何 ROOT 口，即该实例的根桥
            by_mst = {}
            for p in ports:
                by_mst.setdefault(p["mstid"], set()).add(p["role"])
            roots = sorted(m for m, roles in by_mst.items() if "ROOT" not in roles)
            node["stp_roots"] = roots
            node["stp_root"] = bool(roots)
            node["stp_ports"] = len(ports)

    def resolve(peer: str):
        text = str(peer or "").strip().lower()
        if not text:
            return None
        for token, dev_id in tokens:
            if text == token:
                return dev_id
        for token, dev_id in tokens:
            if re.fullmatch(re.escape(token) + r"(?!\d).*", text):
                return dev_id
        return None

    # 原始记录：(本端设备, 对端设备, 本端端口, 描述, 来源)
    raw: list[tuple] = []

    for d in devices:
        for nb in parse_lldp(lldp_map.get(d["id"], "")):
            target = resolve(nb["peer"])
            if target:
                raw.append((d["id"], target, nb["local_port"], "LLDP: " + str(nb["peer"]), "lldp"))

    # OSPF 邻居（Router ID 匹配）
    for d in devices:
        o = ospf_map.get(d["id"]) or {}
        for peer in o.get("peers") or []:
            target = rid_to_dev.get(peer.get("rid"))
            if target and target != d["id"]:
                raw.append(
                    (
                        d["id"],
                        target,
                        peer.get("interface", ""),
                        "OSPF " + str(peer.get("state", "")) + " " + str(peer.get("rid", "")),
                        "ospf",
                    )
                )

    for d in devices:
        cfg = configs.get(d["id"]) or ""
        if not cfg:
            continue
        cur = None
        for line in cfg.splitlines():
            m = IFACE_RE.match(line.strip())
            if m:
                cur = m.group(1)
                continue
            m = DESC_RE.match(line)
            if not m or not cur:
                continue
            text = m.group(1).strip().lower()
            for token, target in tokens:
                if target == d["id"]:
                    continue
                if not re.search(re.escape(token) + r"(?!\d)", text):
                    continue
                raw.append((d["id"], target, cur, m.group(1).strip(), "config"))
                break

    # 聚合：同一对设备只画一条线，并行链路数按单方向端口数取最大值
    agg: dict[tuple, dict] = {}
    for a_dev, b_dev, port, desc, source in raw:
        a, b = host.get(a_dev), host.get(b_dev)
        if not a or not b or a == b:
            continue
        pair = tuple(sorted([a, b]))
        entry = agg.get(pair)
        if not entry:
            entry = {
                "from_key": a,
                "to_key": b,
                "from": a_dev,
                "to": b_dev,
                "source": source,
                "desc": desc,
                "by": {},
            }
            agg[pair] = entry
        # 只统计「本端设备 -> 该对端」的方向端口，避免把对端的反向上报算进来
        entry["by"].setdefault(a_dev, {}).setdefault(_norm_port(port), source)
        for st in stp_map.get(a_dev) or []:
            if _norm_port(st["port"]) == _norm_port(port):
                entry["stp"] = st["role"] + " " + st["state"]
                break
        if source == "lldp" and entry["source"] != "lldp":
            entry["source"] = "lldp"

    links = []
    for entry in agg.values():
        # 只统计来自最终胜出来源的端口，避免把 OSPF 的逻辑口和 LLDP 的物理口混算
        counts = {
            k: len([p for p, s in v.items() if s == entry["source"]]) for k, v in entry["by"].items()
        }
        count = max(counts.values()) if counts else 1
        side = entry["from"] if entry["from"] in entry["by"] else list(entry["by"])[0]
        ports = sorted(
            p for p, s in entry["by"][side].items() if s == entry["source"]
        ) or sorted(entry["by"][side])
        links.append(
            {
                "from_key": entry["from_key"],
                "to_key": entry["to_key"],
                "from": entry["from"],
                "to": entry["to"],
                "local_port": ports[0].upper(),
                "ports": ports,
                "count": count,
                "desc": entry["desc"],
                "source": entry["source"],
                "stp": entry.get("stp", ""),
            }
        )

    return {"nodes": list(nodes.values()), "links": links}