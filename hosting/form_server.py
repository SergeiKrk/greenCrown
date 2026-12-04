#!/usr/bin/env python3
"""Local form endpoint for the ann2 deployment of green-crown.ru."""
import html
import ipaddress
import http.client
import json
import logging
import os
import re
import signal
import socket
import socketserver
import smtplib
import ssl
import threading
import time
import unicodedata
from email.message import EmailMessage
from email.utils import formataddr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

MAX_BODY = 10_000
REQUIRED_ENV = (
    "CAPTCHA_SERVER_KEY",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "MAIL_FROM_ADDRESS",
    "MAIL_TO_ADDRESS",
)
CAPTCHA_URL = "https://smartcaptcha.yandexcloud.net/validate"


def check_captcha(token, secret):
    body = urlencode({"secret": secret, "token": token}).encode()
    request = Request(CAPTCHA_URL, data=body, method="POST")
    with urlopen(request, timeout=5) as response:
        result = json.load(response)
        return isinstance(result, dict) and result.get("status") == "ok"


def send_mail(form, config):
    recipients = [config["MAIL_TO_ADDRESS"].strip()]
    if not recipients or any(not item or "\n" in item or "\r" in item for item in recipients):
        raise ValueError("Invalid recipient configuration")
    message = EmailMessage()
    message["Subject"] = "Green Crown - заявка"
    message["From"] = formataddr((config.get("MAIL_FROM_NAME", ""), config["MAIL_FROM_ADDRESS"]))
    message["To"] = formataddr((config.get("MAIL_TO_NAME", ""), recipients[0]))
    message.set_content("\n".join(f"{name}: {value}" for name, value in form.items()))
    tls_mode = config.get("SMTP_TLS_MODE", "implicit")
    if tls_mode not in {"implicit", "starttls"}:
        raise ValueError("Invalid SMTP_TLS_MODE")
    context = ssl.create_default_context()
    if tls_mode == "implicit":
        smtp = smtplib.SMTP_SSL(
            config["SMTP_HOST"], int(config["SMTP_PORT"]), timeout=10, context=context
        )
    else:
        smtp = smtplib.SMTP(config["SMTP_HOST"], int(config["SMTP_PORT"]), timeout=10)
        try:
            code, _ = smtp.ehlo()
            if code != 250:
                raise smtplib.SMTPHeloError(code, "EHLO failed before STARTTLS")
            smtp.starttls(context=context)
            code, _ = smtp.ehlo()
            if code != 250:
                raise smtplib.SMTPHeloError(code, "EHLO failed after STARTTLS")
        except BaseException:
            smtp.close()
            raise
    try:
        smtp.login(config["SMTP_USERNAME"], config["SMTP_PASSWORD"])
        # A disconnect during DATA, or partial recipient rejection, leaves
        # delivery ambiguous. Retrying may send a duplicate to some recipients.
        refused = smtp.send_message(message, to_addrs=recipients)
        if refused:
            raise RuntimeError("SMTP rejected at least one recipient")
    finally:
        try:
            smtp.quit()
        except (OSError, smtplib.SMTPException):
            smtp.close()


class FormServer(ThreadingHTTPServer):
    daemon_threads = False

    def __init__(self, *args):
        super().__init__(*args)
        self.slots = threading.BoundedSemaphore(8)
        self.rate_lock = threading.Lock()
        self.last_sent = {}
        self.captcha_failed = {}
        self.inflight = set()

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(10)
        return connection, address

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class UnixFormServer(FormServer):
    address_family = socket.AF_UNIX

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.socket_identity = os.lstat(self.server_address)
        os.chmod(self.server_address, 0o660)
        self.server_name = "localhost"
        self.server_port = 0

    def server_close(self):
        super().server_close()
        if not hasattr(self, "socket_identity"):
            return
        try:
            current = os.lstat(self.server_address)
            if (current.st_dev, current.st_ino) == (self.socket_identity.st_dev, self.socket_identity.st_ino):
                os.unlink(self.server_address)
        except FileNotFoundError:
            pass


