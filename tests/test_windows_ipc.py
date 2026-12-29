"""Exercise the real Windows named-pipe transport against a local test server.

This server uses a private random pipe name and never touches Discord.
"""
import ctypes
import json
import os
import struct
import threading
import unittest
from ctypes import wintypes
from uuid import uuid4

from presence.rpc import DiscordIPC


@unittest.skipUnless(os.name == "nt", "Windows named-pipe integration")
class WindowsIPCTests(unittest.TestCase):
    def test_native_handshake_update_ping_and_clear(self):
        client = DiscordIPC()
        client._initialize()
        kernel = client.kernel
        kernel.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                           wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                           wintypes.DWORD, ctypes.c_void_p]
        kernel.CreateNamedPipeW.restype = wintypes.HANDLE
        kernel.ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        pipe_name = r"\\?\pipe\emulator-presence-test-" + uuid4().hex
        server_handle = kernel.CreateNamedPipeW(pipe_name, 3, 0, 1, 4096, 4096, 1000, None)
        self.assertNotEqual(server_handle, ctypes.c_void_p(-1).value)
        observations, errors = [], []

        class RedirectKernel:
            def __getattr__(self, name):
                return getattr(kernel, name)

            def CreateFileW(self, path, *args):
                return kernel.CreateFileW(pipe_name, *args)

        client.kernel = RedirectKernel()

        def read_exact(size):
            result = bytearray()
            while len(result) < size:
                buffer = ctypes.create_string_buffer(size - len(result))
                count = wintypes.DWORD()
                if not kernel.ReadFile(server_handle, buffer, len(buffer), ctypes.byref(count), None) or not count.value:
                    raise RuntimeError("Test client disconnected")
                result.extend(buffer.raw[:count.value])
            return bytes(result)

        def read_packet():
            opcode, length = struct.unpack("<II", read_exact(8))
            return opcode, read_exact(length)

        def send_packet(opcode, value):
            body = value if isinstance(value, bytes) else json.dumps(value).encode("utf-8")
            packet = struct.pack("<II", opcode, len(body)) + body
            for chunk in (packet[:3], packet[3:]):
                buffer = ctypes.create_string_buffer(chunk)
                count = wintypes.DWORD()
                if not kernel.WriteFile(server_handle, buffer, len(chunk), ctypes.byref(count), None):
                    raise RuntimeError("Test server write failed")

        def serve():
            try:
                if not kernel.ConnectNamedPipe(server_handle, None) and ctypes.get_last_error() != 535:
                    raise ctypes.WinError(ctypes.get_last_error())
                opcode, body = read_packet()
                observations.append((opcode, json.loads(body)))
                send_packet(1, {"evt": "READY", "data": {}})
                for index in range(2):
                    opcode, body = read_packet()
                    message = json.loads(body)
                    observations.append((opcode, message))
                    if index == 0:
                        send_packet(3, b"test-heartbeat")
                        observations.append(read_packet())
                    send_packet(1, {"nonce": message["nonce"], "data": message["args"]["activity"]})
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            client.connect("123456789012345678")
            activity = {"name": "Kyty", "details": "ASTRO BOT", "state": "Playing on Kyty"}
            self.assertEqual(client.set_activity(activity), activity)
            client.set_activity(None)
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(observations[0], (0, {"v": 1, "client_id": "123456789012345678"}))
            self.assertEqual(observations[1][1]["args"]["activity"], activity)
            self.assertEqual(observations[2], (4, b"test-heartbeat"))
            self.assertIsNone(observations[3][1]["args"]["activity"])
        finally:
            client.close()
            kernel.CloseHandle(server_handle)
