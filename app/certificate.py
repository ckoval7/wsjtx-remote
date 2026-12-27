# SPDX-FileCopyrightText: 2026 Corey Koval
# SPDX-License-Identifier: MIT
"""Makes the helper's own HTTPS certificate.

A public certificate needs a public web address, which a PC at home doesn't have. So the
helper is its own certificate authority, and each phone is told to trust it once. The
authority can only vouch for home network addresses, so even a stolen key could not
be used to pose as a real website.
"""
import datetime
import ipaddress
import os
import socket
import ssl

PRIVATE_NETWORKS = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
                    "100.64.0.0/10", "127.0.0.0/8")
AUTHORITY_CERTIFICATE, AUTHORITY_KEY, SERVER = "authority.crt", "authority-key.pem", "server.pem"


def server_context(folder, address):
    """Return an SSL context for this PC's address. Needs the cryptography package."""
    if not any(ipaddress.ip_address(address) in ipaddress.ip_network(network)
               for network in PRIVATE_NETWORKS):
        raise ValueError(f"{address} is not a home network address")
    folder.mkdir(exist_ok=True)
    authority, key = load_authority(folder)
    # Keep the certificate while it fits: a phone that accepted it without trusting the
    # authority would be warned again about a new one.
    if not still_good(folder / SERVER, authority, address):
        write_private(folder / SERVER, make_server(authority, key, address))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / SERVER)
    return context


def load_authority(folder):
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    if not (folder / AUTHORITY_CERTIFICATE).exists() or not (folder / AUTHORITY_KEY).exists():
        make_authority(folder)
    return (x509.load_pem_x509_certificate((folder / AUTHORITY_CERTIFICATE).read_bytes()),
            serialization.load_pem_private_key((folder / AUTHORITY_KEY).read_bytes(), None))


def make_authority(folder):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,
                                         f"WSJT-X Remote on {socket.gethostname()}"[:64])])
    allowed = [x509.IPAddress(ipaddress.ip_network(network)) for network in PRIVATE_NETWORKS]
    allowed += [x509.DNSName("local"), x509.DNSName("localhost")]
    certificate = (
        start(name, name, key.public_key(), days=3650)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(key_usage(key_cert_sign=True, crl_sign=True), critical=True)
        .add_extension(x509.NameConstraints(allowed, None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256()))
    write_private(folder / AUTHORITY_KEY, private_pem(key))
    (folder / AUTHORITY_CERTIFICATE).write_bytes(
        certificate.public_bytes(serialization.Encoding.PEM))


def still_good(path, authority, address):
    """Whether the server certificate at path fits this authority and address for a month yet."""
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature

    try:
        server = x509.load_pem_x509_certificate(path.read_bytes())
        server.verify_directly_issued_by(authority)
        names = server.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except (OSError, ValueError, InvalidSignature, x509.ExtensionNotFound):
        return False
    month_ahead = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)
    return (ipaddress.ip_address(address) in names.get_values_for_type(x509.IPAddress)
            and server.not_valid_after_utc > month_ahead)


def make_server(authority, authority_key, address):
    """Return the server's private key and certificate as PEM."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    addresses = sorted({address, "127.0.0.1"})
    names = [x509.IPAddress(ipaddress.ip_address(each)) for each in addresses]
    names.append(x509.DNSName("localhost"))
    authority_id = authority.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value
    certificate = (
        start(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "WSJT-X Remote")]),
              authority.subject, key.public_key(), days=397)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(key_usage(digital_signature=True), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(authority_id),
                       critical=False)
        .sign(authority_key, hashes.SHA256()))
    return private_pem(key) + certificate.public_bytes(serialization.Encoding.PEM)


def start(subject, issuer, public_key, days):
    from cryptography import x509

    now = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
            .public_key(public_key).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))  # the phone's clock may differ
            .not_valid_after(now + datetime.timedelta(days=days)))


def key_usage(**wanted):
    from cryptography import x509

    names = ("digital_signature", "content_commitment", "key_encipherment", "data_encipherment",
             "key_agreement", "key_cert_sign", "crl_sign", "encipher_only", "decipher_only")
    return x509.KeyUsage(**{name: wanted.get(name, False) for name in names})


def private_pem(key):
    from cryptography.hazmat.primitives import serialization

    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def write_private(path, data):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
        file.write(data)
