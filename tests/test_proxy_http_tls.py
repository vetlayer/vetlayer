"""The HTTP relay in front of a server that is reached over TLS: the certificate is checked, and
the names in it are compared with the upstream address."""

import datetime
import ipaddress
import os
import ssl

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from http_proxy_support import OK, always, ask, command, post, server


@pytest.fixture
def certificate(tmp_path):
    """A certificate for 127.0.0.1 made for this test, and its key, in one file."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "bike shop test")])
    now = datetime.datetime.now(datetime.UTC)
    day = datetime.timedelta(days=1)
    made = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - day)
        .not_valid_after(now + day)
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
        .sign(key, hashes.SHA256())
    )
    path = tmp_path / "bikeshop.pem"
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    path.write_bytes(private + made.public_bytes(serialization.Encoding.PEM))
    return path


@pytest.mark.parametrize(
    ("trusted", "host", "status"),
    [(True, "127.0.0.1", 200), (False, "127.0.0.1", 502), (True, "localhost", 502)],
)
def test_only_a_server_with_a_good_certificate_gets_the_request(
    tmp_path, certificate, trusted, host, status
):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certificate)
    env = {name: value for name, value in os.environ.items() if not name.startswith("SSL_CERT_")}
    if trusted:
        env["SSL_CERT_FILE"] = str(certificate)
    with server(always(OK), tls) as upstream:
        url = f"https://{host}:{upstream.port}/mcp"
        with command(url, tmp_path / "recorded", env=env) as proxy:
            answer = ask(proxy.port, post("/mcp", "Authorization: Bearer rider"))
            proxy.stop()
            assert proxy.quiet
    assert answer.status == status
    assert [seen.target for seen in upstream.requests] == (["/mcp"] if status == 200 else [])
