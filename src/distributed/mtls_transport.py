"""Mutual TLS (mTLS) transport layer encrypting 24-byte AEO binary frames across distributed nodes."""

from __future__ import annotations

from pathlib import Path
import socket
import ssl
import threading
from typing import Callable, Optional, Tuple

from src.bridge.protocol import BridgeFrame
from src.bridge.transport import FrameTransport, TransportError


def create_server_ssl_context(
    ca_cert_path: Path | str,
    server_cert_path: Path | str,
    server_key_path: Path | str,
) -> ssl.SSLContext:
    """Configures server SSL context enforcing TLS 1.2+ and mandatory client certificate validation."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cafile=str(ca_cert_path))
    ctx.load_cert_chain(certfile=str(server_cert_path), keyfile=str(server_key_path))
    return ctx


def create_client_ssl_context(
    ca_cert_path: Path | str,
    client_cert_path: Path | str,
    client_key_path: Path | str,
) -> ssl.SSLContext:
    """Configures client SSL context verifying server identity and presenting client certificate."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cafile=str(ca_cert_path))
    ctx.load_cert_chain(certfile=str(client_cert_path), keyfile=str(client_key_path))
    return ctx


class MTLSServer:
    """Multi-node control-plane listener accepting authenticated mTLS worker connections."""

    def __init__(
        self,
        host: str,
        port: int,
        ssl_context: ssl.SSLContext,
        on_client_connected: Optional[Callable[[FrameTransport, ssl.SSLSocket], None]] = None,
    ):
        self.host = host
        self.port = port
        self.ssl_context = ssl_context
        self.on_client_connected = on_client_connected
        self._server_sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._is_running = False

    @property
    def bound_port(self) -> int:
        if self._server_sock:
            return self._server_sock.getsockname()[1]
        return self.port

    def start(self) -> None:
        """Binds and starts accepting connections in a background thread."""
        self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_sock.bind((self.host, self.port))
        self._server_sock.listen(128)
        self._is_running = True

        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def _accept_loop(self) -> None:
        while self._is_running and self._server_sock:
            try:
                raw_conn, addr = self._server_sock.accept()
                tls_conn = self.ssl_context.wrap_socket(raw_conn, server_side=True)
                transport = FrameTransport(tls_conn)
                if self.on_client_connected:
                    threading.Thread(
                        target=self.on_client_connected,
                        args=(transport, tls_conn),
                        daemon=True,
                    ).start()
            except (OSError, ssl.SSLError):
                if not self._is_running:
                    break

    def stop(self) -> None:
        """Shuts down server listener."""
        self._is_running = False
        if self._server_sock:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None


class MTLSClient:
    """Worker node client establishing an encrypted mutual TLS session with control plane."""

    def __init__(self, host: str, port: int, ssl_context: ssl.SSLContext, server_hostname: str = "127.0.0.1"):
        self.host = host
        self.port = port
        self.ssl_context = ssl_context
        self.server_hostname = server_hostname
        self.transport: Optional[FrameTransport] = None
        self._tls_sock: Optional[ssl.SSLSocket] = None

    def connect(self, timeout: float = 5.0) -> FrameTransport:
        """Connects to server and completes mutual TLS handshake."""
        raw_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        raw_sock.settimeout(timeout)
        raw_sock.connect((self.host, self.port))

        self._tls_sock = self.ssl_context.wrap_socket(
            raw_sock,
            server_hostname=self.server_hostname,
        )
        self.transport = FrameTransport(self._tls_sock)
        return self.transport

    def close(self) -> None:
        """Closes TLS transport."""
        if self.transport:
            self.transport.close()
            self.transport = None
        if self._tls_sock:
            try:
                self._tls_sock.close()
            except OSError:
                pass
            self._tls_sock = None
