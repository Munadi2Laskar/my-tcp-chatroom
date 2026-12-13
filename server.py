"""
server.py
Multi-threaded TCP Chat Room Server supporting public broadcast,
private direct messages (/dm), live user lists, and admin moderation.
"""

import json
import os
import re
import socket
import threading
from datetime import datetime
from typing import Dict, Optional, Set, Tuple

from protocol import DEFAULT_HOST, DEFAULT_PORT, PacketStream

ADMIN_PASSCODE = os.environ.get("CHAT_ADMIN_KEY", "admin123")
BANS_FILE = "bans.json"
NICK_PATTERN = re.compile(r"^[A-Za-z0-9_-]{2,20}$")


def current_time() -> str:
    return datetime.now().strftime("%H:%M:%S")


class ChatServer:
    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
        self.host = host
        self.port = port
        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        # Maps client socket -> {"stream": PacketStream, "nick": str, "role": str, "addr": Tuple[str, int]}
        self.clients: Dict[socket.socket, Dict] = {}
        self.lock = threading.Lock()
        self.banned_nicks: Set[str] = self._load_bans()
        self.running = threading.Event()

    def _load_bans(self) -> Set[str]:
        if not os.path.exists(BANS_FILE):
            return set()
        try:
            with open(BANS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {str(name).lower() for name in data if isinstance(name, str)}
        except (OSError, json.JSONDecodeError):
            return set()

    def _save_bans(self) -> None:
        try:
            with open(BANS_FILE, "w", encoding="utf-8") as f:
                json.dump(sorted(self.banned_nicks), f, indent=2)
        except OSError as exc:
            self.log("WARN", f"Could not persist bans file: {exc}")

    def log(self, tag: str, message: str) -> None:
        print(f"[{current_time()}] [{tag}] {message}")

    def start(self) -> None:
        self.server_sock.bind((self.host, self.port))
        self.server_sock.listen(10)
        self.server_sock.settimeout(1.0)
        self.running.set()

        self.log("LISTEN", f"TCP Chat Server active on {self.host}:{self.port}")
        self.log("INFO", f"Admin passcode set to '{ADMIN_PASSCODE}' (override via CHAT_ADMIN_KEY)")

        try:
            while self.running.is_set():
                try:
                    client_sock, addr = self.server_sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break

                self.log("CONNECT", f"Incoming TCP connection from {addr[0]}:{addr[1]}")
                worker = threading.Thread(
                    target=self._handle_client,
                    args=(client_sock, addr),
                    daemon=True,
                )
                worker.start()
        except KeyboardInterrupt:
            self.log("SHUTDOWN", "KeyboardInterrupt received. Closing server...")
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        self.running.clear()
        with self.lock:
            streams = [info["stream"] for info in self.clients.values()]
            self.clients.clear()

        for stream in streams:
            try:
                stream.send("system", text="Server is shutting down.", timestamp=current_time())
            except OSError:
                pass
            stream.close()

        try:
            self.server_sock.close()
        except OSError:
            pass
        self.log("STOPPED", "Server socket closed cleanly.")

    def _broadcast(self, packet_type: str, exclude: Optional[socket.socket] = None, **payload) -> None:
        with self.lock:
            targets = [
                info["stream"]
                for sock, info in self.clients.items()
                if sock is not exclude
            ]

        for stream in targets:
            try:
                stream.send(packet_type, **payload)
            except OSError:
                pass

    def _broadcast_user_list(self) -> None:
        with self.lock:
            users = sorted(
                [{"nick": info["nick"], "role": info["role"]} for info in self.clients.values()],
                key=lambda u: (0 if u["role"] == "admin" else 1, u["nick"].lower()),
            )
        self._broadcast("user_list", users=users)

    def _find_client_by_nick(self, target_nick: str) -> Optional[Tuple[socket.socket, Dict]]:
        target_lower = target_nick.lower()
        with self.lock:
            for sock, info in self.clients.items():
                if info["nick"].lower() == target_lower:
                    return sock, info
        return None

    def _remove_client(self, client_sock: socket.socket) -> None:
        with self.lock:
            info = self.clients.pop(client_sock, None)

        if info:
            nick = info["nick"]
            self.log("LEAVE", f"{nick} disconnected.")
            self._broadcast("system", text=f"{nick} left the chat.", timestamp=current_time())
            self._broadcast_user_list()

    def _authenticate_handshake(
        self, client_sock: socket.socket, stream: PacketStream, addr: Tuple[str, int]
    ) -> Optional[Dict]:
        """Expects an initial 'join' packet and validates nickname, bans, and optional admin key."""
        client_sock.settimeout(15.0)
        try:
            first_packet = stream.receive()
        except (OSError, ValueError, json.JSONDecodeError):
            return None
        finally:
            client_sock.settimeout(None)

        if not first_packet or first_packet.get("type") != "join":
            stream.send("auth_error", reason="Expected 'join' handshake packet.")
            return None

        nick = str(first_packet.get("nick", "")).strip()
        admin_key = str(first_packet.get("admin_key", "")).strip()

        if not NICK_PATTERN.match(nick):
            stream.send(
                "auth_error",
                reason="Nickname must be 2-20 characters (letters, numbers, '_' or '-').",
            )
            return None

        with self.lock:
            if nick.lower() in self.banned_nicks:
                stream.send("auth_error", reason=f"Nickname '{nick}' is banned from this server.")
                return None

            if any(info["nick"].lower() == nick.lower() for info in self.clients.values()):
                stream.send("auth_error", reason=f"Nickname '{nick}' is already in use.")
                return None

            role = "user"
            if admin_key:
                if admin_key != ADMIN_PASSCODE:
                    stream.send("auth_error", reason="Invalid admin passcode.")
                    return None
                role = "admin"

            client_info = {
                "stream": stream,
                "nick": nick,
                "role": role,
                "addr": addr,
            }
            self.clients[client_sock] = client_info
            return client_info

    def _handle_client(self, client_sock: socket.socket, addr: Tuple[str, int]) -> None:
        stream = PacketStream(client_sock)
        client_info = self._authenticate_handshake(client_sock, stream, addr)

        if not client_info:
            stream.close()
            self.log("REJECT", f"Handshake rejected for {addr[0]}:{addr[1]}")
            return

        nick = client_info["nick"]
        role = client_info["role"]
        self.log("JOIN", f"{nick} ({role}) joined from {addr[0]}:{addr[1]}")

        try:
            stream.send("welcome", nick=nick, role=role, timestamp=current_time())
            self._broadcast(
                "system",
                text=f"{nick} joined the chat{' [Admin]' if role == 'admin' else ''}.",
                timestamp=current_time(),
            )
            self._broadcast_user_list()

            while self.running.is_set():
                packet = stream.receive()
                if packet is None:
                    break
                self._route_packet(client_sock, packet)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self.log("DROP", f"Connection error with {nick}: {exc}")
        finally:
            self._remove_client(client_sock)
            stream.close()

    def _route_packet(self, sender_sock: socket.socket, packet: Dict) -> None:
        with self.lock:
            sender_info = self.clients.get(sender_sock)
        if not sender_info:
            return

        sender_nick = sender_info["nick"]
        sender_role = sender_info["role"]
        sender_stream: PacketStream = sender_info["stream"]
        pkt_type = packet.get("type")

        if pkt_type == "chat":
            text = str(packet.get("text", "")).strip()
            if not text:
                return
            if text.startswith("/"):
                self._handle_slash_command(sender_sock, sender_info, text)
                return

            self.log("CHAT", f"{sender_nick}: {text}")
            self._broadcast(
                "chat",
                sender=sender_nick,
                role=sender_role,
                text=text,
                timestamp=current_time(),
            )

        elif pkt_type == "dm":
            target = str(packet.get("target", "")).strip()
            text = str(packet.get("text", "")).strip()
            self._send_direct_message(sender_nick, sender_stream, target, text)

        elif pkt_type == "kick":
            target = str(packet.get("target", "")).strip()
            reason = str(packet.get("reason", "Removed by an administrator.")).strip()
            self._kick_user(sender_nick, sender_role, sender_stream, target, reason)

        elif pkt_type == "ban":
            target = str(packet.get("target", "")).strip()
            reason = str(packet.get("reason", "Banned by an administrator.")).strip()
            self._ban_user(sender_nick, sender_role, sender_stream, target, reason)

        elif pkt_type == "unban":
            target = str(packet.get("target", "")).strip()
            self._unban_user(sender_nick, sender_role, sender_stream, target)

        else:
            sender_stream.send("error", text=f"Unknown packet type: {pkt_type}", timestamp=current_time())

    def _handle_slash_command(self, sender_sock: socket.socket, sender_info: Dict, raw_cmd: str) -> None:
        sender_nick = sender_info["nick"]
        sender_role = sender_info["role"]
        sender_stream: PacketStream = sender_info["stream"]

        parts = raw_cmd.split(" ", 2)
        cmd = parts[0].lower()

        if cmd == "/help":
            help_text = (
                "Commands: /users | /dm <user> <message> | "
                "/kick <user> [reason] (admin) | /ban <user> [reason] (admin) | /unban <user> (admin)"
            )
            sender_stream.send("system", text=help_text, timestamp=current_time())

        elif cmd == "/users":
            with self.lock:
                names = [
                    f"{info['nick']}{'*' if info['role'] == 'admin' else ''}"
                    for info in self.clients.values()
                ]
            sender_stream.send(
                "system",
                text=f"Online ({len(names)}): {', '.join(sorted(names))}",
                timestamp=current_time(),
            )

        elif cmd == "/dm":
            if len(parts) < 3 or not parts[2].strip():
                sender_stream.send("error", text="Usage: /dm <nickname> <message>", timestamp=current_time())
                return
            self._send_direct_message(sender_nick, sender_stream, parts[1], parts[2].strip())

        elif cmd == "/kick":
            if len(parts) < 2:
                sender_stream.send("error", text="Usage: /kick <nickname> [reason]", timestamp=current_time())
                return
            reason = parts[2].strip() if len(parts) == 3 and parts[2].strip() else "Removed by admin."
            self._kick_user(sender_nick, sender_role, sender_stream, parts[1], reason)

        elif cmd == "/ban":
            if len(parts) < 2:
                sender_stream.send("error", text="Usage: /ban <nickname> [reason]", timestamp=current_time())
                return
            reason = parts[2].strip() if len(parts) == 3 and parts[2].strip() else "Banned by admin."
            self._ban_user(sender_nick, sender_role, sender_stream, parts[1], reason)

        elif cmd == "/unban":
            if len(parts) < 2:
                sender_stream.send("error", text="Usage: /unban <nickname>", timestamp=current_time())
                return
            self._unban_user(sender_nick, sender_role, sender_stream, parts[1])

        else:
            sender_stream.send(
                "error",
                text=f"Unknown command '{cmd}'. Type /help for available commands.",
                timestamp=current_time(),
            )

    def _send_direct_message(
        self, sender_nick: str, sender_stream: PacketStream, target_nick: str, text: str
    ) -> None:
        if not target_nick or not text:
            sender_stream.send("error", text="Recipient and message cannot be empty.", timestamp=current_time())
            return

        if target_nick.lower() == sender_nick.lower():
            sender_stream.send("error", text="You cannot send a direct message to yourself.", timestamp=current_time())
            return

        found = self._find_client_by_nick(target_nick)
        if not found:
            sender_stream.send("error", text=f"User '{target_nick}' is not online.", timestamp=current_time())
            return

        _, target_info = found
        real_target_nick = target_info["nick"]
        ts = current_time()

        try:
            target_info["stream"].send(
                "dm", sender=sender_nick, target=real_target_nick, text=text, timestamp=ts
            )
            sender_stream.send(
                "dm", sender=sender_nick, target=real_target_nick, text=text, timestamp=ts
            )
            self.log("DM", f"{sender_nick} -> {real_target_nick}")
        except OSError:
            sender_stream.send("error", text=f"Failed to deliver DM to '{real_target_nick}'.", timestamp=ts)

    def _kick_user(
        self,
        admin_nick: str,
        admin_role: str,
        admin_stream: PacketStream,
        target_nick: str,
        reason: str,
    ) -> None:
        if admin_role != "admin":
            admin_stream.send("error", text="Permission denied: Admin privileges required.", timestamp=current_time())
            return

        if target_nick.lower() == admin_nick.lower():
            admin_stream.send("error", text="You cannot kick yourself.", timestamp=current_time())
            return

        found = self._find_client_by_nick(target_nick)
        if not found:
            admin_stream.send("error", text=f"User '{target_nick}' is not online.", timestamp=current_time())
            return

        target_sock, target_info = found
        real_target = target_info["nick"]

        with self.lock:
            self.clients.pop(target_sock, None)

        try:
            target_info["stream"].send("kicked", by=admin_nick, reason=reason, timestamp=current_time())
        except OSError:
            pass
        target_info["stream"].close()

        self.log("KICK", f"{real_target} kicked by {admin_nick} ({reason})")
        self._broadcast(
            "system",
            text=f"{real_target} was kicked by {admin_nick} ({reason}).",
            timestamp=current_time(),
        )
        self._broadcast_user_list()

    def _ban_user(
        self,
        admin_nick: str,
        admin_role: str,
        admin_stream: PacketStream,
        target_nick: str,
        reason: str,
    ) -> None:
        if admin_role != "admin":
            admin_stream.send("error", text="Permission denied: Admin privileges required.", timestamp=current_time())
            return

        if not target_nick or target_nick.lower() == admin_nick.lower():
            admin_stream.send("error", text="Invalid target for ban.", timestamp=current_time())
            return

        with self.lock:
            self.banned_nicks.add(target_nick.lower())
            self._save_bans()

        found = self._find_client_by_nick(target_nick)
        if found:
            target_sock, target_info = found
            real_target = target_info["nick"]
            with self.lock:
                self.clients.pop(target_sock, None)
            try:
                target_info["stream"].send("banned", by=admin_nick, reason=reason, timestamp=current_time())
            except OSError:
                pass
            target_info["stream"].close()
            self._broadcast_user_list()
        else:
            real_target = target_nick

        self.log("BAN", f"{real_target} banned by {admin_nick} ({reason})")
        self._broadcast(
            "system",
            text=f"{real_target} was permanently banned by {admin_nick} ({reason}).",
            timestamp=current_time(),
        )

    def _unban_user(
        self, admin_nick: str, admin_role: str, admin_stream: PacketStream, target_nick: str
    ) -> None:
        if admin_role != "admin":
            admin_stream.send("error", text="Permission denied: Admin privileges required.", timestamp=current_time())
            return

        with self.lock:
            removed = target_nick.lower() in self.banned_nicks
            self.banned_nicks.discard(target_nick.lower())
            if removed:
                self._save_bans()

        if removed:
            self.log("UNBAN", f"{target_nick} unbanned by {admin_nick}")
            admin_stream.send("system", text=f"Unbanned '{target_nick}'.", timestamp=current_time())
        else:
            admin_stream.send("error", text=f"'{target_nick}' is not on the ban list.", timestamp=current_time())


if __name__ == "__main__":
    ChatServer().start()