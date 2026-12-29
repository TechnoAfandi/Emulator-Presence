"""Discord's documented IPC protocol. Only HANDSHAKE and SET_ACTIVITY are used.

https://docs.discord.com/developers/topics/rpc
No user tokens, bot login, OAuth scopes, or network server are needed.
"""
from __future__ import annotations

import ctypes
import json
import os
import struct
import time
from ctypes import wintypes
from uuid import uuid4


class RPCError(Exception):
    pass


class DiscordIPC:
    def __init__(self):
        self.handle = None
        self.application_id = ""
        self.buffer = bytearray()
        self.kernel = None
        self.application_name = ""

    @property
    def connected(self) -> bool:
        return self.handle is not None

    def _initialize(self):
        if os.name != "nt":
            raise RPCError("This build uses Windows Discord IPC. Run it on Windows.")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                      wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.PeekNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        kernel.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                   ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        kernel.WriteFile.argtypes = kernel.ReadFile.argtypes
        self.kernel = kernel

    def connect(self, application_id: str):
        self.close()
        if self.kernel is None:
            self._initialize()
        invalid = ctypes.c_void_p(-1).value
        for index in range(10):
            handle = self.kernel.CreateFileW(r"\\?\pipe\discord-ipc-" + str(index),
                                             0xC0000000, 0, None, 3, 0, None)
            if handle not in (None, invalid):
                self.handle = handle
                break
        if not self.connected:
            raise RPCError("Discord desktop is unavailable. Open Discord and sign in; retrying automatically.")
        try:
            self._send(0, {"v": 1, "client_id": application_id})
            reply = self._wait(lambda message: message.get("evt") in ("READY", "ERROR"))
            self._check_error(reply)
            self.application_id = application_id
        except Exception:
            self.close()
            raise

    def _send(self, opcode: int, payload):
        if not self.connected:
            raise RPCError("Discord connection is closed.")
        body = payload if isinstance(payload, bytes) else json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        packet = struct.pack("<II", opcode, len(body)) + body
        buffer = ctypes.create_string_buffer(packet)
        written = wintypes.DWORD()
        if not self.kernel.WriteFile(self.handle, buffer, len(packet), ctypes.byref(written), None) or written.value != len(packet):
            raise RPCError("Discord disconnected. Reconnecting automatically.")

    @staticmethod
    def _check_error(message):
        if message.get("evt") == "ERROR":
            data = message.get("data") or {}
            raise RPCError(f"Discord: {data.get('message', 'RPC request rejected')} (code {data.get('code', '?')}). Check your Application ID and assets.")

    def _receive(self) -> list[dict]:
        if not self.connected:
            return []
        while True:
            available = wintypes.DWORD()
            if not self.kernel.PeekNamedPipe(self.handle, None, 0, None, ctypes.byref(available), None):
                raise RPCError("Discord disconnected. Reconnecting automatically.")
            if not available.value:
                break
            size = min(available.value, 65536)
            buffer = ctypes.create_string_buffer(size)
            read = wintypes.DWORD()
            if not self.kernel.ReadFile(self.handle, buffer, size, ctypes.byref(read), None) or not read.value:
                raise RPCError("Discord pipe closed.")
            self.buffer.extend(buffer.raw[:read.value])
        messages = []
        while len(self.buffer) >= 8:
            opcode, length = struct.unpack_from("<II", self.buffer)
            if length > 1024 * 1024:
                raise RPCError("Discord sent an oversized IPC frame.")
            if len(self.buffer) < length + 8:
                break
            body = bytes(self.buffer[8:8 + length])
            del self.buffer[:8 + length]
            if opcode == 3:
                self._send(4, body)
            elif opcode == 2:
                message = json.loads(body) if body else {}
                raise RPCError(f"Discord closed the connection: {message.get('message', 'check your Application ID')}.")
            elif opcode == 1:
                messages.append(json.loads(body))
        return messages

    def _wait(self, predicate, timeout=4.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for message in self._receive():
                self._check_error(message)
                if predicate(message):
                    return message
            time.sleep(0.025)
        raise RPCError("Discord did not respond in time. Retrying automatically.")

    def poll(self):
        for message in self._receive():
            self._check_error(message)

    def set_activity(self, activity: dict | None):
        nonce = uuid4().hex
        self._send(1, {"cmd": "SET_ACTIVITY", "args": {"pid": os.getpid(), "activity": activity}, "nonce": nonce})
        reply = self._wait(lambda message: message.get("nonce") == nonce)
        data = reply.get("data") or {}
        self.application_name = data.get("name", "")
        return data

    def close(self):
        if self.handle is not None:
            self.kernel.CloseHandle(self.handle)
        self.handle = None
        self.application_id = ""
        self.application_name = ""
        self.buffer.clear()
