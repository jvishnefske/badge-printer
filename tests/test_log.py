"""WebFormLogger posts entries from a worker thread and falls back to a file."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from conftest import wait_until
from log import WebFormLogger, WebWorkerThread


@pytest.fixture
def form_server():
    received = []
    reply = {"body": b"ok"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            received.append({k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()})
            self.send_response(200)
            self.send_header("content-length", str(len(reply["body"])))
            self.end_headers()
            self.wfile.write(reply["body"])

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/exec", received, reply
    server.shutdown()
    server.server_close()


def log_and_wait(application, logger, entry):
    results, fallback_errors = [], []
    logger.logComplete.connect(lambda ok, error: results.append((ok, error)))
    logger.fallbackError.connect(fallback_errors.append)
    logger.logEntry(entry)
    wait_until(application, lambda: results and not logger.threads)
    return results, fallback_errors


def test_entry_is_sent_with_timestamps(application, form_server, tmp_path):
    url, received, _reply = form_server
    logger = WebFormLogger(url, str(tmp_path / "log.txt"))
    results, errors = log_and_wait(application, logger, {"First name": "Ada"})
    assert results == [(True, None)]
    assert errors == []
    sent = received[0]
    assert sent["First name"] == "Ada"
    assert sent["timestamp"].isdigit()
    assert len(sent["hr-timestamp"]) == len("2026-12-27 00:00:00")
    assert not (tmp_path / "log.txt").exists()


def test_existing_timestamp_is_kept(application, form_server, tmp_path):
    url, received, _reply = form_server
    logger = WebFormLogger(url, str(tmp_path / "log.txt"))
    log_and_wait(application, logger, {"timestamp": 5})
    assert received[0] == {"timestamp": "5"}


def test_rejected_entry_goes_to_the_fallback_file(application, form_server, tmp_path, capsys):
    url, _received, reply = form_server
    reply["body"] = b"quota exceeded"
    fallback = tmp_path / "log.txt"
    logger = WebFormLogger(url, str(fallback))
    results, errors = log_and_wait(application, logger, {"b": "2", "a": "1", "timestamp": 7})
    assert results == [(False, "Exception: Unknown submission error")]
    assert errors == []
    assert fallback.read_text() == json.dumps({"a": "1", "b": "2", "timestamp": 7}, sort_keys=True) + "\n"
    assert "quota exceeded" in capsys.readouterr().out


def test_unreachable_server_goes_to_the_fallback_file(application, tmp_path):
    fallback = tmp_path / "log.txt"
    logger = WebFormLogger("http://127.0.0.1:9/exec", str(fallback))
    results, _errors = log_and_wait(application, logger, {"timestamp": 1})
    assert results[0][0] is False
    assert results[0][1].startswith("Exception: ")
    assert json.loads(fallback.read_text()) == {"timestamp": 1}


def test_fallback_write_failure_is_reported(application, tmp_path, capsys):
    logger = WebFormLogger("http://127.0.0.1:9/exec", str(tmp_path))
    results, errors = log_and_wait(application, logger, {"timestamp": 1})
    assert results[0][0] is False
    assert len(errors) == 1
    assert isinstance(errors[0], OSError)
    assert "Failed to write to fallback log!" in capsys.readouterr().out


# QThread.run executes outside Python's threading module, where coverage.py can't
# trace it, so the worker's logic is also run directly on this thread.


def test_worker_marks_an_accepted_entry_ok(form_server, tmp_path):
    url, received, _reply = form_server
    worker = WebWorkerThread(url, {"First name": "Ada"}, str(tmp_path / "log.txt"))
    worker.run()
    assert worker.submissionState == "ok"
    assert worker.error is None
    assert received == [{"First name": "Ada"}]


def test_worker_writes_a_rejected_entry_to_the_fallback(form_server, tmp_path):
    url, _received, reply = form_server
    reply["body"] = b"nope"
    fallback = tmp_path / "log.txt"
    worker = WebWorkerThread(url, {"a": 1}, str(fallback))
    worker.run()
    assert worker.submissionState == "fail"
    assert worker.error == "Exception: Unknown submission error"
    assert fallback.read_text() == '{"a": 1}\n'
    assert worker.fallbackError is None


def test_worker_keeps_the_fallback_error(tmp_path):
    worker = WebWorkerThread("http://127.0.0.1:9/exec", {"a": 1}, str(tmp_path))
    worker.run()
    assert worker.submissionState == "fail"
    assert isinstance(worker.fallbackError, OSError)
