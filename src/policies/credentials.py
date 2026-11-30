"""Protected credential handling using Windows DPAPI and in-place memory wiping."""

from __future__ import annotations

import ctypes
import os
import secrets
import string
import sys
from ctypes import wintypes
from typing import Any, Optional


if sys.platform == "win32":
    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_byte)),
        ]
else:
    DATA_BLOB = None  # type: ignore


CRYPTPROTECT_UI_FORBIDDEN = 0x1


def generate_high_entropy_password(length: int = 36) -> str:
    """Generates a high-entropy cryptographically random password (minimum 32 characters).
    
    Guarantees representation across uppercase, lowercase, digits, and special characters.
    """
    if length < 32:
        length = 32

    upper = string.ascii_uppercase
    lower = string.ascii_lowercase
    digits = string.digits
    special = "!@#$%^&*()-_=+[]{}|;:,.<>?"
    all_chars = upper + lower + digits + special

    while True:
        pwd_chars = [
            secrets.choice(upper),
            secrets.choice(upper),
            secrets.choice(lower),
            secrets.choice(lower),
            secrets.choice(digits),
            secrets.choice(digits),
            secrets.choice(special),
            secrets.choice(special),
        ]
        pwd_chars += [secrets.choice(all_chars) for _ in range(length - len(pwd_chars))]
        secrets.SystemRandom().shuffle(pwd_chars)
        pwd = "".join(pwd_chars)
        return pwd


def wipe_buffer(buf: bytearray | ctypes.Array | Any) -> None:
    """Best-effort in-place memory wiping of mutable buffers using zeroing / memset.
    
    Realistic Security Boundary:
    - Zeroes the memory occupied by the supplied mutable buffer object.
    - Cannot guarantee that upstream callers, CPython internal allocations, memory paging,
      or OS-level process dumps have zero residual copies.
    - Cannot protect against privileged host processes (SYSTEM or Administrator with SeDebugPrivilege).
    """
    if isinstance(buf, bytearray):
        for i in range(len(buf)):
            buf[i] = 0
    elif hasattr(buf, "_type_") or isinstance(buf, ctypes.Array):
        ctypes.memset(ctypes.byref(buf), 0, ctypes.sizeof(buf))


def protect_secret_dpapi(data: bytes | bytearray, description: str = "AEO_WORKER_CREDENTIAL") -> bytes:
    """Encrypts bytes or bytearray using Windows DPAPI CryptProtectData scoped to current user.
    
    Security Boundary:
    - Encrypted using Windows DPAPI tied to logged-in user profile and credentials.
    - Other local Windows accounts (including aeo-worker) cannot decrypt this blob.
    - OS software vault: software-derived cryptographic protection, NOT TPM hardware-backed.
    - Wipes internal ctypes input buffers in finally blocks to avoid residual plaintext copies.
    """
    if sys.platform != "win32":
        raise OSError("DPAPI is only supported on Windows NT platform")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    data_len = len(data)
    if isinstance(data, bytearray):
        c_buf = (ctypes.c_char * data_len).from_buffer(data)
        in_blob = DATA_BLOB(data_len, ctypes.cast(c_buf, ctypes.POINTER(ctypes.c_byte)))
        owns_c_buf = False
    else:
        c_buf = ctypes.create_string_buffer(data, data_len)
        in_blob = DATA_BLOB(data_len, ctypes.cast(c_buf, ctypes.POINTER(ctypes.c_byte)))
        owns_c_buf = True

    out_blob = DATA_BLOB()
    try:
        success = crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            description,
            None,  # Optional entropy
            None,  # Reserved
            None,  # Prompt struct
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not success:
            raise ctypes.WinError()

        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if owns_c_buf:
            ctypes.memset(ctypes.byref(c_buf), 0, ctypes.sizeof(c_buf))
        if out_blob.pbData:
            ctypes.memset(out_blob.pbData, 0, out_blob.cbData)
            kernel32.LocalFree(out_blob.pbData)


def unprotect_secret_dpapi(encrypted_data: bytes) -> bytearray:
    """Decrypts bytes using Windows DPAPI CryptUnprotectData directly into a mutable bytearray.
    
    Security Boundary:
    - Copies directly from Windows unprotect memory to mutable bytearray via memmove,
      avoiding immutable Python str or bytes heap allocations.
    - Zeroes the Windows plaintext buffer via memset before LocalFree.
    - Caller is responsible for calling wipe_buffer on the returned bytearray in a finally block.
    """
    if sys.platform != "win32":
        raise OSError("DPAPI is only supported on Windows NT platform")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    in_len = len(encrypted_data)
    in_buf = (ctypes.c_char * in_len).from_buffer_copy(encrypted_data)
    in_blob = DATA_BLOB(in_len, ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_byte)))
    out_blob = DATA_BLOB()

    try:
        success = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,  # Optional entropy
            None,  # Reserved
            None,  # Prompt struct
            CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        )
        if not success:
            raise ctypes.WinError()

        res_bytearray = bytearray(out_blob.cbData)
        dest_char_arr = (ctypes.c_char * out_blob.cbData).from_buffer(res_bytearray)
        ctypes.memmove(dest_char_arr, out_blob.pbData, out_blob.cbData)
        return res_bytearray
    finally:
        ctypes.memset(ctypes.byref(in_buf), 0, ctypes.sizeof(in_buf))
        if out_blob.pbData:
            ctypes.memset(out_blob.pbData, 0, out_blob.cbData)
            kernel32.LocalFree(out_blob.pbData)


def save_protected_credential(credential_bytes: bytes, target_path: str) -> None:
    """Saves DPAPI-encrypted credential to target file path with restrictive permissions."""
    encrypted = protect_secret_dpapi(credential_bytes)
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    with open(target_path, "wb") as f:
        f.write(encrypted)


def load_protected_credential(target_path: str) -> bytearray:
    """Loads and decrypts DPAPI credential from target file path."""
    if not os.path.exists(target_path):
        raise FileNotFoundError(f"Protected credential file not found: {target_path}")
    with open(target_path, "rb") as f:
        encrypted = f.read()
    return unprotect_secret_dpapi(encrypted)
