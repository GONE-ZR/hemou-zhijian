"""生成自签名 TLS 证书（开发 / 内网使用）。

依赖：pip install cryptography
用法：
    python scripts/make_self_signed_cert.py --host 192.168.1.10 --out certs
    python scripts/make_self_signed_cert.py --host localhost --host 127.0.0.1

生成后把 certs/server.crt / server.key 填进 config.json：
    "server": {"tls": {"enabled": true, "cert": "certs/server.crt", "key": "certs/server.key"}}
"""
import argparse
import contextlib
import datetime
import ipaddress
import os

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def main():
    ap = argparse.ArgumentParser(description='生成自签名证书')
    ap.add_argument('--host', action='append', default=None,
                    help='域名或 IP，可重复；默认 localhost + 127.0.0.1')
    ap.add_argument('--out', default='certs', help='输出目录')
    ap.add_argument('--days', type=int, default=825, help='有效天数')
    args = ap.parse_args()

    hosts = args.host or ['localhost', '127.0.0.1']
    san = []
    for host in hosts:
        try:
            san.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            san.append(x509.DNSName(host))

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hosts[0])])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=args.days))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .sign(key, hashes.SHA256())
    )

    os.makedirs(args.out, exist_ok=True)
    cert_path = os.path.join(args.out, 'server.crt')
    key_path = os.path.join(args.out, 'server.key')
    with open(cert_path, 'wb') as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(key_path, 'wb') as f:
        f.write(key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        ))
    with contextlib.suppress(OSError):
        os.chmod(key_path, 0o600)

    print(f'证书：{cert_path}')
    print(f'私钥：{key_path}')
    print(f'有效期：{args.days} 天；SAN：{", ".join(hosts)}')
    cert_json = cert_path.replace('\\', '/')
    key_json = key_path.replace('\\', '/')
    print('\nconfig.json 片段：')
    print('"server": {"tls": {"enabled": true, '
          f'"cert": "{cert_json}", "key": "{key_json}"}}}}')


if __name__ == '__main__':
    main()
