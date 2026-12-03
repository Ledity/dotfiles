#!/usr/bin/env python3
"""Прокси для JetBrains kotlin-lsp: убирает пустой textEdit в дополнениях."""
import json
import subprocess
import sys
import threading

SERVER = ["intellij-server", "--stdio"]
lock = threading.Lock()
completion_ids = set()


def frame(body: bytes) -> bytes:
    return b"Content-Length: %d\r\n\r\n%s" % (len(body), body)


def read_msg(stream):
    line = stream.readline()
    if not line:
        return None
    headers = {}
    while line and line.strip():
        try:
            k, v = line.decode("ascii", "replace").split(":", 1)
            headers[k.strip().lower()] = v.strip()
        except ValueError:
            pass
        line = stream.readline()
    try:
        n = int(headers.get("content-length", 0))
    except ValueError:
        return None
    return stream.read(n)


def clean_items(items):
    for item in items:
        te = item.get("textEdit")
        if isinstance(te, dict) and te.get("newText", "") == "":
            del item["textEdit"]  # Helix откатится на insertText/label
    return items


def patch(raw: bytes, req_id) -> bytes:
    try:
        msg = json.loads(raw)
    except Exception:
        return raw
    result = msg.get("result")
    if msg.get("id") != req_id or msg.get("method") is not None:
        return raw
    if isinstance(result, list):
        result = clean_items(result)
    elif isinstance(result, dict) and isinstance(result.get("items"), list):
        result["items"] = clean_items(result["items"])
    msg["result"] = result
    return json.dumps(msg).encode()


def client_to_server(proc):
    while True:
        raw = read_msg(sys.stdin.buffer)
        if raw is None:
            break
        try:
            msg = json.loads(raw)
            if msg.get("method") == "textDocument/completion":
                with lock:
                    completion_ids.add(msg.get("id"))
            raw = json.dumps(msg).encode()
        except Exception:
            pass
        proc.stdin.write(frame(raw))
        proc.stdin.flush()


def server_to_client(proc):
    while True:
        raw = read_msg(proc.stdout)
        if raw is None:
            break
        try:
            msg = json.loads(raw)
            with lock:
                req_id = msg["id"] if msg["id"] in completion_ids else None
        except Exception:
            req_id = None
        if req_id is not None:
            raw = patch(raw, req_id)
            with lock:
                completion_ids.discard(req_id)
        sys.stdout.buffer.write(frame(raw))
        sys.stdout.buffer.flush()


def main():
    proc = subprocess.Popen(SERVER, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    t = threading.Thread(target=client_to_server, args=(proc,), daemon=True)
    t.start()
    server_to_client(proc)


if __name__ == "__main__":
    main()
