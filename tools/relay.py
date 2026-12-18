#!/usr/bin/env python3
"""Logging relay between a Kemper Profiler Remote and a real Profiler.

Topology: the Remote is on the LAN (reached over Wi-Fi), the rack is cabled
directly to this Mac's Ethernet port, so the Remote can only see this relay.

Answers the Remote's discovery announcements with the rack's own discovery
reply, then pipes the Remote's TCP session through to the rack and logs every
chunk in both directions.

usage: relay.py REMOTE_IP RACK_IFACE LOGFILE [SECONDS]
"""
import json
import select
import socket
import sys
import time

PORT = 5727
IP_BOUND_IF = 25  # macOS: pin a socket to one interface
POLL = b"DSCV" + bytes([22]) + b"MAC#00:00:00:00:00:00" + bytes([7]) + b"POLL:)" + b"\0"


def bound(sock, iface):
    sock.setsockopt(socket.IPPROTO_IP, IP_BOUND_IF, socket.if_nametoindex(iface))
    return sock


def main():
    remote_ip, iface, logpath = sys.argv[1:4]
    lifetime = float(sys.argv[4]) if len(sys.argv) > 4 else 900
    log = open(logpath, "a", buffering=1)
    t0 = time.time()

    def emit(kind, **kw):
        kw.update(t=round(time.time() - t0, 3), kind=kind)
        log.write(json.dumps(kw) + "\n")

    # Receives everything sent to :5727 on any interface; sends toward the Remote.
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    udp.bind(("", PORT))
    # Sends broadcasts out the rack-side interface only.
    rack_tx = bound(socket.socket(socket.AF_INET, socket.SOCK_DGRAM), iface)
    rack_tx.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    lsn = socket.socket()
    lsn.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    lsn.bind(("", PORT))
    lsn.listen(4)
    emit("start", remote=remote_ip, iface=iface)

    rack_ip = None
    identity = None  # the rack's discovery reply, replayed verbatim
    pairs = {}  # socket -> (peer socket, direction label)
    last_poll = 0.0

    def to_rack(payload):
        try:
            rack_tx.sendto(payload, ("255.255.255.255", PORT))
        except OSError as e:
            emit("rack_tx_fail", err=str(e))

    while time.time() - t0 < lifetime:
        now = time.time()
        if identity is None and now - last_poll > 1:
            to_rack(POLL)
            last_poll = now

        r, _, _ = select.select([udp, lsn] + list(pairs), [], [], 0.1)
        for s in r:
            if s is udp:
                d, a = udp.recvfrom(4096)
                if a[0] == remote_ip:
                    emit("remote_udp", port=a[1], hex=d.hex())
                    to_rack(d)  # let the rack hear the Remote's announcement
                    # The rack answers every announcement, session or not; the
                    # Remote drops the session after ~40 s without replies.
                    if identity:
                        udp.sendto(identity, (remote_ip, PORT))
                elif d.startswith(b"DSCV") and b"PROFILINGAMP" in d:
                    if identity is None:
                        emit("identity", rack=a[0], hex=d.hex())
                    rack_ip, identity = a[0], d
            elif s is lsn:
                c, a = lsn.accept()
                emit("accept", peer=a[0], port=a[1])
                if a[0] != remote_ip or rack_ip is None:
                    c.close()
                    continue
                up = bound(socket.socket(), iface)
                up.settimeout(5)
                try:
                    up.connect((rack_ip, PORT))
                except OSError as e:
                    emit("upstream_fail", err=str(e))
                    c.close()
                    up.close()
                    continue
                up.settimeout(None)
                for x in (c, up):
                    x.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                pairs[c] = (up, "R>P")
                pairs[up] = (c, "P>R")
            else:
                peer, label = pairs[s]
                try:
                    d = s.recv(65536)
                except OSError as e:
                    d = b""
                    emit("error", dir=label, err=str(e))
                if not d:
                    emit("close", dir=label)
                    for x in (s, peer):
                        pairs.pop(x, None)
                        x.close()
                    continue
                emit("data", dir=label, n=len(d), hex=d.hex())
                try:
                    peer.sendall(d)
                except OSError as e:
                    emit("error", dir=label, err=str(e))
    emit("stop")


if __name__ == "__main__":
    main()
