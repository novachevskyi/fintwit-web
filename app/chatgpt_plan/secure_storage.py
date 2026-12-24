"""Keep OAuth tokens encrypted for this Windows account using Windows DPAPI."""

import base64
import ctypes
import json
import os
from ctypes import wintypes


def _dpapi(raw, decrypt=False):
    class Blob(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.DWORD),
            ("data", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    buffer = ctypes.create_string_buffer(raw)
    incoming = Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    outgoing = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if decrypt:
        fn = crypt.CryptUnprotectData
        second = None
    else:
        fn = crypt.CryptProtectData
        second = "ChatGPT plan credentials"
    fn.argtypes = [
        ctypes.POINTER(Blob),
        ctypes.c_void_p if decrypt else wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    fn.restype = wintypes.BOOL
    if not fn(
        ctypes.byref(incoming), second, None, None, None, 1, ctypes.byref(outgoing)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(outgoing.data, outgoing.length)
    finally:
        kernel.LocalFree(ctypes.cast(outgoing.data, ctypes.c_void_p))


def protect(data):
    if os.name != "nt":
        return data
    raw = json.dumps(data).encode("utf-8")
    return {
        "protection": "windows-dpapi",
        "payload": base64.b64encode(_dpapi(raw)).decode(),
    }


def unprotect(data):
    if not isinstance(data, dict):
        return {}
    if data.get("protection") == "windows-dpapi":
        if os.name != "nt":
            raise OSError("These credentials belong to their Windows account.")
        return json.loads(_dpapi(base64.b64decode(data["payload"]), decrypt=True))
    return data
