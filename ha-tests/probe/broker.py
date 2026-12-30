"""A very small MQTT 3.1.1 broker, only for the test: QoS 0 and 1, kept messages, + and # in topics."""
import asyncio, struct


def fits(pattern, topic):
    p, t = pattern.split("/"), topic.split("/")
    for i, x in enumerate(p):
        if x == "#":
            return True
        if i >= len(t) or x not in ("+", t[i]):
            return False
    return len(p) == len(t)


class Broker:
    def __init__(self):
        self.kept, self.clients, self.heard = {}, {}, []

    async def start(self, port=1883):
        self.server = await asyncio.start_server(self.client, "127.0.0.1", port)

    @staticmethod
    def packet(kind, body):
        n, out = len(body), bytearray([kind])
        while True:
            out.append(n % 128 | (128 if n > 127 else 0))
            n //= 128
            if not n:
                return bytes(out) + body

    def send(self, w, topic, payload, retain=False):
        t = topic.encode()
        w.write(self.packet(0x30 | retain, struct.pack(">H", len(t)) + t + payload))

    def publish(self, topic, payload, retain=False):
        payload = payload if isinstance(payload, bytes) else payload.encode()
        if retain:
            self.kept[topic] = payload
        for f in self.heard:
            f(topic, payload)
        for w, subs in list(self.clients.items()):
            if any(fits(s, topic) for s in subs):
                self.send(w, topic, payload)

    async def client(self, r, w):
        try:
            while True:
                kind, n, shift = (await r.readexactly(1))[0], 0, 0
                while True:
                    b = (await r.readexactly(1))[0]
                    n |= (b & 127) << shift
                    shift += 7
                    if b < 128:
                        break
                body = await r.readexactly(n)
                what = kind >> 4
                if what == 1:
                    self.clients[w] = set()
                    w.write(b"\x20\x02\x00\x00")
                elif what == 3:
                    k = struct.unpack(">H", body[:2])[0]
                    topic, i, qos = body[2:2 + k].decode(), 2 + k, kind >> 1 & 3
                    if qos:
                        w.write(b"\x40\x02" + body[i:i + 2])
                        i += 2
                    self.publish(topic, body[i:], bool(kind & 1))
                elif what == 8:
                    i, codes, new = 2, b"", []
                    while i < len(body):
                        k = struct.unpack(">H", body[i:i + 2])[0]
                        new.append(body[i + 2:i + 2 + k].decode())
                        codes += bytes([min(1, body[i + 2 + k])])
                        i += 3 + k
                    self.clients[w] |= set(new)
                    w.write(self.packet(0x90, body[:2] + codes))
                    for t, p in self.kept.items():
                        if any(fits(s, t) for s in new):
                            self.send(w, t, p, True)
                elif what == 10:
                    w.write(b"\xb0\x02" + body[:2])
                elif what == 12:
                    w.write(b"\xd0\x00")
                elif what == 14:
                    return
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.clients.pop(w, None)
            w.close()
