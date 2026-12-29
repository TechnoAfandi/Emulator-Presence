import ctypes
import json
import struct
import unittest
from ctypes import wintypes

from presence.rpc import DiscordIPC, RPCError


def frame(opcode, value):
    body = value if isinstance(value, bytes) else json.dumps(value).encode("utf-8")
    return struct.pack("<II", opcode, len(body)) + body


class FakeKernel:
    def __init__(self):
        self.pending = bytearray()
        self.written = []
        self.closed = []
        self.fragment = 65536
        self.handshake_error = False

    def CreateFileW(self, path, access, sharing, security, disposition, flags, template):
        return 123 if path.endswith("3") else ctypes.c_void_p(-1).value

    def PeekNamedPipe(self, handle, buffer, size, read, available, left):
        ctypes.cast(available, ctypes.POINTER(wintypes.DWORD))[0] = min(self.fragment, len(self.pending))
        return 1

    def ReadFile(self, handle, buffer, size, read, overlapped):
        count = min(size, len(self.pending))
        ctypes.memmove(buffer, bytes(self.pending[:count]), count)
        del self.pending[:count]
        ctypes.cast(read, ctypes.POINTER(wintypes.DWORD))[0] = count
        return 1

    def WriteFile(self, handle, buffer, size, written, overlapped):
        packet = ctypes.string_at(buffer, size)
        opcode, length = struct.unpack_from("<II", packet)
        body = packet[8:]
        self.written.append((opcode, body))
        ctypes.cast(written, ctypes.POINTER(wintypes.DWORD))[0] = size
        if opcode == 0:
            self.pending.extend(frame(2, {"message": "Invalid Client ID"}) if self.handshake_error else frame(1, {"evt": "READY", "data": {}}))
        elif opcode == 1:
            message = json.loads(body)
            self.pending.extend(frame(1, {"nonce": message["nonce"], "data": message["args"]["activity"]}))
        return 1

    def CloseHandle(self, handle):
        self.closed.append(handle)


class RPCTests(unittest.TestCase):
    def setUp(self):
        self.rpc = DiscordIPC()
        self.rpc.kernel = FakeKernel()
        self.rpc.handle = 123
        self.rpc.application_id = "123456789012345678"

    def test_unicode_activity_and_clear_roundtrip(self):
        result = self.rpc.set_activity({"name": "Kyty", "details": "日本語 — ASTRO BOT"})
        self.assertEqual(result["details"], "日本語 — ASTRO BOT")
        self.rpc.set_activity(None)
        payload = json.loads(self.rpc.kernel.written[-1][1])
        self.assertEqual(payload["cmd"], "SET_ACTIVITY")
        self.assertIsNone(payload["args"]["activity"])
        self.assertIsInstance(payload["args"]["pid"], int)

    def test_handshake_finds_discord_pipe_and_waits_for_ready(self):
        self.rpc.close()
        self.rpc.connect("123456789012345678")
        self.assertTrue(self.rpc.connected)
        self.assertEqual(self.rpc.application_id, "123456789012345678")
        self.assertEqual(json.loads(self.rpc.kernel.written[-1][1]), {"v": 1, "client_id": "123456789012345678"})

    def test_handshake_error_closes_handle(self):
        self.rpc.kernel.handshake_error = True
        with self.assertRaisesRegex(RPCError, "Invalid Client ID"):
            self.rpc.connect("123456789012345678")
        self.assertFalse(self.rpc.connected)

    def test_no_discord_pipe_reports_retryable_error(self):
        self.rpc.kernel.CreateFileW = lambda *_: ctypes.c_void_p(-1).value
        with self.assertRaisesRegex(RPCError, "Discord desktop is unavailable"):
            self.rpc.connect("123456789012345678")
        self.assertFalse(self.rpc.connected)

    def test_fragmented_frames_and_ping(self):
        kernel = self.rpc.kernel
        kernel.fragment = 3
        kernel.pending.extend(frame(3, b"heartbeat") + frame(1, {"evt": "READY"}))
        self.assertEqual(self.rpc._receive(), [{"evt": "READY"}])
        self.assertEqual(kernel.written[-1], (4, b"heartbeat"))

    def test_partial_frame_is_retained(self):
        packet = frame(1, {"evt": "READY"})
        self.rpc.kernel.pending.extend(packet[:10])
        self.assertEqual(self.rpc._receive(), [])
        self.rpc.kernel.pending.extend(packet[10:])
        self.assertEqual(self.rpc._receive(), [{"evt": "READY"}])

    def test_closed_connection_and_errors(self):
        self.rpc.kernel.pending.extend(frame(2, {"message": "Invalid Client ID"}))
        with self.assertRaisesRegex(RPCError, "Invalid Client ID"):
            self.rpc.poll()
        with self.assertRaisesRegex(RPCError, "code 4000"):
            self.rpc._check_error({"evt": "ERROR", "data": {"code": 4000, "message": "Bad input"}})

    def test_close_resets_session(self):
        kernel = self.rpc.kernel
        self.rpc.buffer.extend(b"unfinished")
        self.rpc.close()
        self.assertFalse(self.rpc.connected)
        self.assertEqual(self.rpc.application_id, "")
        self.assertFalse(self.rpc.buffer)
        self.assertEqual(kernel.closed, [123])

    def test_oversized_frame_is_rejected(self):
        self.rpc.kernel.pending.extend(struct.pack("<II", 1, 2 * 1024 * 1024))
        with self.assertRaisesRegex(RPCError, "oversized"):
            self.rpc.poll()


if __name__ == "__main__":
    unittest.main()
