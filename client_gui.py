"""
client_gui.py
Dark-mode Tkinter GUI client for the Multi-Threaded TCP Chat Room.
Uses a thread-safe queue to decouple socket I/O from UI rendering.
"""

import json
import queue
import socket
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, simpledialog
from typing import Any, Dict, List, Optional

from protocol import DEFAULT_HOST, DEFAULT_PORT, PacketStream

# Modern Dark Slate Color Palette
COLORS = {
    "bg_dark": "#1e1f22",       # Outer frame / sidebar
    "bg_main": "#313338",       # Main chat canvas
    "bg_card": "#2b2d31",       # Login card / header bar
    "bg_input": "#383a40",      # Text entry fields
    "bg_hover": "#404249",      # Secondary button / selection
    "accent": "#5865f2",        # Primary action button
    "accent_hover": "#4752c4",
    "danger": "#da373c",        # Kick / Ban / Disconnect
    "danger_hover": "#a12828",
    "success": "#23a55a",       # Online status indicator
    "text_primary": "#f2f3f5",
    "text_secondary": "#b5bac1",
    "text_muted": "#949ba4",
    "dm_color": "#c084fc",      # Direct message highlight
    "admin_color": "#f87171",   # Admin badge highlight
    "self_color": "#38bdf8",    # Own nickname highlight
    "other_color": "#4ade80",   # Other users' nicknames
}

FONT_FAMILY = "Segoe UI"
MONO_FONT = "Consolas"


class ChatClientApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("TCP Chat Room — Network Programming Client")
        self.root.geometry("920x600")
        self.root.minsize(760, 500)
        self.root.configure(bg=COLORS["bg_dark"])

        # Networking & concurrency state
        self.stream: Optional[PacketStream] = None
        self.connected = threading.Event()
        self.ui_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue()

        # Session identity
        self.nick: str = ""
        self.role: str = "user"
        self.host: str = DEFAULT_HOST
        self.port: int = DEFAULT_PORT
        self.online_users: List[Dict[str, str]] = []

        # UI containers
        self.login_frame: Optional[tk.Frame] = None
        self.chat_frame: Optional[tk.Frame] = None

        self._build_login_view()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(40, self._poll_queue)

    # ------------------------------------------------------------------
    # View 1: Connection / Login Screen
    # ------------------------------------------------------------------
    def _build_login_view(self) -> None:
        if self.chat_frame is not None:
            self.chat_frame.destroy()
            self.chat_frame = None

        self.login_frame = tk.Frame(self.root, bg=COLORS["bg_dark"])
        self.login_frame.pack(fill=tk.BOTH, expand=True)

        card = tk.Frame(
            self.login_frame,
            bg=COLORS["bg_card"],
            padx=36,
            pady=32,
            highlightbackground="#3f4147",
            highlightthickness=1,
        )
        card.place(relx=0.5, rely=0.5, anchor=tk.CENTER, width=420)

        tk.Label(
            card,
            text="TCP Chat Room",
            font=(FONT_FAMILY, 20, "bold"),
            fg=COLORS["text_primary"],
            bg=COLORS["bg_card"],
        ).pack(anchor="w")

        tk.Label(
            card,
            text="Multi-Threaded Socket Client • JSON Framing Protocol",
            font=(FONT_FAMILY, 9),
            fg=COLORS["text_muted"],
            bg=COLORS["bg_card"],
        ).pack(anchor="w", pady=(2, 18))

        # Server Host & Port Row
        net_row = tk.Frame(card, bg=COLORS["bg_card"])
        net_row.pack(fill=tk.X, pady=(0, 12))

        host_col = tk.Frame(net_row, bg=COLORS["bg_card"])
        host_col.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        tk.Label(
            host_col,
            text="SERVER IP / HOST",
            font=(FONT_FAMILY, 8, "bold"),
            fg=COLORS["text_secondary"],
            bg=COLORS["bg_card"],
        ).pack(anchor="w", pady=(0, 4))
        self.host_var = tk.StringVar(value=DEFAULT_HOST)
        self.host_entry = self._styled_entry(host_col, self.host_var)
        self.host_entry.pack(fill=tk.X, ipady=6)

        port_col = tk.Frame(net_row, bg=COLORS["bg_card"], width=100)
        port_col.pack(side=tk.RIGHT)
        tk.Label(
            port_col,
            text="PORT",
            font=(FONT_FAMILY, 8, "bold"),
            fg=COLORS["text_secondary"],
            bg=COLORS["bg_card"],
        ).pack(anchor="w", pady=(0, 4))
        self.port_var = tk.StringVar(value=str(DEFAULT_PORT))
        self.port_entry = self._styled_entry(port_col, self.port_var, width=10)
        self.port_entry.pack(fill=tk.X, ipady=6)

        # Nickname Field
        tk.Label(
            card,
            text="NICKNAME (2–20 CHARS)",
            font=(FONT_FAMILY, 8, "bold"),
            fg=COLORS["text_secondary"],
            bg=COLORS["bg_card"],
        ).pack(anchor="w", pady=(0, 4))
        self.nick_var = tk.StringVar()
        self.nick_entry = self._styled_entry(card, self.nick_var)
        self.nick_entry.pack(fill=tk.X, ipady=6, pady=(0, 12))
        self.nick_entry.focus_set()

        # Admin Toggle & Passcode Field
        self.is_admin_var = tk.BooleanVar(value=False)
        admin_chk = tk.Checkbutton(
            card,
            text="Connect with Administrator Privileges",
            variable=self.is_admin_var,
            command=self._toggle_admin_field,
            font=(FONT_FAMILY, 9),
            fg=COLORS["text_secondary"],
            bg=COLORS["bg_card"],
            activebackground=COLORS["bg_card"],
            activeforeground=COLORS["text_primary"],
            selectcolor=COLORS["bg_input"],
            cursor="hand2",
        )
        admin_chk.pack(anchor="w", pady=(0, 6))

        self.admin_box = tk.Frame(card, bg=COLORS["bg_card"])
        tk.Label(
            self.admin_box,
            text="ADMIN PASSCODE",
            font=(FONT_FAMILY, 8, "bold"),
            fg=COLORS["admin_color"],
            bg=COLORS["bg_card"],
        ).pack(anchor="w", pady=(0, 4))
        self.admin_key_var = tk.StringVar()
        self.admin_key_entry = self._styled_entry(self.admin_box, self.admin_key_var, show="*")
        self.admin_key_entry.pack(fill=tk.X, ipady=6, pady=(0, 8))

        # Status / Error Banner
        self.login_status_var = tk.StringVar(value="")
        self.login_status_lbl = tk.Label(
            card,
            textvariable=self.login_status_var,
            font=(FONT_FAMILY, 9),
            fg=COLORS["admin_color"],
            bg=COLORS["bg_card"],
            wraplength=340,
            justify=tk.LEFT,
        )
        self.login_status_lbl.pack(anchor="w", pady=(4, 10))

        # Connect Button
        self.connect_btn = tk.Button(
            card,
            text="Join Chat Room",
            command=self._attempt_connect,
            font=(FONT_FAMILY, 10, "bold"),
            fg="#ffffff",
            bg=COLORS["accent"],
            activebackground=COLORS["accent_hover"],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            cursor="hand2",
            pady=8,
        )
        self.connect_btn.pack(fill=tk.X)

        self.nick_entry.bind("<Return>", lambda _: self._attempt_connect())
        self.admin_key_entry.bind("<Return>", lambda _: self._attempt_connect())

    def _toggle_admin_field(self) -> None:
        if self.is_admin_var.get():
            self.admin_box.pack(fill=tk.X, before=self.login_status_lbl, pady=(0, 4))
            self.admin_key_entry.focus_set()
        else:
            self.admin_key_var.set("")
            self.admin_box.pack_forget()

    def _styled_entry(
        self, parent: tk.Widget, variable: tk.StringVar, show: str = "", width: int = 20
    ) -> tk.Entry:
        return tk.Entry(
            parent,
            textvariable=variable,
            show=show,
            width=width,
            font=(FONT_FAMILY, 10),
            fg=COLORS["text_primary"],
            bg=COLORS["bg_input"],
            insertbackground=COLORS["text_primary"],
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground="#202225",
            highlightcolor=COLORS["accent"],
        )

    def _attempt_connect(self) -> None:
        host = self.host_var.get().strip() or DEFAULT_HOST
        port_raw = self.port_var.get().strip()
        nick = self.nick_var.get().strip()
        admin_key = self.admin_key_var.get().strip() if self.is_admin_var.get() else ""

        if not port_raw.isdigit() or not (1 <= int(port_raw) <= 65535):
            self.login_status_var.set("Port must be a number between 1 and 65535.")
            return

        if not nick:
            self.login_status_var.set("Please enter a nickname before connecting.")
            return

        port = int(port_raw)
        self.connect_btn.config(state=tk.DISABLED, text="Connecting...")
        self.login_status_var.set("")

        threading.Thread(
            target=self._connect_worker,
            args=(host, port, nick, admin_key),
            daemon=True,
        ).start()

    def _connect_worker(self, host: str, port: int, nick: str, admin_key: str) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(6.0)
        try:
            sock.connect((host, port))
            sock.settimeout(None)
            stream = PacketStream(sock)
            stream.send("join", nick=nick, admin_key=admin_key)

            response = stream.receive()
            if not response:
                stream.close()
                self.ui_queue.put({"_ui": "login_fail", "reason": "Server closed the connection."})
                return

            if response.get("type") == "auth_error":
                stream.close()
                self.ui_queue.put(
                    {"_ui": "login_fail", "reason": response.get("reason", "Authentication failed.")}
                )
                return

            if response.get("type") != "welcome":
                stream.close()
                self.ui_queue.put({"_ui": "login_fail", "reason": "Unexpected handshake response."})
                return

            self.stream = stream
            self.host = host
            self.port = port
            self.nick = response.get("nick", nick)
            self.role = response.get("role", "user")
            self.connected.set()

            self.ui_queue.put({"_ui": "login_ok", "timestamp": response.get("timestamp", "")})
            self._receive_loop()

        except OSError as exc:
            try:
                sock.close()
            except OSError:
                pass
            self.ui_queue.put(
                {"_ui": "login_fail", "reason": f"Could not connect to {host}:{port} ({exc})."}
            )

    # ------------------------------------------------------------------
    # View 2: Main Chat Room Interface
    # ------------------------------------------------------------------
    def _build_chat_view(self) -> None:
        if self.login_frame is not None:
            self.login_frame.destroy()
            self.login_frame = None

        self.chat_frame = tk.Frame(self.root, bg=COLORS["bg_main"])
        self.chat_frame.pack(fill=tk.BOTH, expand=True)

        # 1. Top Navigation / Status Header
        header = tk.Frame(self.chat_frame, bg=COLORS["bg_card"], height=52, padx=16)
        header.pack(fill=tk.X, side=tk.TOP)
        header.pack_propagate(False)

        tk.Label(
            header,
            text="# general-room",
            font=(FONT_FAMILY, 12, "bold"),
            fg=COLORS["text_primary"],
            bg=COLORS["bg_card"],
        ).pack(side=tk.LEFT)

        tk.Label(
            header,
            text=f"  ●  {self.host}:{self.port}",
            font=(FONT_FAMILY, 9, "bold"),
            fg=COLORS["success"],
            bg=COLORS["bg_card"],
        ).pack(side=tk.LEFT, padx=(10, 0))

        disconnect_btn = tk.Button(
            header,
            text="Disconnect",
            command=self._manual_disconnect,
            font=(FONT_FAMILY, 9, "bold"),
            fg="#ffffff",
            bg=COLORS["danger"],
            activebackground=COLORS["danger_hover"],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=12,
            pady=4,
            cursor="hand2",
        )
        disconnect_btn.pack(side=tk.RIGHT, pady=10)

        role_badge = "ADMIN" if self.role == "admin" else "MEMBER"
        role_fg = COLORS["admin_color"] if self.role == "admin" else COLORS["self_color"]
        tk.Label(
            header,
            text=f"{self.nick} [{role_badge}]",
            font=(FONT_FAMILY, 9, "bold"),
            fg=role_fg,
            bg=COLORS["bg_card"],
        ).pack(side=tk.RIGHT, padx=(0, 14))

        # 2. Right Sidebar (Online Users & Moderation Actions)
        sidebar = tk.Frame(self.chat_frame, bg=COLORS["bg_dark"], width=230, padx=12, pady=12)
        sidebar.pack(fill=tk.Y, side=tk.RIGHT)
        sidebar.pack_propagate(False)

        self.users_header_var = tk.StringVar(value="ONLINE USERS — 0")
        tk.Label(
            sidebar,
            textvariable=self.users_header_var,
            font=(FONT_FAMILY, 8, "bold"),
            fg=COLORS["text_muted"],
            bg=COLORS["bg_dark"],
        ).pack(anchor="w", pady=(0, 8))

        self.user_listbox = tk.Listbox(
            sidebar,
            font=(FONT_FAMILY, 10),
            fg=COLORS["text_primary"],
            bg=COLORS["bg_card"],
            selectbackground=COLORS["accent"],
            selectforeground="#ffffff",
            highlightthickness=0,
            borderwidth=0,
            activestyle="none",
        )
        self.user_listbox.pack(fill=tk.BOTH, expand=True)
        self.user_listbox.bind("<Double-Button-1>", lambda _: self._prefill_dm())

        # Quick Action Buttons below User List
        dm_btn = tk.Button(
            sidebar,
            text="Whisper (DM) Selected",
            command=self._prefill_dm,
            font=(FONT_FAMILY, 9, "bold"),
            fg=COLORS["text_primary"],
            bg=COLORS["bg_hover"],
            activebackground=COLORS["accent"],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            pady=6,
            cursor="hand2",
        )
        dm_btn.pack(fill=tk.X, pady=(10, 0))

        if self.role == "admin":
            tk.Label(
                sidebar,
                text="ADMIN CONTROLS",
                font=(FONT_FAMILY, 8, "bold"),
                fg=COLORS["admin_color"],
                bg=COLORS["bg_dark"],
            ).pack(anchor="w", pady=(14, 6))

            admin_row = tk.Frame(sidebar, bg=COLORS["bg_dark"])
            admin_row.pack(fill=tk.X)

            tk.Button(
                admin_row,
                text="Kick",
                command=lambda: self._admin_action("kick"),
                font=(FONT_FAMILY, 9, "bold"),
                fg="#ffffff",
                bg="#b45309",
                activebackground="#92400e",
                activeforeground="#ffffff",
                relief=tk.FLAT,
                pady=5,
                cursor="hand2",
            ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

            tk.Button(
                admin_row,
                text="Ban",
                command=lambda: self._admin_action("ban"),
                font=(FONT_FAMILY, 9, "bold"),
                fg="#ffffff",
                bg=COLORS["danger"],
                activebackground=COLORS["danger_hover"],
                activeforeground="#ffffff",
                relief=tk.FLAT,
                pady=5,
                cursor="hand2",
            ).pack(side=tk.RIGHT, fill=tk.X, expand=True, padx=(4, 0))

        # 3. Bottom Message Composer
        composer = tk.Frame(self.chat_frame, bg=COLORS["bg_main"], padx=16, pady=12)
        composer.pack(fill=tk.X, side=tk.BOTTOM)

        tk.Label(
            composer,
            text="Tip: Double-click a user to DM • Slash commands: /help, /users, /dm <user> <msg>",
            font=(FONT_FAMILY, 8),
            fg=COLORS["text_muted"],
            bg=COLORS["bg_main"],
        ).pack(anchor="w", pady=(0, 6))

        input_row = tk.Frame(composer, bg=COLORS["bg_main"])
        input_row.pack(fill=tk.X)

        self.msg_var = tk.StringVar()
        self.msg_entry = tk.Entry(
            input_row,
            textvariable=self.msg_var,
            font=(FONT_FAMILY, 10),
            fg=COLORS["text_primary"],
            bg=COLORS["bg_input"],
            insertbackground=COLORS["text_primary"],
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground="#202225",
            highlightcolor=COLORS["accent"],
        )
        self.msg_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=8, padx=(0, 10))
        self.msg_entry.bind("<Return>", lambda _: self._send_message())
        self.msg_entry.focus_set()

        send_btn = tk.Button(
            input_row,
            text="Send",
            command=self._send_message,
            font=(FONT_FAMILY, 10, "bold"),
            fg="#ffffff",
            bg=COLORS["accent"],
            activebackground=COLORS["accent_hover"],
            activeforeground="#ffffff",
            relief=tk.FLAT,
            padx=20,
            pady=7,
            cursor="hand2",
        )
        send_btn.pack(side=tk.RIGHT)

        # 4. Center Scrollable Chat Feed
        feed_frame = tk.Frame(
            self.chat_frame,
            bg=COLORS["bg_card"],
            highlightbackground="#3f4147",
            highlightthickness=1,
        )
        feed_frame.pack(fill=tk.BOTH, expand=True, padx=16, pady=(12, 0))

        scrollbar = tk.Scrollbar(feed_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.chat_display = tk.Text(
            feed_frame,
            width=1,
            height=1,
            wrap=tk.WORD,
            state=tk.DISABLED,
            font=(FONT_FAMILY, 10),
            fg=COLORS["text_primary"],
            bg=COLORS["bg_card"],
            relief=tk.FLAT,
            padx=10,
            pady=10,
            spacing1=3,
            spacing3=3,
            yscrollcommand=scrollbar.set,
        )
        self.chat_display.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.chat_display.yview)

        # Text Formatting Tags
        self.chat_display.tag_config("timestamp", foreground=COLORS["text_muted"], font=(MONO_FONT, 9))
        self.chat_display.tag_config("system", foreground=COLORS["text_muted"], font=(FONT_FAMILY, 9, "italic"))
        self.chat_display.tag_config("error", foreground=COLORS["admin_color"], font=(FONT_FAMILY, 9, "bold"))
        self.chat_display.tag_config("self_nick", foreground=COLORS["self_color"], font=(FONT_FAMILY, 10, "bold"))
        self.chat_display.tag_config("other_nick", foreground=COLORS["other_color"], font=(FONT_FAMILY, 10, "bold"))
        self.chat_display.tag_config("admin_nick", foreground=COLORS["admin_color"], font=(FONT_FAMILY, 10, "bold"))
        self.chat_display.tag_config("dm_tag", foreground=COLORS["dm_color"], font=(FONT_FAMILY, 10, "bold"))
        self.chat_display.tag_config("body", foreground=COLORS["text_primary"], font=(FONT_FAMILY, 10))

    # ------------------------------------------------------------------
    # Message Rendering & User Actions
    # ------------------------------------------------------------------
    def _append_segments(self, segments: List[tuple]) -> None:
        if self.chat_frame is None:
            return
        self.chat_display.config(state=tk.NORMAL)
        for text, tag in segments:
            self.chat_display.insert(tk.END, text, tag)
        self.chat_display.insert(tk.END, "\n")
        self.chat_display.config(state=tk.DISABLED)
        self.chat_display.see(tk.END)

    def _send_message(self) -> None:
        text = self.msg_var.get().strip()
        if not text or not self.connected.is_set() or not self.stream:
            return

        self.msg_var.set("")
        try:
            self.stream.send("chat", text=text)
        except OSError:
            self._handle_disconnect_notice("Connection lost while sending message.")

    def _get_selected_user(self) -> Optional[str]:
        selection = self.user_listbox.curselection()
        if not selection:
            return None
        index = selection[0]
        if 0 <= index < len(self.online_users):
            return self.online_users[index]["nick"]
        return None

    def _prefill_dm(self) -> None:
        target = self._get_selected_user()
        if not target:
            messagebox.showinfo("Direct Message", "Select an online user from the sidebar first.")
            return
        if target.lower() == self.nick.lower():
            messagebox.showinfo("Direct Message", "You cannot send a direct message to yourself.")
            return

        self.msg_var.set(f"/dm {target} ")
        self.msg_entry.focus_set()
        self.msg_entry.icursor(tk.END)

    def _admin_action(self, action: str) -> None:
        target = self._get_selected_user()
        if not target:
            messagebox.showinfo("Admin Action", f"Select a user from the sidebar to {action}.")
            return
        if target.lower() == self.nick.lower():
            messagebox.showwarning("Admin Action", f"You cannot {action} yourself.")
            return

        reason = simpledialog.askstring(
            f"{action.capitalize()} User",
            f"Enter optional reason to {action} '{target}':",
            parent=self.root,
        )
        if reason is None:
            return

        if self.stream and self.connected.is_set():
            try:
                self.stream.send(action, target=target, reason=reason.strip() or f"{action.capitalize()}ed by admin.")
            except OSError:
                self._handle_disconnect_notice("Connection lost.")

    # ------------------------------------------------------------------
    # Background Receiver & Main-Thread Queue Polling
    # ------------------------------------------------------------------
    def _receive_loop(self) -> None:
        assert self.stream is not None
        try:
            while self.connected.is_set():
                packet = self.stream.receive()
                if packet is None:
                    self.ui_queue.put({"_ui": "disconnected", "reason": "Server closed the connection."})
                    break
                self.ui_queue.put(packet)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            if self.connected.is_set():
                self.ui_queue.put({"_ui": "disconnected", "reason": f"Connection interrupted ({exc})."})

    def _poll_queue(self) -> None:
        try:
            while True:
                item = self.ui_queue.get_nowait()
                self._process_ui_event(item)
        except queue.Empty:
            pass
        finally:
            self.root.after(40, self._poll_queue)

    def _process_ui_event(self, pkt: Dict[str, Any]) -> None:
        ui_event = pkt.get("_ui")
        if ui_event == "login_fail":
            self.connect_btn.config(state=tk.NORMAL, text="Join Chat Room")
            self.login_status_var.set(pkt.get("reason", "Connection failed."))
            return

        if ui_event == "login_ok":
            self._build_chat_view()
            ts = pkt.get("timestamp") or datetime.now().strftime("%H:%M:%S")
            self._append_segments(
                [
                    (f"[{ts}] ", "timestamp"),
                    (f"Connected as {self.nick} ({self.role.upper()}). Type /help for commands.", "system"),
                ]
            )
            return

        if ui_event == "disconnected":
            self._handle_disconnect_notice(pkt.get("reason", "Disconnected from server."))
            return

        pkt_type = pkt.get("type")
        ts = pkt.get("timestamp", "")

        if pkt_type == "chat":
            sender = pkt.get("sender", "Unknown")
            sender_role = pkt.get("role", "user")
            text = pkt.get("text", "")

            if sender.lower() == self.nick.lower():
                nick_tag = "self_nick"
            elif sender_role == "admin":
                nick_tag = "admin_nick"
            else:
                nick_tag = "other_nick"

            badge = " [ADMIN]" if sender_role == "admin" else ""
            self._append_segments(
                [
                    (f"[{ts}] ", "timestamp"),
                    (f"{sender}{badge}: ", nick_tag),
                    (text, "body"),
                ]
            )

        elif pkt_type == "dm":
            sender = pkt.get("sender", "")
            target = pkt.get("target", "")
            text = pkt.get("text", "")
            direction = f"to {target}" if sender.lower() == self.nick.lower() else f"from {sender}"
            self._append_segments(
                [
                    (f"[{ts}] ", "timestamp"),
                    (f"[DM {direction}] ", "dm_tag"),
                    (text, "body"),
                ]
            )

        elif pkt_type == "system":
            self._append_segments([(f"[{ts}] ", "timestamp"), (pkt.get("text", ""), "system")])

        elif pkt_type == "error":
            self._append_segments([(f"[{ts}] [!] ", "error"), (pkt.get("text", ""), "error")])

        elif pkt_type == "user_list":
            self.online_users = pkt.get("users", [])
            self.users_header_var.set(f"ONLINE USERS — {len(self.online_users)}")
            self.user_listbox.delete(0, tk.END)
            for user in self.online_users:
                prefix = "★ " if user.get("role") == "admin" else "• "
                suffix = " (you)" if user.get("nick", "").lower() == self.nick.lower() else ""
                self.user_listbox.insert(tk.END, f"{prefix}{user.get('nick')}{suffix}")

        elif pkt_type in ("kicked", "banned"):
            by = pkt.get("by", "Admin")
            reason = pkt.get("reason", "No reason provided.")
            title = "Kicked from Server" if pkt_type == "kicked" else "Banned from Server"
            self._disconnect_socket()
            messagebox.showwarning(title, f"Action by {by}:\n{reason}")
            self._build_login_view()

    def _handle_disconnect_notice(self, reason: str) -> None:
        if not self.connected.is_set():
            return
        self._disconnect_socket()
        messagebox.showinfo("Disconnected", reason)
        self._build_login_view()

    def _manual_disconnect(self) -> None:
        self._disconnect_socket()
        self._build_login_view()

    def _disconnect_socket(self) -> None:
        self.connected.clear()
        if self.stream:
            self.stream.close()
            self.stream = None

    def _on_close(self) -> None:
        self._disconnect_socket()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = ChatClientApp(root)
    root.mainloop()