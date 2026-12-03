import socket, struct, time

PHONE = "192.168.123.222"
DUR = 40
MAXP = 800

s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(0x0003))
s.settimeout(1.0)
t0 = time.time()
n = 0
recent = {}
print("capturing phone %s non-web traffic for %ds..." % (PHONE, DUR))
while time.time() - t0 < DUR and n < MAXP:
    try:
        pkt, _ = s.recvfrom(65535)
    except socket.timeout:
        continue
    if len(pkt) < 14 or pkt[12:14] != b"\x08\x00":
        continue
    ip = pkt[14:]
    if len(ip) < 20:
        continue
    ihl = (ip[0] & 0x0F) * 4
    src = ".".join(str(b) for b in ip[12:16])
    dst = ".".join(str(b) for b in ip[16:20])
    if src != PHONE and dst != PHONE:
        continue
    other = dst if src == PHONE else src
    if other.startswith("192.168."):
        continue
    ipid = struct.unpack("!H", ip[4:6])[0]
    total = struct.unpack("!H", ip[2:4])[0]
    now = time.time()
    key = (ipid, src, dst, total)
    if key in recent and now - recent[key] < 0.3:
        continue
    recent[key] = now
    t = now - t0
    proto = ip[9]
    if proto == 17:
        if len(ip) < ihl + 8:
            continue
        sport, dport, ulen = struct.unpack("!HHH", ip[ihl:ihl + 6])
        print("%.2f UDP %s.%d > %s.%d len=%d" % (t, src, sport, dst, dport, ulen - 8))
        n += 1
    elif proto == 6:
        if len(ip) < ihl + 20:
            continue
        sport, dport = struct.unpack("!HH", ip[ihl:ihl + 4])
        if sport in (80, 443) or dport in (80, 443):
            continue
        flags = ip[ihl + 13]
        fl = ""
        if flags & 0x02:
            fl += "S"
        if flags & 0x10:
            fl += "A"
        if flags & 0x01:
            fl += "F"
        if flags & 0x04:
            fl += "R"
        if flags & 0x08:
            fl += "P"
        pay = total - ihl - ((ip[ihl + 12] >> 4) * 4)
        print("%.2f TCP %s.%d > %s.%d len=%d %s" % (t, src, sport, dst, dport, pay, fl))
        n += 1
print("done, %d packets" % n)