class Handler(BaseHTTPRequestHandler):
    server_version = "FormServer"

    def log_message(self, format, *args):
        # Request paths and form contents are deliberately not logged.
        pass

    def respond(self, status, message):
        body = (
            "<!doctype html><html lang='ru'><meta charset='utf-8'>"
            "<title>Отправка заявки</title><body><p>"
            + html.escape(message)
            + "</p><p><a href='/'>На главную</a></p></body></html>"
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/send.php":
            self.respond(404, "Страница не найдена.")
            return
        if any(len(self.headers.get_all(header, [])) > 1 for header in ("Origin", "Content-Length", "Content-Type")) or self.headers.get("Transfer-Encoding"):
            self.respond(400, "Не удалось прочитать заявку.")
            return
        origin = self.headers.get("Origin")
        if origin not in self.server.allowed_origins:
            self.respond(403, "Не удалось проверить источник запроса.")
            return
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self.respond(415, "Неверный формат заявки.")
            return
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.respond(400, "Не удалось прочитать заявку.")
            return
        if size <= 0 or size > MAX_BODY:
            self.respond(413, "Заявка слишком большая.")
            return
        try:
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError("Incomplete request body")
            fields = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=16)
            if set(fields) != {"FormName", "FormMethod", "FormContact", "form_time", "website", "smart-token"}:
                raise ValueError("Unexpected fields")
            def field(name, limit):
                values = fields.get(name, [])
                if len(values) != 1 or len(values[0]) > limit:
                    raise ValueError("Invalid field")
                if name in {"FormName", "FormContact"} and any(
                    unicodedata.category(char) == "Cc" for char in values[0]
                ):
                    raise ValueError("Control character in field")
                return values[0].strip()
            token = field("smart-token", 4096)
            if not token:
                raise ValueError("Invalid fields")
            name = field("FormName", 200)
            method = field("FormMethod", 20)
            contact = field("FormContact", 100)
            honeypot = field("website", 200)
            timestamp = int(field("form_time", 20))
            elapsed = int(time.time() * 1000) - timestamp
            if honeypot or elapsed < -60000 or elapsed > 86400000 or not name:
                raise ValueError("Invalid fields")
            if method in {"phone", "whatsapp"}:
                if not re.fullmatch(r"(?:\+7|8)[0-9 ()\-]{10,}", contact):
                    raise ValueError("Invalid contact")
            elif method == "telegram":
                if not re.fullmatch(r"@?[a-zA-Z0-9_]{4,32}", contact):
                    raise ValueError("Invalid contact")
            else:
                raise ValueError("Invalid method")
            labels = {"phone": "Телефон", "whatsapp": "WhatsApp", "telegram": "Telegram"}
            form = {"Форма": name, labels[method]: contact}
        except (UnicodeError, ValueError, OSError, http.client.HTTPException):
            self.respond(400, "Проверьте поля формы и капчу и повторите отправку.")
            return
        # The loopback-only service relies on Caddy overwriting X-Real-IP.
        try:
            client_header = self.headers.get("X-Real-IP")
            if not client_header and not isinstance(self.server, UnixFormServer):
                client_header = self.client_address[0]
            client_ip = str(ipaddress.ip_address(client_header or ""))
        except ValueError:
            self.respond(400, "Не удалось определить адрес клиента.")
            return
        with self.server.rate_lock:
            now = time.monotonic()
            self.server.last_sent = {ip: sent for ip, sent in self.server.last_sent.items() if now - sent < 10}
            self.server.captcha_failed = {ip: failed for ip, failed in self.server.captcha_failed.items() if now - failed < 2}
            if (client_ip in self.server.inflight or client_ip in self.server.last_sent
                    or client_ip in self.server.captcha_failed):
                self.respond(429, "Слишком много запросов. Попробуйте позже.")
                return
            self.server.inflight.add(client_ip)
        try:
            try:
                if not check_captcha(token, self.server.config["CAPTCHA_SERVER_KEY"]):
                    with self.server.rate_lock:
                        self.server.captcha_failed[client_ip] = time.monotonic()
                    self.respond(403, "Проверка капчи не пройдена. Попробуйте снова.")
                    return
            except (URLError, OSError, ValueError, http.client.HTTPException):
                with self.server.rate_lock:
                    self.server.captcha_failed[client_ip] = time.monotonic()
                logging.warning("Captcha validation failed")
                self.respond(503, "Проверка временно недоступна. Попробуйте позже.")
                return
            try:
                send_mail(form, self.server.config)
            except (OSError, ValueError, smtplib.SMTPException, RuntimeError):
                logging.warning("SMTP delivery failed")
                self.respond(503, "Не удалось отправить заявку. Попробуйте позже.")
                return
            with self.server.rate_lock:
                self.server.last_sent[client_ip] = time.monotonic()
        finally:
            with self.server.rate_lock:
                self.server.inflight.discard(client_ip)
        self.send_response(303)
        self.send_header("Location", "/zayavka-otpravlena/")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()



def main():
    missing = [name for name in REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        raise SystemExit("Missing configuration: " + ", ".join(missing))
    tls_mode = os.environ.get("SMTP_TLS_MODE", "implicit")
    if tls_mode not in {"implicit", "starttls"}:
        raise SystemExit("SMTP_TLS_MODE must be implicit or starttls")
    socket_path = os.environ.get("FORM_UNIX_SOCKET")
    if socket_path:
        server = UnixFormServer(socket_path, Handler)
    else:
        server = FormServer(("127.0.0.1", 18091), Handler)
    server.config = {name: os.environ[name] for name in REQUIRED_ENV}
    server.config["SMTP_TLS_MODE"] = tls_mode
    server.config["MAIL_FROM_NAME"] = os.environ.get("MAIL_FROM_NAME", "")
    server.config["MAIL_TO_NAME"] = os.environ.get("MAIL_TO_NAME", "")
    server.allowed_origins = {"https://green-crown.ru", "https://www.green-crown.ru"}
    configured_origins = os.environ.get("FORM_ALLOWED_ORIGINS", "")
    for origin in filter(None, (value.strip() for value in configured_origins.split(","))):
        try:
            parts = urlsplit(origin)
            port = parts.port
        except ValueError:
            raise SystemExit("Invalid FORM_ALLOWED_ORIGINS value")
        if (parts.scheme != "http" or parts.hostname not in {"localhost", "127.0.0.1", "::1"}
                or not port or parts.username or parts.password or parts.path or parts.query or parts.fragment):
            raise SystemExit("Invalid FORM_ALLOWED_ORIGINS value")
        server.allowed_origins.add(origin)

    def stop_server(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop_server)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
