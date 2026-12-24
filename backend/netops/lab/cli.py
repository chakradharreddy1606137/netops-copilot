"""Renders IOS-style `show` output from the lab model.

Only read-only `show` commands exist here. Output follows the shape of Cisco
IOS so the same agent prompts work against real devices through Netmiko.
"""

from __future__ import annotations

import re

from .model import CRC_FLAP_THRESHOLD, Lab

SUPPORTED_COMMANDS = [
    "show ip interface brief",
    "show ip ospf neighbor",
    "show ip ospf interface [<interface>]",
    "show ip route",
    "show running-config",
    "show running-config interface <interface>",
    "show interfaces <interface>",
    "show access-lists",
    "show logging",
]

_ABBREV = {"gi": "GigabitEthernet", "gigabitethernet": "GigabitEthernet"}


def short(ifname: str) -> str:
    return ifname.replace("GigabitEthernet", "Gi")


def normalize_ifname(raw: str) -> str:
    m = re.fullmatch(r"([a-zA-Z]+)\s*(\d+)", raw.strip())
    if not m:
        return raw.strip()
    prefix = _ABBREV.get(m.group(1).lower(), m.group(1))
    return f"{prefix}{m.group(2)}"


class CommandError(ValueError):
    pass


def run_show(lab: Lab, device: str, command: str) -> str:
    if device not in lab.devices:
        raise CommandError(f"Unknown device '{device}'. Known: {', '.join(lab.devices)}")
    cmd = " ".join(command.strip().split())
    low = cmd.lower()
    if not low.startswith("show "):
        raise CommandError("Only 'show' commands are allowed through this tool.")

    if low in ("show ip interface brief", "show ip int brief", "show ip int br"):
        return _ip_int_brief(lab, device)
    if low in ("show ip ospf neighbor", "show ip ospf nei"):
        return _ospf_neighbor(lab, device)
    if low.startswith("show ip ospf interface"):
        rest = cmd[len("show ip ospf interface"):].strip()
        return _ospf_interface(lab, device, normalize_ifname(rest) if rest else None)
    if low in ("show ip route", "show ip route ospf"):
        return _ip_route(lab, device)
    m = re.fullmatch(r"show (?:running-config|run) (?:interface|int) (.+)", cmd, re.IGNORECASE)
    if m:
        return _running_interface(lab, device, normalize_ifname(m.group(1)))
    if low in ("show running-config", "show run"):
        return running_config(lab, device)
    if low.startswith("show interfaces "):
        return _show_interface(lab, device, normalize_ifname(cmd[len("show interfaces "):]))
    if low in ("show access-lists", "show ip access-lists"):
        return _access_lists(lab, device)
    if low in ("show logging", "show log"):
        return _logging(lab, device)
    raise CommandError(
        f"Unsupported command '{cmd}'. Supported: " + "; ".join(SUPPORTED_COMMANDS)
    )


# ---------------------------------------------------------------------------
def _ip_int_brief(lab: Lab, device: str) -> str:
    dev = lab.devices[device]
    rows = ["Interface              IP-Address      OK? Method Status                Protocol"]
    for iface in dev.interfaces.values():
        if iface.shutdown:
            status, proto = "administratively down", "down"
        else:
            peer = lab.peer_of(device, iface.name)
            peer_down = peer and lab.iface(*peer).shutdown
            status, proto = ("up", "down") if peer_down else ("up", "up")
        rows.append(f"{iface.name:<22} {iface.ip:<15} YES manual {status:<21} {proto}")
    rows.append(f"{'Loopback0':<22} {dev.loopback:<15} YES manual {'up':<21} up")
    return "\n".join(rows)


def _ospf_neighbor(lab: Lab, device: str) -> str:
    rows = ["Neighbor ID     Pri   State           Dead Time   Address         Interface"]
    for adj in lab.adjacencies():
        if adj.state == "DOWN":
            continue
        for (d, i), (pd, pi) in [adj.link.endpoints(), adj.link.endpoints()[::-1]]:
            if d != device:
                continue
            peer = lab.devices[pd]
            state = "FULL/  -" if adj.state == "FULL" else "EXSTART/  -"
            dead = lab.iface(d, i).dead - 7
            rows.append(
                f"{peer.router_id:<15} {0:>3}   {state:<15} 00:00:{dead:02d}    "
                f"{lab.iface(pd, pi).ip:<15} {i}"
            )
    if len(rows) == 1:
        return rows[0] + "\n(no neighbors)"
    return "\n".join(rows)


