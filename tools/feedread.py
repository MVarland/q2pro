#!/usr/bin/env python3
"""
feedread.py - read the TNG stats feed out of an MVD2 demo (.mvd2 or .mvd2.gz)

The feed is plain text lines carried in svc_userstatistic (31) unicasts to
the MVD dummy, see doc/stats-feed.md. This reader walks the demo's blocks,
finds reliable/unreliable unicasts (mvd_unicast / mvd_unicast_r), and pulls
out every svc_userstatistic string + long that starts one.

Usage:
  feedread.py demo.mvd2.gz            print every feed line
  feedread.py demo.mvd2.gz --totals   final totals per player (last matchstats
                                      merged with later matchdeltas)
"""
import zlib
import shlex
import struct
import sys

SVC_USERSTATISTIC = 31
MVD_UNICAST, MVD_UNICAST_R = 8, 9  # mvd_ops_t in src/server/mvd/protocol.h
SVCMD_BITS = 5
SVCMD_MASK = (1 << SVCMD_BITS) - 1


def open_demo(path):
    data = open(path, "rb").read()
    if data[:2] == b"\x1f\x8b":
        # tolerate a demo that is still being written (no gzip trailer yet)
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        data = d.decompress(data)
    return data


def feed_lines(data):
    """Yield (line, version) for every feed line, in demo order.

    The demo is a magic word followed by blocks of [uint16 length][message].
    Rather than parse every entity delta, we scan each block for the unicast
    header pattern and check that the bytes after it form valid feed
    commands: [op|ext][len][client][31 string\\0 long]... up to len bytes.
    """
    pos = 4  # MVD2 magic
    while pos + 2 <= len(data):
        (blen,) = struct.unpack_from("<H", data, pos)
        pos += 2
        if blen == 0:
            break
        block = data[pos:pos + blen]
        pos += blen
        i = 0
        while i + 4 < len(block):
            op = block[i] & SVCMD_MASK
            if op in (MVD_UNICAST, MVD_UNICAST_R) and block[i + 3] == SVC_USERSTATISTIC:
                length = block[i + 1] | ((block[i] >> SVCMD_BITS) << 8)
                body = block[i + 3:i + 3 + length]
                lines = parse_body(body)
                if lines is not None:
                    yield from lines
                    i += 3 + length
                    continue
            i += 1


def parse_body(body):
    out, j = [], 0
    while j < len(body):
        if body[j] != SVC_USERSTATISTIC:
            return None
        end = body.find(b"\x00", j + 1)
        if end < 0 or end + 5 > len(body):
            return None
        line = body[j + 1:end].decode("latin-1")
        (ver,) = struct.unpack_from("<i", body, end + 1)
        # a feed line is "name key=value ...", version 1 or later
        name = line.split(" ", 1)[0]
        if ver < 1 or not name.isalpha() or not name.islower():
            return None
        out.append((line, ver))
        j = end + 5
    return out


def parse_record(line):
    """'name k=v k="quoted v"' -> (name, {k: v})"""
    parts = shlex.split(line, posix=True)
    fields = {}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        fields[k] = v
    return parts[0], fields


def totals(data):
    players, stats = {}, {}
    for line, _ in feed_lines(data):
        name, f = parse_record(line)
        if name == "pmap":
            players[f["p"]] = f
        elif name == "matchstats":
            stats.setdefault(f["p"], {}).update(f)
        elif name == "matchdelta":
            stats.setdefault(f["p"], {}).update(f)
    return players, stats


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    data = open_demo(sys.argv[1])
    if "--totals" in sys.argv:
        players, stats = totals(data)
        print("%-4s %-16s %3s %5s %5s %5s %6s %6s %6s" % ("p", "name", "t", "k", "as", "d", "dd", "tdd", "acc"))
        for p, s in sorted(stats.items(), key=lambda kv: -int(kv[1].get("k", 0))):
            sh, ht = int(s.get("sh", 0)), int(s.get("ht", 0))
            name = players.get(p, {}).get("n", "?")
            print("%-4s %-16s %3s %5s %5s %5s %6s %6s %5.1f%%" % (
                p, name[:16], s.get("t", ""), s.get("k", 0), s.get("as", 0), s.get("d", 0),
                s.get("dd", 0), s.get("tdd", 0), 100.0 * ht / sh if sh else 0))
    else:
        for line, ver in feed_lines(data):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
