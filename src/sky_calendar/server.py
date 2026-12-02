from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import sqlite3
from urllib.parse import urlparse
from secrets import compare_digest

from .contracts import TelescopeSessionReader, Rejected, decode, encode, identifier, words
from .portal import SESSION_LOOKUP, SESSION_EXPOSURE_ENABLED

SESSION_PUBLISH, SESSION_REVERT, EXPOSURE_PATH = '/api/releases', '/api/rollbacks', '/api/exposures'


class Credentials:
    def __init__(self, operator, readers):
        self.key = operator
        self.staff = readers

    @classmethod
    def from_environment(cls):
        key = os.environ.get('SERVICE_ADMIN_KEY', '')
        entries = decode(os.environ.get('SERVICE_ACCOUNTS') or '{}')
        if not isinstance(entries, dict):
            raise ValueError('SERVICE_ACCOUNTS must hold a credential map')
        staff = []
        for session_token, account in entries.items():
            if not session_token or not session_token.isascii() or session_token == key or not isinstance(account, dict):
                raise ValueError('invalid reader credentials')
            staff.append((session_token, TelescopeSessionReader(identifier(account.get('subject'), 'subject'), words(account.get('roles', []), 'roles'))))
        if not key.isascii():
            raise ValueError('operator credentials must be ASCII')
        return cls(key, tuple(staff))

    def user(self, headers):
        entries = headers.get_all('Authorization', [])
        if not entries:
            return TelescopeSessionReader()
        scheme, _, session_token = entries[0].partition(' ')
        if len(entries) == 1 and scheme.casefold() == 'bearer' and session_token and session_token.isascii():
            if self.key and compare_digest(self.key, session_token):
                return TelescopeSessionReader('catalog-publisher', ('public',), True)
            for key, person in self.staff:
                if compare_digest(session_token, key):
                    return person
        raise Rejected('invalid-token', 'Bearer credentials did not match', HTTPStatus.UNAUTHORIZED)


def routes():
    writer = [SESSION_PUBLISH, SESSION_REVERT]
    if SESSION_EXPOSURE_ENABLED:
        writer += [EXPOSURE_PATH]
    return {'GET': ['/healthz', '/routes'], 'POST': [SESSION_LOOKUP, *writer]}


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, engine, access, **kwargs):
        self.engine, self.access = engine, access
        super().__init__(*args, **kwargs)

    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def session_request_body(self):
        lengths = self.headers.get_all('Content-Length', [])
        if len(lengths) != 1 or self.headers.get('Transfer-Encoding'):
            raise Rejected('body-length-required', 'Provide one explicit message length', 411)
        session_number = lengths[0]
        if not session_number.isascii() or not session_number.isdecimal():
            raise Rejected('invalid-body-length', 'Use an unsigned byte count', 400)
        size = int(session_number)
        if not 0 < size <= 2_097_152:
            raise Rejected('body-too-large', 'Catalog requests are limited to 2 MiB', 413)
        if self.headers.get_content_type() != 'application/json':
            raise Rejected('json-required', 'Only application/json is supported', 415)
        data = self.rfile.read(size)
        try:
            if len(data) != size:
                raise ValueError('short message')
            return decode(data.decode())
        except Rejected:
            raise
        except (ValueError, RecursionError) as invalid:
            raise Rejected('invalid-json', 'Request must be one complete UTF-8 JSON value', 400) from invalid

    def render(self, document, status):
        session_response = encode(document).encode()
        self.send_response_only(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(session_response)))
        self.end_headers()
        self.wfile.write(session_response)

    def session_response(self, actions):
        uri = urlparse(self.path).path
        try:
            action = actions.get(uri)
            if action is None:
                raise Rejected('unknown-route', 'No handler is registered for this path', 404)
            actor = self.access.user(self.headers)
            self.render(action(actor), 200)
        except Rejected as denied:
            self.render(dict(error=denied.code, message=str(denied)), denied.status)
        except TimeoutError:
            self.render(dict(error='request-timeout', message='The request took too long'), 408)
        except sqlite3.OperationalError as failure:
            if failure.sqlite_errorcode not in {sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_BUSY}:
                raise
            self.render(dict(error='database-busy', message='Retry with the previous operation identifier'), 503)

    def do_GET(self):
        self.session_response({'/healthz': lambda _: self.engine.health(), '/routes': lambda _: {'routes': routes()}})

    def do_POST(self):
        actions = {SESSION_LOOKUP: lambda reader: self.engine.search(self.session_request_body(), reader)}
        mutations = {SESSION_PUBLISH: self.engine.session_registry.publish, SESSION_REVERT: self.engine.session_registry.rollback}
        if SESSION_EXPOSURE_ENABLED:
            mutations[EXPOSURE_PATH] = self.engine.session_registry.exposure
        for resource, command in mutations.items():
            actions[resource] = partial(self.mutate, command)
        self.session_response(actions)

    def mutate(self, command, session_principal):
        if not session_principal.administrator:
            raise Rejected('operator-required', 'Operator access is needed to change the ledger', 403)
        return command(self.session_request_body())


def make_server(portal, host='127.0.0.1', port=0, credentials=None):
    access = Credentials.from_environment() if credentials is None else credentials
    transport = partial(Handler, engine=portal, access=access)
    return ThreadingHTTPServer((host, port), transport)
