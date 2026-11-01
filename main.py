import socket
import threading
import time
import dns.message
import dns.rdatatype
import dns.rcode
from collections import OrderedDict

# -----------------------------
# CONFIG
# -----------------------------

UPSTREAMS = [
    "10.33.0.2",
    "10.43.0.2",
    "10.20.0.2",
    "10.155.1.2",
]

LISTEN = ("127.0.0.1", 2053)
MAX_CACHE_SIZE = 10000  # Maximum number of cache entries
MAX_TTL_LIMIT = 300  # Upper TTL limit (in seconds) to prevent stale data

UPSTREAM_TIMEOUT = 5.0
RACE_TIMEOUT = 5.5

# -----------------------------
# THREAD-SAFE LRU CACHE
# -----------------------------

CACHE = OrderedDict()
cache_lock = threading.Lock()


def cache_get(qname, current_tx_id):
    with cache_lock:
        entry = CACHE.get(qname)
        if not entry:
            return None

        exp, raw = entry
        if exp < time.time():
            del CACHE[qname]
            return None

        # Move to the end of the structure (LRU logic)
        CACHE.move_to_end(qname)

        # Replace the original Transaction ID with the current one
        return current_tx_id + raw[2:]


def cache_set(qname, raw, ttl):
    with cache_lock:
        if qname in CACHE:
            del CACHE[qname]
        elif len(CACHE) >= MAX_CACHE_SIZE:
            CACHE.popitem(last=False)

        # Cap the TTL with a reasonable maximum limit
        final_ttl = min(ttl, MAX_TTL_LIMIT)
        CACHE[qname] = (time.time() + final_ttl, raw)


# -----------------------------
# DNS HELPERS
# -----------------------------


def get_qname(raw):
    msg = dns.message.from_wire(raw)
    return msg.question[0].name.to_text()


# -----------------------------
# RACE STATE
# -----------------------------


class RaceState:
    def __init__(self):
        self.lock = threading.Lock()
        self.winner = None
        self.errors = {}  # Collects failure reasons: {upstream: reason}
        self.event = threading.Event()


# -----------------------------
# UPSTREAM QUERY
# -----------------------------


def query_upstream(upstream, raw, state: RaceState):
    if state.event.is_set():
        return

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(UPSTREAM_TIMEOUT)

    try:
        sock.sendto(raw, (upstream, 53))
        data, _ = sock.recvfrom(4096)
    except socket.timeout:
        with state.lock:
            state.errors[upstream] = "Timeout"
        return
    except Exception as e:
        with state.lock:
            state.errors[upstream] = f"Error: {type(e).__name__}"
        return
    finally:
        sock.close()

    if state.event.is_set():
        return

    try:
        msg = dns.message.from_wire(data)
        rcode = msg.rcode()

        # If upstream returned an error (e.g., NXDOMAIN or SERVFAIL)
        if rcode != 0:
            rcode_name = dns.rcode.to_text(rcode)
            with state.lock:
                state.errors[upstream] = f"DNS {rcode_name}"
            return

        # Extract TTL from A-records in the answer section
        ttls = [ans.ttl for ans in msg.answer if ans.rdtype == dns.rdatatype.A]
        if not ttls:
            with state.lock:
                state.errors[upstream] = "No A-records"
            return

        ttl = min(ttls)
    except Exception:
        with state.lock:
            state.errors[upstream] = "Malformed DNS"
        return

    # If all checks pass, register the winner
    with state.lock:
        if state.event.is_set():
            return

        state.winner = (upstream, data, ttl)
        state.event.set()


# -----------------------------
# HANDLER
# -----------------------------


def handle_request(data, client_addr, server_sock):
    try:
        qname = get_qname(data)
    except Exception:
        return

    # -------------------------
    # CACHE FAST PATH
    # -------------------------
    cached = cache_get(qname, data[:2])
    if cached:
        print(f"[CACHE] {qname}")
        server_sock.sendto(cached, client_addr)
        return

    # -------------------------
    # RACE
    # -------------------------
    state = RaceState()

    threads = []
    for upstream in UPSTREAMS:
        t = threading.Thread(
            target=query_upstream, args=(upstream, data, state), daemon=True
        )
        t.start()
        threads.append(t)

    # Wait for the winner or global race timeout
    state.event.wait(timeout=RACE_TIMEOUT)
    with state.lock:
        winner = state.winner

    if winner:
        upstream, resp, ttl = winner

        print(f"[WIN] {qname} -> {upstream} (TTL: {ttl}s)")

        cache_set(qname, resp, ttl)
        server_sock.sendto(resp, client_addr)
        return

    # Build error log based on responses from upstreams
    with state.lock:
        reasons = ", ".join([f"{ip}: {err}" for ip, err in state.errors.items()])

    if not reasons:
        reasons = "All upstreams timed out entirely"

    print(f"[FAIL] {qname} | Reason -> {reasons}")


# -----------------------------
# MAIN LOOP
# -----------------------------


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(LISTEN)

    print(f"DNS proxy listening on {LISTEN[0]}:{LISTEN[1]}")

    while True:
        data, addr = sock.recvfrom(4096)

        threading.Thread(
            target=handle_request, args=(data, addr, sock), daemon=True
        ).start()


if __name__ == "__main__":
    main()
