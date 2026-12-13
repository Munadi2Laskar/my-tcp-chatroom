# Multi-Threaded TCP Chat Room

A full-featured, multi-client TCP chat room built in Python using raw BSD-style sockets (`AF_INET`, `SOCK_STREAM`), a custom newline-delimited JSON framing protocol, and a modern dark-mode desktop GUI (`tkinter`). Zero external third-party packages are required.

## Key Features

- **Custom JSON Framing Protocol (`protocol.py`):** Solves TCP stream-boundary merging and splitting by wrapping every payload in a newline-delimited UTF-8 JSON packet (`PacketStream`).
- **Thread-Safe Multi-Client Server (`server.py`):** Spawns a dedicated daemon worker thread per connected client and protects shared client/ban registries with `threading.Lock()`.
- **Dark-Mode Desktop Client (`client_gui.py`):** Decouples background socket reads from UI rendering using a thread-safe `queue.Queue` polled by Tkinter's main event loop.
- **Role-Based Access & Moderation:** Supports optional administrator authentication (`admin123` by default, configurable via `CHAT_ADMIN_KEY`), live `/kick`, persistent `/ban` (`bans.json`), and `/unban` enforcement on the server side.
- **Public & Private Messaging:** Real-time room broadcasts, live online user sidebar with role badges, double-click Direct Messages (`/dm`), and slash commands (`/help`, `/users`, `/dm`, `/kick`, `/ban`, `/unban`).
- **One-Click Windows Demo Launcher (`launch_demo.bat`):** Boots the server console and launches two client GUI windows simultaneously.

## Project Structure

```text
my-tcp-chatroom/
├── protocol.py       # Newline-delimited JSON packet framing (PacketStream)
├── server.py         # Multi-threaded TCP server, routing, and admin moderation
├── client_gui.py     # Dark-mode Tkinter GUI client with thread-safe event queue
├── launch_demo.bat   # One-click Windows launcher (1 server + 2 clients)
├── .gitignore        # Excludes __pycache__ and runtime bans.json
└── README.md         # Project documentation