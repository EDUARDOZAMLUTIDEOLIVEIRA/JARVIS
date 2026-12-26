"""Gera certificado TLS autoassinado opcional para ativar wss:// na rede local.

Requer o pacote gratuito 'cryptography' instalado apenas quando for gerar o certificado:
    pip install cryptography
"""

from __future__ import annotations

import argparse
import datetime
import ipaddress
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera certificado TLS local para wss://.")
    parser.add_argument("--ip", action="append", default=["127.0.0.1"], help="IP do Notebook na LAN (pode repetir).")
    parser.add_argument("--out-dir", default=str(PROJECT_ROOT / "host" / "data" / "certs"))
    parser.add_argument("--days", type=int, default=365)
    args = parser.parse_args()

    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError as exc:
        raise SystemExit(
            "Para gerar certificados TLS locais, instale primeiro: pip install cryptography"
        ) from exc

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cert_path = out_dir / "host.crt"
    key_path = out_dir / "host.key"

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "JARVIS-Host-LAN")])

    san_items: list[x509.GeneralName] = [x509.DNSName("localhost")]
    for raw_ip in args.ip:
        san_items.append(x509.IPAddress(ipaddress.ip_address(raw_ip)))

    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=args.days))
        .add_extension(x509.SubjectAlternativeName(san_items), critical=False)
        .sign(key, hashes.SHA256())
    )

    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    print(f"Certificado gerado: {cert_path}")
    print(f"Chave privada gerada: {key_path}")
    print("No Host, ative tls_enabled = true. No PC Agent, copie apenas host.crt e aponte tls_ca_cert_path.")


if __name__ == "__main__":
    main()
