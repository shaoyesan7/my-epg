import socket, struct, time

DUR = 45
MAXP = 250

s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(0x0003))
s.settimeout(1.0)
t0 = time.time()
n = 0
print("capturing UDP 8443 for %ds..." % DUR)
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
    frag = struct.unpack("!H", ip[6:8])[0]
    off = frag & 0x1FFF
    if ip[9] != 17:
        continue
    src = ".".join(str(b) for b in ip[12:16])
    dst = ".".join(str(b) for b in ip[16:20])
    total = struct.unpack("!H", ip[2:4])[0]
    t = time.time() - t0
    if off > 0:
        print("%.2f FRAG %s > %s id=%d off=%d len=%d" % (t, src, dst, struct.unpack("!H", ip[4:6])[0], off * 8, total))
        n += 1
        continue
    if len(ip) < ihl + 8:
        continue
    sport, dport, ulen = struct.unpack("!HHH", ip[ihl:ihl + 6])
    if sport != 8443 and dport != 8443:
        continue
    print("%.2f %s.%d > %s.%d len=%d" % (t, src, sport, dst, dport, ulen - 8))
    n += 1
print("done, %d packets" % n)