def _ospf_interface(lab: Lab, device: str, ifname: str | None) -> str:
    dev = lab.devices[device]
    names = [ifname] if ifname else list(dev.interfaces)
    out = []
    for name in names:
        if name not in dev.interfaces:
            raise CommandError(f"Interface '{name}' does not exist on {device}.")
        iface = dev.interfaces[name]
        state = "administratively down" if iface.shutdown else "up"
        nbrs = 0
        link = lab.link_for(device, name)
        if link and lab.adjacency(link).state == "FULL":
            nbrs = 1
        lines = [
            f"{name} is {state}, line protocol is {'down' if iface.shutdown else 'up'}",
            f"  Internet Address {iface.ip}/{iface.prefix}, Area {iface.area}, Attached via Interface Enable",
            f"  Process ID 1, Router ID {dev.router_id}, Network Type POINT_TO_POINT, Cost: 1",
            f"  Timer intervals configured, Hello {iface.hello}, Dead {iface.dead}, Wait {iface.dead}, Retransmit 5",
        ]
        if name in dev.passive:
            lines.append("    No Hellos (Passive interface)")
        else:
            lines.append(f"    Hello due in 00:00:0{min(iface.hello, 9)}")
        if iface.auth_key:
            lines.append("  Simple password authentication enabled")
        lines.append(f"  Neighbor Count is {nbrs}, Adjacent neighbor count is {nbrs}")
        out.append("\n".join(lines))
    return "\n\n".join(out)


def _ip_route(lab: Lab, device: str) -> str:
    dev = lab.devices[device]
    rows = [
        "Codes: C - connected, L - local, O - OSPF",
        "",
        "Gateway of last resort is not set",
        "",
        f"C        {dev.loopback}/32 is directly connected, Loopback0",
    ]
    for iface in dev.interfaces.values():
        if not iface.shutdown:
            rows.append(f"C        {iface.network} is directly connected, {iface.name}")
    reachable = lab.reachable_from(device) - {device}
    for other in sorted(reachable):
        rows.append(f"O        {lab.devices[other].loopback}/32 [110/2] via OSPF")
    return "\n".join(rows)


def running_config(lab: Lab, device: str) -> str:
    dev = lab.devices[device]
    lines = [
        "Building configuration...",
        "!",
        f"hostname {dev.name}",
        "!",
        "interface Loopback0",
        f" ip address {dev.loopback} 255.255.255.255",
        " ip ospf 1 area 0",
        "!",
    ]
    for name in dev.interfaces:
        lines.extend(_interface_block(lab, device, name))
        lines.append("!")
    lines.append("router ospf 1")
    lines.append(f" router-id {dev.router_id}")
    for p in sorted(dev.passive):
        lines.append(f" passive-interface {p}")
    lines.append("!")
    for acl, entries in dev.acls.items():
        lines.append(f"ip access-list extended {acl}")
        lines.extend(f" {e}" for e in entries)
        lines.append("!")
    lines.append("end")
    return "\n".join(lines)


def _interface_block(lab: Lab, device: str, name: str) -> list[str]:
    iface = lab.iface(device, name)
    lines = [f"interface {name}"]
    if iface.description:
        lines.append(f" description {iface.description}")
    lines.append(f" ip address {iface.ip} {iface.mask}")
    if iface.acl_in:
        lines.append(f" ip access-group {iface.acl_in} in")
    if iface.mtu != 1500:
        lines.append(f" ip mtu {iface.mtu}")
    if iface.auth_key:
        lines.append(" ip ospf authentication")
        lines.append(" ip ospf authentication-key 7 0822455D0A16")
    lines.append(" ip ospf network point-to-point")
    if iface.hello != 10:
        lines.append(f" ip ospf hello-interval {iface.hello}")
    if iface.dead != 40:
        lines.append(f" ip ospf dead-interval {iface.dead}")
    lines.append(f" ip ospf 1 area {iface.area}")
    if iface.shutdown:
        lines.append(" shutdown")
    return lines


def _running_interface(lab: Lab, device: str, ifname: str) -> str:
    if ifname not in lab.devices[device].interfaces:
        raise CommandError(f"Interface '{ifname}' does not exist on {device}.")
    return "\n".join(["Building configuration...", "!", *_interface_block(lab, device, ifname), "end"])


