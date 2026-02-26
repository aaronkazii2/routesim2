import json
import heapq
from simulator.node import Node

def link_key(a, b):
    return frozenset({a, b})

class Link_State_Node(Node):
    def __init__(self, id):
        super().__init__(id)
        self.local_links = {}
        self.link_seq = {}
        self.lsdb = {}
        self.routes = {}
        self.dirty = True

    def __str__(self):
        return (
            f"id={self.id}\n"
            f"local_links={self.local_links}\n"
            f"link_seq={self.link_seq}\n"
            f"lsdb={self.lsdb}\n"
            f"routes={self.routes}"
        )

    def link_has_been_updated(self, neighbor, latency):
        new_neighbor = (latency != -1 and neighbor not in self.local_links)

        if latency == -1:
            if neighbor in self.local_links:
                del self.local_links[neighbor]
            if neighbor in self.neighbors:
                self.neighbors.remove(neighbor)
        else:
            self.local_links[neighbor] = int(latency)
            if neighbor not in self.neighbors:
                self.neighbors.append(neighbor)

        k = link_key(self.id, neighbor)
        self.link_seq[k] = self.link_seq.get(k, 0) + 1
        seq = self.link_seq[k]

        u, v = sorted(k)

        self.lsdb[k] = {"seq": seq, "u": u, "v": v, "cost": int(latency)}
        self.dirty = True

        msg = json.dumps(
            {"type": "LSA", "u": u, "v": v, "cost": int(latency), "seq": seq, "sender": self.id}
        )
        self.send_to_neighbors(msg)

        if new_neighbor:
            for info in self.lsdb.values():
                sync_msg = json.dumps(
                    {
                        "type": "LSA",
                        "u": info["u"],
                        "v": info["v"],
                        "cost": info["cost"],
                        "seq": info["seq"],
                        "sender": self.id,
                    }
                )
                self.send_to_neighbor(neighbor, sync_msg)

    def process_incoming_routing_message(self, m):
        payload = json.loads(m)

        if payload["type"] != "LSA":
            return

        u = payload["u"]
        v = payload["v"]
        cost = payload["cost"]
        seq = payload["seq"]
        sender = payload["sender"]

        k = link_key(u, v)

        if (k not in self.lsdb) or (seq > self.lsdb[k]["seq"]):
            self.lsdb[k] = {"seq": seq, "u": u, "v": v, "cost": cost}
            self.dirty = True

            forward = json.dumps(
                {"type": "LSA", "u": u, "v": v, "cost": cost, "seq": seq, "sender": self.id}
            )
            for n in self.neighbors:
                if n != sender:
                    self.send_to_neighbor(n, forward)

        elif seq < self.lsdb[k]["seq"]:
            newer = self.lsdb[k]
            back = json.dumps(
                {
                    "type": "LSA",
                    "u": newer["u"],
                    "v": newer["v"],
                    "cost": newer["cost"],
                    "seq": newer["seq"],
                    "sender": self.id,
                }
            )
            self.send_to_neighbor(sender, back)

    def get_next_hop(self, destination):
        if destination == self.id:
            return self.id

        if self.dirty:
            adj = {}
            for info in self.lsdb.values():
                if info["cost"] == -1:
                    continue
                u = info["u"]
                v = info["v"]
                c = info["cost"]
                if u not in adj:
                    adj[u] = {}
                if v not in adj:
                    adj[v] = {}
                adj[u][v] = c
                adj[v][u] = c

            dist = {self.id: 0}
            prev = {}
            pq = [(0, self.id)]

            while pq:
                d, node = heapq.heappop(pq)
                if d != dist.get(node):
                    continue
                for nxt, w in adj.get(node, {}).items():
                    nd = d + w
                    if (nxt not in dist) or (nd < dist[nxt]):
                        dist[nxt] = nd
                        prev[nxt] = node
                        heapq.heappush(pq, (nd, nxt))

            self.routes = {}
            for dest in dist:
                if dest == self.id:
                    continue
                cur = dest
                while cur in prev and prev[cur] != self.id:
                    cur = prev[cur]
                if cur in prev and prev[cur] == self.id:
                    self.routes[dest] = cur

            self.dirty = False

        if destination in self.routes:
            return self.routes[destination]
        return -1