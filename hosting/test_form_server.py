import http.client
import os
import socket
import tempfile
import smtplib
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

import form_server


class FormTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = form_server.FormServer(("127.0.0.1", 0), form_server.Handler)
        cls.server.config = {"CAPTCHA_SERVER_KEY": "test"}
        cls.server.allowed_origins = {"https://green-crown.ru", "https://www.green-crown.ru"}
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        with self.server.rate_lock:
            self.server.last_sent.clear()
            self.server.captcha_failed.clear()
            self.server.inflight.clear()
        self.fields = {
            "FormName": "Тестовая форма", "FormMethod": "phone",
            "FormContact": "+7 (999) 123-45-67", "form_time": str(int(time.time() * 1000)),
            "website": "", "smart-token": "test",
        }

    def post(self, fields=None, origin="https://green-crown.ru", ip="192.0.2.1", path="/send.php"):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        headers = {"Content-Type": "application/x-www-form-urlencoded", "X-Real-IP": ip}
        if origin is not None:
            headers["Origin"] = origin
        conn.request("POST", path, urlencode(self.fields if fields is None else fields), headers)
        result = conn.getresponse()
        status, location = result.status, result.getheader("Location")
        result.read()
        conn.close()
        return status, location

    @patch.object(form_server, "send_mail")
    @patch.object(form_server, "check_captcha", return_value=True)
    def test_three_contact_methods_and_limit(self, captcha, mail):
        for number, (method, contact, label) in enumerate((
            ("phone", "+7 (999) 123-45-67", "Телефон"),
            ("whatsapp", "89991234567", "WhatsApp"),
            ("telegram", "@example", "Telegram"),
        ), 1):
            fields = self.fields | {"FormMethod": method, "FormContact": contact}
            self.assertEqual(self.post(fields, ip=f"192.0.2.{number}"), (303, "/zayavka-otpravlena/"))
            self.assertEqual(mail.call_args.args[0][label], contact)
            self.assertEqual(self.post(fields, ip=f"192.0.2.{number}")[0], 429)
        self.assertEqual(mail.call_count, 3)

    @patch.object(form_server, "send_mail")
    @patch.object(form_server, "check_captcha", return_value=True)
    def test_invalid_requests(self, captcha, mail):
        for changes in ({"website": "spam"}, {"form_time": "0"}, {"form_time": "bad"},
                        {"FormMethod": "email"}, {"FormMethod": "telegram", "FormContact": "@!"},
                        {"FormContact": "invalid"}, {"smart-token": ""}, {"FormName": "Заявка\nТест"},
                        {"FormName": "\x00Заявка"}, {"FormContact": "+7 999\n1234567"},
                        {"extra": "unexpected"}):
            self.assertEqual(self.post(self.fields | changes)[0], 400)
        for origin in (None, "https://green-crown.ru.evil.test", "http://green-crown.ru"):
            self.assertEqual(self.post(origin=origin)[0], 403)
        self.assertEqual(self.post(path="/other")[0], 404)
        self.assertEqual(self.post(ip="invalid")[0], 400)
        captcha.assert_not_called()
        mail.assert_not_called()

    @patch.object(form_server, "send_mail")
    @patch.object(form_server, "check_captcha", return_value=False)
    def test_bad_captcha_cooldown(self, captcha, mail):
        self.assertEqual(self.post()[0], 403)
        self.assertEqual(self.post()[0], 429)
        self.assertEqual(self.post(ip="192.0.2.2")[0], 403)
        with self.server.rate_lock:
            self.server.captcha_failed["192.0.2.1"] -= 3
        self.assertEqual(self.post()[0], 403)
        self.assertEqual(captcha.call_count, 3)
        mail.assert_not_called()

    @patch.object(form_server, "send_mail", side_effect=OSError())
    @patch.object(form_server, "check_captcha", return_value=True)
    def test_smtp_failure_allows_retry(self, captcha, mail):
        self.assertEqual(self.post()[0], 503)
        self.assertEqual(self.post()[0], 503)
        self.assertEqual(mail.call_count, 2)

    @patch.object(form_server, "send_mail")
    @patch.object(form_server, "check_captcha", side_effect=OSError())
    def test_captcha_unavailable(self, captcha, mail):
        self.assertEqual(self.post()[0], 503)
        mail.assert_not_called()

    @patch.object(form_server, "send_mail")
    def test_concurrent_same_ip_is_limited(self, mail):
        started = threading.Event()
        release = threading.Event()
        results = []

        def wait_for_captcha(token, secret):
            started.set()
            release.wait(timeout=3)
            return True

        with patch.object(form_server, "check_captcha", side_effect=wait_for_captcha):
            worker = threading.Thread(target=lambda: results.append(self.post()))
            worker.start()
            try:
                self.assertTrue(started.wait(timeout=2))
                self.assertEqual(self.post()[0], 429)
            finally:
                release.set()
                worker.join(timeout=3)
        self.assertEqual(results, [(303, "/zayavka-otpravlena/")])
        mail.assert_called_once()

    @patch.object(form_server.smtplib, "SMTP_SSL")
    def test_smtp_implicit_tls_and_names(self, smtp_class):
        smtp = smtp_class.return_value
        smtp.send_message.return_value = {}
        config = {"MAIL_TO_ADDRESS": "to@example.invalid", "MAIL_FROM_ADDRESS": "from@example.invalid",
                  "MAIL_TO_NAME": "Получатель", "MAIL_FROM_NAME": "Green Crown", "SMTP_HOST": "example.invalid",
                  "SMTP_PORT": "465", "SMTP_USERNAME": "test", "SMTP_PASSWORD": "test"}
        form_server.send_mail({"Форма": "Тест"}, config)
        smtp_class.assert_called_once()
        self.assertEqual(smtp_class.call_args.args, ("example.invalid", 465))
        message = smtp.send_message.call_args.args[0]
        self.assertIn("Green Crown", message["From"])
        self.assertIn("Получатель", message["To"])
        self.assertEqual(smtp.send_message.call_args.kwargs["to_addrs"], ["to@example.invalid"])


class UnixSocketTest(unittest.TestCase):
    @patch.object(form_server, "send_mail")
    @patch.object(form_server, "check_captcha", return_value=True)
    def test_socket_mode_and_client_address(self, captcha, mail):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "form.sock")
            server = form_server.UnixFormServer(path, form_server.Handler)
            server.config = {"CAPTCHA_SERVER_KEY": "test"}
            server.allowed_origins = {"https://green-crown.ru"}
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                self.assertEqual(os.stat(path).st_mode & 0o777, 0o660)
                data = urlencode({"FormName": "Тест", "FormMethod": "telegram", "FormContact": "example",
                                  "form_time": str(int(time.time() * 1000)), "website": "", "smart-token": "test"})
                def request(include_ip):
                    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    sock.settimeout(3)
                    sock.connect(path)
                    header = "X-Real-IP: 192.0.2.3\r\n" if include_ip else ""
                    request = (f"POST /send.php HTTP/1.0\r\nHost: localhost\r\n"
                               f"Origin: https://green-crown.ru\r\n{header}"
                               f"Content-Type: application/x-www-form-urlencoded\r\n"
                               f"Content-Length: {len(data)}\r\n\r\n{data}")
                    sock.sendall(request.encode("ascii"))
                    response = sock.recv(4096)
                    sock.close()
                    return response.split(b"\r\n", 1)[0]
                self.assertIn(b" 400 ", request(False))
                self.assertIn(b" 303 ", request(True))
                mail.assert_called_once()
            finally:
                server.shutdown()
                server.server_close()
                thread.join()
            self.assertFalse(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
