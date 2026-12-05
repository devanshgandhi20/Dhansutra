"""PH2.7A isolated SQL/route tests. No app import, credentials, external service or DB.

Run via the guarded D1 runner. Tests use actual candidate service and extracted
schema/endpoint/CSRF functions, a synthetic SQLite ledger and mocked auth.
"""
import ast
import importlib.util
import pathlib
import socket
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from typing import List

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Column, Date, DateTime, Integer, MetaData, String, Table, create_engine, event, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

ROOT = pathlib.Path(__file__).resolve().parents[1]
# Refuse any outbound sockets even if a future test accidentally attempts one.
def blocked(*args, **kwargs):
    raise AssertionError('Network forbidden in PH2.7A isolated tests')
socket.create_connection = blocked
socket.socket.connect = blocked
socket.socket.connect_ex = blocked

spec = importlib.util.spec_from_file_location('isolated_description_service', ROOT / 'modules/finance/description_suggestions.py')
service = importlib.util.module_from_spec(spec)
spec.loader.exec_module(service)
find_description_suggestions = service.find_description_suggestions


def extract(path, names, namespace):
    tree = ast.parse((ROOT / path).read_text(encoding='utf-8-sig'))
    nodes = [n for n in tree.body if getattr(n, 'name', None) in names or
             isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names for t in n.targets)]
    if len(nodes) != len(names):
        raise AssertionError('Missing exact test extraction nodes')
    exec(compile(ast.Module(body=nodes, type_ignores=[]), '<isolated-extract>', 'exec'), namespace)

extract('modules/finance/schemas.py', {'DescriptionSuggestionsRequest', 'DescriptionSuggestionsResponse'}, globals())
metadata = MetaData()
table = Table('transactions', metadata, Column('id', Integer, primary_key=True),
              Column('user_id', Integer, nullable=False, index=True), Column('description', String(255)),
              Column('date', Date, nullable=False), Column('created_at', DateTime, nullable=False),
              Column('source', String(50)), Column('source_id', String(255)))
Transaction = SimpleNamespace(__table__=table)
User = SimpleNamespace
engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
metadata.create_all(engine)


def get_db():
    with Session(engine) as db:
        yield db


def get_current_user(request: Request):
    # Intentionally mocked identity; real JWT/session integration deferred to Gate E.
    identity = request.headers.get('x-test-owner')
    if identity not in ('1', '2'):
        raise HTTPException(401, 'Unauthorized')
    return User(id=int(identity))


router = APIRouter(prefix='/api/finance')
app = FastAPI()
extract('modules/finance/router.py', {'get_description_suggestions'}, globals())
extract('main.py', {'UNSAFE_METHODS', 'csrf_protection'}, globals())
app.include_router(router)
URL = '/api/finance/transactions/description-suggestions'
HEADERS = {'X-Requested-With': 'XMLHttpRequest', 'x-test-owner': '1'}


class DescriptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        values = []
        def add(desc, user=1, year=2026, source='MANUAL'):
            values.append(dict(id=len(values)+1, user_id=user, description=desc, date=date(year, 1, 1),
                               created_at=datetime(year, 1, 1), source=source, source_id='synthetic-'+str(len(values))))
        add('  Swiggy  ', year=2020); add('SWIGGY', year=2021, source='GMAIL')
        add('Swiggy Instamart'); add('swiggy instamart'); add('Swiggy Instamart')
        add('Dinner Swiggy'); add('Dinner Swiggy'); add('Dinner Swiggy'); add('Dinner Swiggy')
        add('Swiggy Dinner', year=2024); add('Swiggy Dinner', year=2025)
        add('Old Merchant', year=2010, source='CSV'); add('Other private merchant', user=2)
        add('50%_off ! \\'); add('50xxoff'); add('Literal _'); add('Literal X')
        add('!! literal'); add('x literal'); add('<img src=x onerror=alert(1)>')
        add('Z', year=2010); add('zebra', year=2011, source='GMAIL'); add('ZEBRA', year=2012);
        add('A z suffix'); add('Z confidential', user=2); add('Zen', year=2013);
        add(None); add(' \t\r\n\u00a0'); add('a'); add('Same Recency A'); add('Same Recency B')
        for i in range(15): add('Bounded '+str(i))
        with engine.begin() as conn: conn.execute(table.insert(), values)
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close(); engine.dispose()

    def find(self, query, limit=10, user=1):
        with Session(engine) as db:
            return find_description_suggestions(db, table, user, query, limit)

    def test_rank_case_dedupe_and_old_exact(self):
        self.assertEqual(self.find('swiggy'), ['SWIGGY', 'Swiggy Instamart', 'Swiggy Dinner', 'Dinner Swiggy'])
        self.assertEqual(self.find('  old merchant  '), ['Old Merchant'])

    def test_literal_special_characters(self):
        self.assertEqual(self.find('%_'), ['50%_off ! \\'])
        self.assertEqual(self.find('!!'), ['!! literal'])
        self.assertEqual(self.find('! \\'), ['50%_off ! \\'])
        self.assertEqual(self.find('literal _'), ['Literal _'])
        self.assertEqual(self.find("' OR 1=1 --"), [])

    def test_owner_and_sources(self):
        self.assertEqual(self.find('private'), [])
        self.assertEqual(self.find('private', user=2), ['Other private merchant'])
        self.assertEqual(self.find('old merchant'), ['Old Merchant'])

    def test_empty_short_limit_and_tie(self):
        self.assertEqual(len(self.find('')), 8)
        self.assertEqual(len(self.find('bounded')), 10)
        self.assertEqual(len(self.find('bounded', 2)), 2)
        self.assertEqual(self.find('a')[0], 'a')
        self.assertEqual(self.find('same recency'), ['Same Recency B', 'Same Recency A'])
        self.assertNotIn('', self.find(''))

    def test_single_character_full_history_rank_and_owner(self):
        self.assertEqual(self.find('z'), ['Z', 'ZEBRA', 'Zen', 'A z suffix'])
        self.assertEqual(self.find(' Z ', 2), ['Z', 'ZEBRA'])
        self.assertEqual(self.find('z', user=2), ['Z confidential'])
        self.assertEqual(self.find('~'), [])
        self.assertEqual(len(self.find('b')), 10)
        self.assertEqual(self.find('b', 2), ['Bounded 14', 'Bounded 13'])

    def test_single_character_literal_wildcards_and_api(self):
        self.assertEqual(self.find('%'), ['50%_off ! \\'])
        self.assertEqual(set(self.find('_')), {'50%_off ! \\', 'Literal _'})
        self.assertEqual(set(self.find('!')), {'50%_off ! \\', '!! literal'})
        r = self.client.post(URL, headers=HEADERS, json={'query':'z', 'limit':2})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {'suggestions':['Z', 'ZEBRA']})
        self.assertEqual(r.headers['cache-control'], 'no-store')
        self.assertEqual(self.client.post(URL, headers={'X-Requested-With':'XMLHttpRequest'}, json={'query':'z'}).status_code,401)
        self.assertEqual(self.client.post(URL, headers={'x-test-owner':'1'}, json={'query':'z'}).status_code,403)
        compiled = service.description_statement(table, 1, '%', 10, dialect='postgresql').compile(dialect=postgresql.dialect())
        self.assertIn('%!%%', compiled.params.values())
        self.assertIn('ESCAPE', str(compiled))

    def test_real_sqlite_select_only(self):
        statements = []
        def listener(conn, cursor, stmt, params, context, executemany):
            statements.append(stmt)
        with engine.connect() as conn:
            before = conn.execute(select(table)).all()
        event.listen(engine, 'before_cursor_execute', listener)
        try: self.find('z')
        finally: event.remove(engine, 'before_cursor_execute', listener)
        self.assertEqual(len(statements), 1)
        self.assertTrue(statements[0].lstrip().upper().startswith('SELECT'))
        with engine.connect() as conn:
            self.assertEqual(conn.execute(select(table)).all(), before)

    def test_postgresql_compilation(self):
        stmt = service.description_statement(table, 1, '%_', 10, dialect='postgresql')
        compiled = stmt.compile(dialect=postgresql.dialect())
        self.assertIn('btrim', str(compiled)); self.assertIn('ESCAPE', str(compiled))
        self.assertIn('%!%!_%', compiled.params.values())
        self.assertIn(1, compiled.params.values())

    def test_api_contract_and_no_store(self):
        r = self.client.post(URL, headers=HEADERS, json={'query':'swiggy', 'limit':2})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {'suggestions':['SWIGGY', 'Swiggy Instamart']})
        self.assertEqual(r.headers['cache-control'], 'no-store')
        self.assertEqual(self.client.post(URL, headers={**HEADERS,'x-test-owner':'2'},json={'query':'swiggy'}).json(), {'suggestions':[]})

    def test_api_auth_and_actual_csrf_function(self):
        self.assertEqual(self.client.post(URL, headers={'X-Requested-With':'XMLHttpRequest'}, json={'query':'sw'}).status_code,401)
        self.assertEqual(self.client.post(URL, headers={'x-test-owner':'1'}, json={'query':'sw'}).status_code,403)
        self.assertEqual(self.client.post(URL, headers={**HEADERS,'Sec-Fetch-Site':'cross-site'},json={'query':'sw'}).status_code,403)
        self.assertEqual(self.client.post(URL, headers={**HEADERS,'Sec-Fetch-Site':'same-site'},json={'query':'sw'}).status_code,403)

    def test_api_validation(self):
        for bad in ({'query':'x'*256}, {'query':'x','limit':11}, {'query':'x','limit':True}, {'query':'x','limit':0},
                    {'query':'x','user_id':2}, {'query':'x\0y'}, {'query':7}, {'query':None}, {}):
            self.assertEqual(self.client.post(URL, headers=HEADERS,json=bad).status_code,422)


if __name__ == '__main__':
    unittest.main(verbosity=2)