def _show_interface(lab: Lab, device: str, ifname: str) -> str:
    if ifname not in lab.devices[device].interfaces:
        raise CommandError(f"Interface '{ifname}' does not exist on {device}.")
    iface = lab.iface(device, ifname)
    state = "administratively down" if iface.shutdown else "up"
    return "\n".join([
        f"{ifname} is {state}, line protocol is {'down' if iface.shutdown else 'up'}",
        "  Hardware is CSR vNIC, address is 0050.56aa.0001",
        f"  Description: {iface.description}",
        f"  Internet address is {iface.ip}/{iface.prefix}",
        f"  MTU {iface.mtu} bytes, BW 1000000 Kbit/sec, DLY 10 usec,",
        "  Full Duplex, 1000Mbps, link type is auto, media type is Virtual",
        "  5 minute input rate 2000 bits/sec, 3 packets/sec",
        f"     {120034 + iface.crc_errors} packets input, 9812331 bytes, 0 no buffer",
        f"     {iface.crc_errors} input errors, {iface.crc_errors} CRC, 0 frame, 0 overrun, 0 ignored",
        "     98112 packets output, 8723412 bytes, 0 underruns",
        "     0 output errors, 0 collisions, 0 interface resets",
    ])


def _access_lists(lab: Lab, device: str) -> str:
    out = []
    for acl, entries in lab.devices[device].acls.items():
        out.append(f"Extended IP access list {acl}")
        out.extend(f"    {(n + 1) * 10} {e}" for n, e in enumerate(entries))
    return "\n".join(out)


def _logging(lab: Lab, device: str) -> str:
    """Syslog lines a real router would print for each broken adjacency."""
    lines = ["Syslog logging: enabled", "", "Log Buffer (8192 bytes):"]
    t = 0
    for adj in lab.adjacencies():
        if adj.state == "FULL":
            continue
        for (d, i), (pd, pi) in [adj.link.endpoints(), adj.link.endpoints()[::-1]]:
            if d != device:
                continue
            t += 1
            ts = f"*Dec 21 09:{10 + t:02d}:{(t * 7) % 60:02d}.{t * 113 % 1000:03d}:"
            peer_ip = lab.iface(pd, pi).ip
            peer_id = lab.devices[pd].router_id
            me = lab.iface(d, i)
            r = adj.reason
            if r == "interface_shutdown" and me.shutdown:
                lines.append(f"{ts} %LINK-5-CHANGED: Interface {i}, changed state to administratively down")
            elif r == "interface_shutdown":
                lines.append(f"{ts} %LINEPROTO-5-UPDOWN: Line protocol on Interface {i}, changed state to down")
            if r in ("interface_shutdown", "physical_errors", "mtu_mismatch", "auth_mismatch",
                     "timer_mismatch", "area_mismatch", "acl_blocks_ospf", "passive_interface"):
                detail = {
                    "interface_shutdown": "Interface down or detached",
                    "physical_errors": "Dead timer expired",
                    "mtu_mismatch": "Too many retransmissions",
                    "auth_mismatch": "Dead timer expired",
                    "timer_mismatch": "Dead timer expired",
                    "area_mismatch": "Dead timer expired",
                    "acl_blocks_ospf": "Dead timer expired",
                    "passive_interface": "Interface down or detached",
                }[r]
                frm = "EXCHANGE" if r == "mtu_mismatch" else "FULL"
                lines.append(
                    f"{ts} %OSPF-5-ADJCHG: Process 1, Nbr {peer_id} on {short(i)} from {frm} to DOWN, "
                    f"Neighbor Down: {detail}"
                )
            if r == "duplicate_ip":
                lines.append(f"{ts} %IP-4-DUPADDR: Duplicate address {peer_ip} on {i}, sourced by 0050.56aa.0001")
            elif r == "timer_mismatch":
                lines.append(f"{ts} %OSPF-4-ERRRCV: Received invalid packet: mismatched hello parameters from {peer_ip}, ID {peer_id}, {short(i)}")
            elif r == "area_mismatch":
                lines.append(f"{ts} %OSPF-4-ERRRCV: Received invalid packet: mismatched area ID from {peer_ip}, {short(i)}")
            elif r == "auth_mismatch":
                lines.append(f"{ts} %OSPF-4-ERRRCV: Received invalid packet: Mismatched Authentication type. Input packet specified type 0, we use type 1 from {peer_ip}, {short(i)}"
                             if me.auth_key else
                             f"{ts} %OSPF-4-ERRRCV: Received invalid packet: Mismatched Authentication type. Input packet specified type 1, we use type 0 from {peer_ip}, {short(i)}")
            elif r == "physical_errors" and me.crc_errors >= CRC_FLAP_THRESHOLD:
                lines.append(f"{ts} %OSPF-5-ADJCHG: Process 1, Nbr {peer_id} on {short(i)} from LOADING to FULL, Loading Done")
                lines.append(f"{ts} %OSPF-5-ADJCHG: Process 1, Nbr {peer_id} on {short(i)} from FULL to DOWN, Neighbor Down: Dead timer expired")
    if len(lines) == 3:
        lines.append("(no recent events)")
    return "\n".join(lines)
