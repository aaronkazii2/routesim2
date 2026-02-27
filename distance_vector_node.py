import json
from simulator.node import Node


class DistanceVectorNode(Node):
    def __init__(self, id):
        super().__init__(id)
        self.link_costs = {}            # neighbor -> latency
        self.neighbor_vectors = {}      # neighbor -> {dest -> {"cost": c, "path": [...]}}
        self.neighbor_latest_seq = {}   # neighbor -> newest sequence number seen
        self.routes = {
            self.id: {"cost": 0, "next_hop": self.id, "path": [self.id]}
        }
        self.local_seq = 0

    # Return a string
    def __str__(self):
        lines = [f"id={self.id}", "routing_table:"]
        for dest in sorted(self.routes.keys()):
            entry = self.routes[dest]
            lines.append(
                f"  dest={dest} next={entry['next_hop']} cost={entry['cost']} path={entry['path']}"
            )
        return "\n".join(lines)

    # Fill in this function
    def link_has_been_updated(self, neighbor, latency):
        # Treat any negative/None latency as deletion.
        topology_changed = False

        delete_link = False
        if latency is None:
            delete_link = True
        else:
            try:
                latency = int(latency)
            except Exception:
                return
            if latency < 0:
                delete_link = True

        if delete_link:
            if neighbor in self.link_costs:
                topology_changed = True
                del self.link_costs[neighbor]
            self.neighbor_vectors.pop(neighbor, None)
            self.neighbor_latest_seq.pop(neighbor, None)
        else:
            if self.link_costs.get(neighbor) != latency:
                topology_changed = True
            self.link_costs[neighbor] = latency

        changed_routes = self._recompute_routes()
        if topology_changed or changed_routes:
            self._send_vector()

    # Fill in this function
    def process_incoming_routing_message(self, m):
        try:
            msg = json.loads(m)
        except Exception:
            return

        if msg.get("type") != "DV":
            return

        sender = msg.get("sender")
        seq = msg.get("seq")
        vector = msg.get("vector")

        try:
            sender = int(sender)
            seq = int(seq)
        except Exception:
            return

        if not isinstance(vector, dict):
            return

        # Ignore stale/in-flight messages from nodes we are not currently linked to.
        if sender not in self.link_costs:
            return

        old_seq = self.neighbor_latest_seq.get(sender)
        if old_seq is not None and seq <= old_seq:
            return
        self.neighbor_latest_seq[sender] = seq

        parsed = {}
        for dest_key, info in vector.items():
            if not isinstance(info, dict):
                continue

            try:
                dest = int(dest_key)
            except Exception:
                continue

            cost = info.get("cost")
            path = info.get("path")

            try:
                cost = int(cost)
            except Exception:
                continue
            if cost < 0:
                continue
            if not isinstance(path, list) or len(path) == 0:
                continue

            normalized_path = []
            valid_path = True
            for node in path:
                if isinstance(node, int):
                    normalized_path.append(node)
                else:
                    try:
                        normalized_path.append(int(node))
                    except Exception:
                        valid_path = False
                        break
            if not valid_path:
                continue

            parsed[dest] = {"cost": cost, "path": normalized_path}

        self.neighbor_vectors[sender] = parsed
        if self._recompute_routes():
            self._send_vector()

    # Return a neighbor, -1 if no path to destination
    def get_next_hop(self, destination):
        if destination == self.id:
            return self.id
        if destination in self.routes:
            return self.routes[destination]["next_hop"]
        return -1

    def _send_vector(self):
        self.local_seq += 1
        advertised = {}
        for dest, entry in self.routes.items():
            advertised[str(dest)] = {
                "cost": entry["cost"],
                "path": list(entry["path"]),
            }
        msg = json.dumps(
            {
                "type": "DV",
                "sender": self.id,
                "seq": self.local_seq,
                "vector": advertised,
            }
        )
        self.send_to_neighbors(msg)

    def _recompute_routes(self):
        old_routes = self.routes
        new_routes = {
            self.id: {"cost": 0, "next_hop": self.id, "path": [self.id]}
        }

        for neighbor, link_cost in self.link_costs.items():
            self._consider_candidate(
                new_routes,
                neighbor,
                link_cost,
                neighbor,
                [self.id, neighbor],
            )

            neighbor_vector = self.neighbor_vectors.get(neighbor, {})
            for dest, info in neighbor_vector.items():
                if dest == self.id:
                    continue

                adv_cost = info.get("cost")
                adv_path = info.get("path")

                if not isinstance(adv_cost, int):
                    continue
                if adv_cost < 0:
                    continue
                if not isinstance(adv_path, list) or len(adv_path) == 0:
                    continue
                if adv_path[0] != neighbor:
                    continue
                if adv_path[-1] != dest:
                    continue
                if len(set(adv_path)) != len(adv_path):
                    continue
                if self.id in adv_path:
                    continue

                self._consider_candidate(
                    new_routes,
                    dest,
                    link_cost + adv_cost,
                    neighbor,
                    [self.id] + list(adv_path),
                )

        self.routes = new_routes
        return self._routes_changed(old_routes, new_routes)

    def _consider_candidate(self, table, destination, cost, next_hop, path):
        current = table.get(destination)
        candidate = (cost, next_hop, path)

        if current is None:
            table[destination] = {
                "cost": cost,
                "next_hop": next_hop,
                "path": list(path),
            }
            return

        current_key = (current["cost"], current["next_hop"], current["path"])
        if self._is_better(candidate, current_key):
            table[destination] = {
                "cost": cost,
                "next_hop": next_hop,
                "path": list(path),
            }

    def _is_better(self, candidate, current):
        cand_cost, cand_next, cand_path = candidate
        cur_cost, cur_next, cur_path = current

        if cand_cost != cur_cost:
            return cand_cost < cur_cost
        if cand_next != cur_next:
            return cand_next < cur_next
        return tuple(cand_path) < tuple(cur_path)

    def _routes_changed(self, old_routes, new_routes):
        if set(old_routes.keys()) != set(new_routes.keys()):
            return True

        for dest in old_routes.keys():
            old_entry = old_routes[dest]
            new_entry = new_routes[dest]
            if old_entry["cost"] != new_entry["cost"]:
                return True
            if old_entry["next_hop"] != new_entry["next_hop"]:
                return True
            if old_entry["path"] != new_entry["path"]:
                return True

        return False


# Keep compatibility with simulator configs/stubs that import Distance_Vector_Node.
Distance_Vector_Node = DistanceVectorNode
