"""A mail server small enough to read: STARTTLS or TLS, a password or XOAUTH2,
one refused address. It speaks the protocol on a socket, so the client under
test is the real one."""

from __future__ import annotations

import base64
import datetime
import email
import email.policy
import ipaddress
import socketserver
import ssl
import threading
from email.message import EmailMessage
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

USER, PASSWORD, TOKEN = "prahari@example.com", "mail-Passw0rd", "token-123"
REFUSED = "nobody@example.com"


def certificate(folder: Path) -> tuple[ssl.SSLContext, str]:
    """A server context for ``localhost``, and the PEM a client has to trust."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    (folder / "server.pem").write_bytes(pem + private)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "server.pem")
    return context, pem.decode()


class MailServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, context: ssl.SSLContext, *, implicit: bool = False, auth: str = "password") -> None:
        super().__init__(("127.0.0.1", 0), _Session)
        self.context, self.implicit, self.auth = context, implicit, auth
        self.inbox: list[tuple[list[str], EmailMessage]] = []
        self.greetings: list[str] = []
        self.down = False
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def handle_error(self, request, client_address) -> None:  # noqa: ANN001 - a client hanging up is part of the tests
        pass


class _Session(socketserver.BaseRequestHandler):
    server: MailServer

    def handle(self) -> None:
        sock = self.request
        if self.server.implicit:
            sock = self.server.context.wrap_socket(sock, server_side=True)
        secure, signed_in = self.server.implicit, self.server.auth == "none"
        to: list[str] = []
        stream = sock.makefile("rwb")

        def say(line: str) -> None:
            stream.write(line.encode() + b"\r\n")
            stream.flush()

        if self.server.down:
            say("421 closed for maintenance")
            return
        say("220 ready")
        while line := stream.readline().decode().rstrip("\r\n"):
            verb = line.split(" ")[0].upper()
            if verb == "EHLO":
                self.server.greetings.append(line[5:])
                offers = ["localhost"] + ([] if secure else ["STARTTLS"])
                if self.server.auth != "none" and secure:
                    offers.append("AUTH XOAUTH2" if self.server.auth == "oauth2" else "AUTH PLAIN")
                for n, offer in enumerate(offers):
                    say(f"250{'-' if n < len(offers) - 1 else ' '}{offer}")
            elif verb == "STARTTLS":
                say("220 go")
                sock = self.server.context.wrap_socket(sock, server_side=True)
                stream, secure = sock.makefile("rwb"), True
            elif verb == "AUTH":
                given = base64.b64decode(line.split(" ")[2]).decode()
                if self.server.auth == "oauth2":
                    signed_in = given == f"user={USER}\x01auth=Bearer {TOKEN}\x01\x01"
                    if not signed_in:
                        say("334 " + base64.b64encode(b'{"status":"401"}').decode())
                        stream.readline()
                else:
                    signed_in = given == f"\0{USER}\0{PASSWORD}"
                say("235 welcome" if signed_in else "535 5.7.8 wrong user name or password")
            elif verb == "MAIL":
                to = []
                say("250 ok" if signed_in else "530 5.7.0 sign in first")
            elif verb == "RCPT":
                address = line.split("<")[1].split(">")[0]
                if address == REFUSED:
                    say("550 5.1.1 no such mailbox")
                else:
                    to.append(address)
                    say("250 ok")
            elif verb == "DATA":
                say("354 go")
                body = b""
                while (part := stream.readline()) != b".\r\n":
                    body += part[1:] if part.startswith(b"..") else part
                self.server.inbox.append((to, email.message_from_bytes(body, policy=email.policy.default)))  # type: ignore[arg-type]
                say("250 taken")
            elif verb == "QUIT":
                say("221 bye")
                return
            else:
                say("250 ok")
