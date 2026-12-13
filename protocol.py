"""
protocol.py
Shared TCP framing and packet serialization utilities for the chat room.
Uses newline-delimited UTF-8 JSON frames over SOCK_STREAM.
"""

import json
import socket
from typing import Any, Dict, Optional

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 55555
ENCODING = "utf-8"
BUFFER_SIZE = 4096
MAX_PACKET_BYTES = 65536  # 64 KB guard against malformed/unterminated streams


class PacketStream:
    """Wraps a TCP socket to send and receive complete JSON packets."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self._buffer = bytearray()

    def send(self, packet_type: str, **payload: Any) -> None:
        """Serialize a packet dictionary as a single UTF-8 JSON line and send it."""
        packet: Dict[str, Any] = {"type": packet_type, **payload}
        raw = (json.dumps(packet, ensure_ascii=False) + "\n").encode(ENCODING)
        self.sock.sendall(raw)

    def receive(self) -> Optional[Dict[str, Any]]:
        """
        Block until one complete newline-delimited JSON packet arrives.
        Returns None when the remote peer closes the connection cleanly.
        """
        while True:
            newline_index = self._buffer.find(b"\n")
            if newline_index != -1:
                raw_line = bytes(self._buffer[:newline_index])
                del self._buffer[: newline_index + 1]

                if not raw_line.strip():
                    continue

                decoded = raw_line.decode(ENCODING)
                data = json.loads(decoded)
                if not isinstance(data, dict) or "type" not in data:
                    raise ValueError("Invalid packet format: missing 'type' field.")
                return data

            if len(self._buffer) > MAX_PACKET_BYTES:
                raise ValueError("Incoming packet exceeded maximum allowed buffer size.")

            chunk = self.sock.recv(BUFFER_SIZE)
            if not chunk:
                return None
            self._buffer.extend(chunk)

    def close(self) -> None:
        """Safely shut down and close the underlying socket."""
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass