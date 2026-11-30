"""Operational Local Loopback IPC Transport (Stage 0.6.23).

Implements bidirectional streaming over local TCP loopback (strictly 127.0.0.1)
with standard 24-byte wire framing, partial-frame buffering, multi-frame reads,
read/write timeouts, and clean connection teardown.

SECURITY & ISOLATION NOTE:
- Binds exclusively to 127.0.0.1 (never 0.0.0.0); externally unreachable.
- Loopback TCP provides process separation (distinct OS PIDs), NOT security isolation
  against malicious processes running under the same interactive user account.
"""

from __future__ import annotations

import errno
import socket
import struct
import time
from typing import Optional, Tuple

from src.bridge.protocol import (
    HEADER_SIZE,
    MAX_PAYLOAD_SIZE,
    BridgeFrame,
    BridgeProtocolError,
    MalformedFrameError,
    PayloadLengthExceededError,
    decode_frame,
    encode_frame,
)


class TransportError(Exception):
    """Base exception for IPC transport errors."""


class TransportClosedError(TransportError):
    """Raised when transport connection is closed by peer or broken."""


class TransportTimeoutError(TransportError):
    """Raised when an operation times out."""


class FrameTransport:
    """Manages full-duplex wire framing over a connected stream socket."""

    def __init__(self, sock: socket.socket, buffer_size: int = 65536):
        self.sock = sock
        self.buffer_size = buffer_size
        self._rx_buffer = bytearray()
        self.is_closed = False
        # Enable TCP_NODELAY for low latency IPC
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def send_frame(self, frame: BridgeFrame, timeout: Optional[float] = None) -> None:
        """Encodes and transmits a single BridgeFrame across the transport."""
        if self.is_closed:
            raise TransportClosedError("Cannot send on closed transport")

        wire_bytes = encode_frame(frame)
        if timeout is not None:
            self.sock.settimeout(timeout)

        try:
            self.sock.sendall(wire_bytes)
        except (socket.timeout, TimeoutError) as e:
            raise TransportTimeoutError(f"Send frame timed out after {timeout}s") from e
        except OSError as e:
            self.close()
            raise TransportClosedError(f"Socket send failed: {e}") from e

    def receive_frame(self, timeout: Optional[float] = 10.0) -> BridgeFrame:
        """Receives and reconstructs a single complete BridgeFrame from the transport stream.

        Handles:
          - Partial frame buffering across multiple chunks.
          - Multiple concatenated frames arriving in a single socket read.
          - Payload length checking and Castagnoli CRC-32C validation.
        """
        if self.is_closed:
            raise TransportClosedError("Cannot receive on closed transport")

        start_time = time.monotonic()

        while True:
            # 1. Check if we already have a complete frame in buffer
            if len(self._rx_buffer) >= HEADER_SIZE:
                # Extract payload length from bytes 16..20 (big-endian uint32)
                payload_len = struct.unpack(">I", self._rx_buffer[16:20])[0]
                if payload_len > MAX_PAYLOAD_SIZE:
                    self.close()
                    raise PayloadLengthExceededError(
                        f"Frame payload length {payload_len} exceeds max {MAX_PAYLOAD_SIZE}"
                    )

                expected_total = HEADER_SIZE + payload_len
                if len(self._rx_buffer) >= expected_total:
                    # We have a complete frame
                    raw_frame = bytes(self._rx_buffer[:expected_total])
                    del self._rx_buffer[:expected_total]
                    return decode_frame(raw_frame)

            # 2. Need more data from socket
            if timeout is not None:
                elapsed = time.monotonic() - start_time
                remaining = timeout - elapsed
                if remaining <= 0:
                    raise TransportTimeoutError(f"Receive frame timed out after {timeout}s")
                self.sock.settimeout(remaining)
            else:
                self.sock.settimeout(None)

            try:
                chunk = self.sock.recv(self.buffer_size)
            except (socket.timeout, TimeoutError) as e:
                raise TransportTimeoutError(f"Receive frame timed out after {timeout}s") from e
            except OSError as e:
                self.close()
                raise TransportClosedError(f"Socket receive failed: {e}") from e

            if not chunk:
                self.close()
                raise TransportClosedError("Connection closed by remote peer")

            self._rx_buffer.extend(chunk)

    def close(self) -> None:
        """Closes the underlying socket connection."""
        if not self.is_closed:
            self.is_closed = True
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass


class BridgeTransportServer:
    """Listens strictly on loopback (127.0.0.1) for incoming worker connections."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        if host != "127.0.0.1":
            raise ValueError("BridgeTransportServer must bind strictly to 127.0.0.1")

        self.host = host
        self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_sock.bind((self.host, port))
        self._server_sock.listen(5)
        self.port: int = self._server_sock.getsockname()[1]
        self.is_closed = False

    def accept(self, timeout: Optional[float] = 10.0) -> FrameTransport:
        """Accepts a client connection and returns a FrameTransport."""
        if self.is_closed:
            raise TransportClosedError("Server is closed")

        if timeout is not None:
            self._server_sock.settimeout(timeout)
        else:
            self._server_sock.settimeout(None)

        try:
            client_sock, client_addr = self._server_sock.accept()
        except (socket.timeout, TimeoutError) as e:
            raise TransportTimeoutError(f"Server accept timed out after {timeout}s") from e
        except OSError as e:
            if self.is_closed:
                raise TransportClosedError("Server closed while waiting for connection") from e
            raise TransportError(f"Server accept failed: {e}") from e

        return FrameTransport(client_sock)

    def close(self) -> None:
        """Closes listening server socket."""
        if not self.is_closed:
            self.is_closed = True
            try:
                self._server_sock.close()
            except OSError:
                pass


class BridgeTransportClient:
    """Connects to a local BridgeTransportServer on loopback (127.0.0.1)."""

    @classmethod
    def connect(
        cls,
        port: int,
        host: str = "127.0.0.1",
        timeout: float = 5.0,
    ) -> FrameTransport:
        """Establishes an IPC transport connection to the specified local port."""
        if host != "127.0.0.1":
            raise ValueError("BridgeTransportClient must connect strictly to 127.0.0.1")

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        try:
            sock.connect((host, port))
        except (socket.timeout, TimeoutError) as e:
            sock.close()
            raise TransportTimeoutError(f"Connection to {host}:{port} timed out after {timeout}s") from e
        except OSError as e:
            sock.close()
            raise TransportClosedError(f"Failed to connect to {host}:{port}: {e}") from e

        return FrameTransport(sock)
