"""Certificates for the test machines, made for one test run (S9).

The authority stands in for Let's Encrypt. It also signs the certificate that shows a
request came through the owner's own Cloudflare zone (N5).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


@dataclass(frozen=True)
class Certificate:
    """Example: authority("test").sign("zone").save(folder, "zone")"""

    key: ec.EllipticCurvePrivateKey
    signed: x509.Certificate

    @property
    def pem(self) -> str:
        return self.signed.public_bytes(serialization.Encoding.PEM).decode()

    def sign(self, name: str) -> "Certificate":
        return _new_certificate(name, signer=self)

    def save(self, folder: Path, name: str) -> None:
        private = self.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        (folder / f"{name}.key").write_bytes(private)
        (folder / f"{name}.crt").write_text(self.pem)


def authority(name: str, days: int = 365) -> Certificate:
    return _new_certificate(name, signer=None, days=days)


def _allowed_use(is_authority: bool) -> x509.KeyUsage:
    """Python 3.14 refuses an authority that does not say it may sign certificates."""
    return x509.KeyUsage(
        digital_signature=not is_authority,
        key_cert_sign=is_authority,
        crl_sign=is_authority,
        content_commitment=False,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        encipher_only=False,
        decipher_only=False,
    )


def _new_certificate(
    name: str, signer: Certificate | None, days: int = 365
) -> Certificate:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    # The clock of a restored test machine can be behind for a moment.
    start = datetime.now(UTC) - timedelta(days=1)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(signer.signed.subject if signer else subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=days))
        .add_extension(x509.BasicConstraints(signer is None, None), critical=True)
    )
    signing_key = signer.key if signer else key
    # Python refuses a certificate that does not name the key that signed it.
    own_name = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    signed_by = x509.AuthorityKeyIdentifier.from_issuer_public_key(
        signing_key.public_key()
    )
    builder = builder.add_extension(own_name, critical=False)
    builder = builder.add_extension(signed_by, critical=False)
    builder = builder.add_extension(_allowed_use(signer is None), critical=True)
    return Certificate(key, builder.sign(signing_key, hashes.SHA256()))
