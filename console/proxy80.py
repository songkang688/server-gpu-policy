#!/usr/bin/env python3
import os
import socket
import threading

DEST = ("127.0.0.1", int(os.environ.get("GPU_CONSOLE_UPSTREAM", "8787")))
PORTS = tuple(int(x) for x in os.environ.get("GPU_CONSOLE_PROXY_PORTS", "80").split(",") if x.strip())


def pipe(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            src.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            dst.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        src.close()
        dst.close()


def handle(client, _addr):
    try:
        upstream = socket.create_connection(DEST, timeout=5)
    except OSError:
        client.close()
        return
    threading.Thread(target=pipe, args=(client, upstream), daemon=True).start()
    pipe(upstream, client)


def listen(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", port))
    sock.listen(128)
    print(f"proxy 0.0.0.0:{port} -> {DEST[0]}:{DEST[1]}", flush=True)
    while True:
        client, addr = sock.accept()
        threading.Thread(target=handle, args=(client, addr), daemon=True).start()


if __name__ == "__main__":
    threads = []
    for port in PORTS:
        t = threading.Thread(target=listen, args=(port,), daemon=True)
        t.start()
        threads.append(t)
    threading.Event().wait()
