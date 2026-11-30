"""Cryptographic helper generating valid x509 CA, server, and client certificates for mTLS."""

from __future__ import annotations

import datetime
import ipaddress
from pathlib import Path
from typing import Tuple

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def generate_mtls_test_certs(output_dir: Path | str) -> Tuple[Path, Path, Path, Path, Path]:
    """Generates a CA, server cert/key, and client cert/key in output_dir.

    Returns:
        (ca_cert_path, server_cert_path, server_key_path, client_cert_path, client_key_path)
    """
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    ca_cert_path = out / "ca.crt"
    server_cert_path = out / "server.crt"
    server_key_path = out / "server.key"
    client_cert_path = out / "client.crt"
    client_key_path = out / "client.key"

    # 1. Generate CA key & cert
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048, backend=default_backend())
    ca_name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "AEO Test Cluster CA"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Autonomous Engineering Orchestrator"),
    ])
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256(), default_backend())
    )

    ca_cert_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))

    # 2. Generate Server key & cert (signed by CA)
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048, backend=default_backend())
    server_name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1"),
    ])
    server_cert = (
        x509.CertificateBuilder()
        .subject_name(server_name)
        .issuer_name(ca_name)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(
            x509.SubjectAlternativeName([
                x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                x509.DNSName("localhost"),
            ]),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256(), default_backend())
    )

    server_key_path.write_bytes(
        server_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    server_cert_path.write_bytes(server_cert.public_bytes(serialization.Encoding.PEM))

    # 3. Generate Client key & cert (signed by CA)
    client_key = rsa.generate_private_key(public_exponent=65537, key_size=2048, backend=default_backend())
    client_name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "AEO Worker Node Client"),
    ])
    client_cert = (
        x509.CertificateBuilder()
        .subject_name(client_name)
        .issuer_name(ca_name)
        .public_key(client_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365))
        .sign(ca_key, hashes.SHA256(), default_backend())
    )

    client_key_path.write_bytes(
        client_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    client_cert_path.write_bytes(client_cert.public_bytes(serialization.Encoding.PEM))

    return ca_cert_path, server_cert_path, server_key_path, client_cert_path, client_key_path
