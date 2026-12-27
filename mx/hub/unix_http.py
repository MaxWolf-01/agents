"""HTTP to a hub over the unix socket it is reached at."""

import http.client
import socket
from pathlib import Path


class PeerConnection(http.client.HTTPConnection):
    """HTTP to a peer's hub over the unix socket it is reached at."""

    def __init__(self, path: Path, timeout: float):
        super().__init__("hub", timeout=timeout)
        self.socket_path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.socket_path))
