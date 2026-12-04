"""PH2.6 service and request-contract tests using real SQLAlchemy SQLite fixtures.

AST loading deliberately avoids importing app database settings or making network
connections. PostgreSQL row locks, migration and parallel saves require Gate G.
"""
import ast
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from typing import List
from unittest import TestCase, main
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator, ValidationError
from sqlalchemy import Boolean, Column, Date, ForeignKey, Integer, Numeric, String, UniqueConstraint, create_engine, event
from sqlalchemy.orm import Session, declarative_base
from modules.finance.budget_policy import *

BASE = Path(__file__).resolve().parents[1]
Base = declarative_base()
class TransactionType:
    EXPENSE='EXPENSE'; INCOME='INCOME'; TRANSFER='TRANSFER'
class User(Base):
    __tablename__='users'
    id=Column(Integer,primary_key=True)
    budget_policy_revision=Column(Integer,nullable=False,default=0)
class Category(Base):
    __tablename__='categories'
    id=Column(Integer,primary_key=True)
    user_id=Column(Integer,ForeignKey('users.id'),nullable=True)
    name=Column(String); type=Column(String); is_system=Column(Boolean,default=False)
class Budget(Base):
    __tablename__='budgets'
    __table_args__=(UniqueConstraint('user_id','category_id','month'),)
    id=Column(Integer,primary_key=True)
    user_id=Column(Integer,ForeignKey('users.id'))
    category_id=Column(Integer,ForeignKey('categories.id',ondelete='RESTRICT'))
    month=Column(String); limit_amount=Column(Numeric(14,2))
    is_enabled=Column(Boolean,default=True); rollover_enabled=Column(Boolean,default=False)
class BudgetPolicyMetadata(Base):
    __tablename__='budget_policy_metadata'
    id=Column(Integer,primary_key=True); activation_month=Column(String)
class Transaction(Base):
    __tablename__='transactions'
    id=Column(Integer,primary_key=True); user_id=Column(Integer)
    category_id=Column(Integer); date=Column(Date); type=Column(String); amount=Column(Numeric(14,2)); income_period=Column(String)


def load_service():
    env=dict(globals())
    root=ast.parse((BASE/'modules/finance/schemas.py').read_text(encoding='utf-8-sig'))
    names={'BudgetChange','BudgetCreate','BudgetBulkSave','BudgetResponse','BudgetStatusResponse','BudgetEditorResponse'}
    exec(compile(ast.Module(body=[n for n in root.body if isinstance(n,ast.ClassDef) and n.name in names],type_ignores=[]),'budget-schemas','exec'),env)
    root=ast.parse((BASE/'modules/finance/budget_service.py').read_text(encoding='utf-8-sig'))
    root.body=[n for n in root.body if not (isinstance(n,ast.ImportFrom) and n.module in ('modules.finance.models','modules.finance.schemas','modules.users.models'))]
    exec(compile(root,'budget-service','exec'),env)
    env['current_budget_month']=lambda:'2026-11'
    return env


class BudgetServiceTests(TestCase):
    def setUp(self):
        self.engine=create_engine('sqlite:///:memory:')
        @event.listens_for(self.engine,'connect')
        def fk(dbapi, _): dbapi.execute('PRAGMA foreign_keys=ON')
        Base.metadata.create_all(self.engine)
        self.db=Session(self.engine)
        self.env=load_service()
        self.read=self.env['read_budget_editor']; self.save=self.env['save_budget_changes']; self.change=self.env['BudgetChange']
        self.db.add_all([User(id=1),User(id=2),BudgetPolicyMetadata(id=1,activation_month='2026-11')]);self.db.flush()
        self.db.add_all([Category(id=1,user_id=1,name='Food',type='EXPENSE'),Category(id=2,user_id=2,name='Private',type='EXPENSE'),Category(id=3,name='System',type='EXPENSE',is_system=True),Category(id=4,user_id=1,name='Salary',type='INCOME')]);self.db.flush()
        self.db.add_all([Budget(id=1,user_id=1,category_id=1,month='2026-08',limit_amount=D('5000')),Budget(id=2,user_id=2,category_id=2,month='2026-10',limit_amount=D('9000')),Budget(id=3,user_id=2,category_id=3,month='2026-11',limit_amount=D('8000'))]);self.db.commit()
    def tearDown(self): self.db.close();self.engine.dispose()
    def c(self,cid=1,amount='5000',enabled=True,rollover=False): return self.change(category_id=cid,limit_amount=amount,is_enabled=enabled,rollover_enabled=rollover)
    def apply(self,*changes,month='2026-11',revision='0'): return self.save(self.db,1,month,revision,changes)
    def test_read_inheritance_no_write_and_isolation(self):
        before=self.db.query(Budget).count()
        r=self.read(self.db,1,'2026-11');self.assertEqual(r.revision,'0');self.assertEqual([1],[b.category_id for b in r.configs]);self.assertEqual(r.configs[0].id,1);self.assertEqual(r.configs[0].source_month,'2026-08')
        self.assertFalse(self.read(self.db,1,'2026-09').configs)
        self.assertFalse(self.read(self.db,1,'2026-08').editable)
        self.assertEqual(self.db.query(Budget).count(),before);self.assertFalse(self.db.new);self.assertFalse(self.db.dirty)
    def test_atomic_save_and_revision(self):
        r=self.apply(self.c(amount='6000'),self.c(3,'1000'));self.assertEqual(r.revision,'1');self.assertEqual(len(r.configs),2)
        with self.assertRaises(HTTPException) as e:self.apply(self.c(amount='9000'))
        self.assertEqual(e.exception.status_code,409);self.assertEqual(self.read(self.db,1,'2026-11').configs[0].limit_amount,D('6000'))
    def test_noop_inherited(self):
        r=self.apply(self.c());self.assertEqual(r.revision,'0');self.assertEqual(self.db.query(Budget).count(),3)
    def test_invalid_batch_is_atomic(self):
        for cid in (2,4,999):
            with self.assertRaises(HTTPException):self.apply(self.c(amount='7000'),self.c(cid,'100'))
            self.assertEqual(self.read(self.db,1,'2026-11').revision,'0');self.assertEqual(self.db.query(Budget).count(),3)
    def test_duplicate_rejected(self):
        with self.assertRaises(HTTPException):self.apply(self.c(amount='6000'),self.c(amount='7000'))
        self.assertEqual(self.db.query(Budget).count(),3)
    def test_closed_month_rejected(self):
        with self.assertRaises(HTTPException) as e:self.apply(self.c(amount='6000'),month='2026-10')
        self.assertEqual(e.exception.status_code,409)
    def test_disable_and_reenable(self):
        r=self.apply(self.c(amount='0',enabled=False));self.assertFalse(r.statuses);self.assertEqual(r.configs[0].effective_limit_amount,D('0'));self.assertEqual(self.db.query(Budget).filter_by(user_id=1,month='2026-11').one().limit_amount,D('5000'))
        r=self.apply(self.c(amount='2000',rollover=True),month='2026-12',revision='1');self.assertEqual(r.configs[0].rollover_amount,D('0'));self.assertEqual(r.configs[0].effective_limit_amount,D('2000'))
    def test_dated_expenses_only_and_backdated_correction(self):
        self.apply(self.c(rollover=True))
        self.db.add_all([Transaction(user_id=1,category_id=1,date=date(2026,11,30),type='EXPENSE',amount=D('4000')),Transaction(user_id=1,category_id=1,date=date(2026,12,1),type='EXPENSE',amount=D('4500')),Transaction(user_id=1,category_id=1,date=date(2026,11,30),type='INCOME',amount=D('10000'),income_period='2026-12'),Transaction(user_id=2,category_id=1,date=date(2026,11,30),type='EXPENSE',amount=D('1000')),Transaction(user_id=1,category_id=1,date=date(2026,11,30),type='TRANSFER',amount=D('900'))]);self.db.commit()
        r=self.read(self.db,1,'2026-12').statuses[0];self.assertEqual((r.limit_amount,r.spent_amount,r.rollover_amount),(D('6000'),D('4500'),D('1000')))
        tx=self.db.query(Transaction).filter_by(user_id=1,type='EXPENSE',date=date(2026,11,30)).one();tx.amount=D('4100');self.db.commit()
        r=self.read(self.db,1,'2027-01').statuses[0];self.assertEqual(r.rollover_amount,D('1400'));self.assertEqual(r.base_limit_amount,D('5000'));self.assertTrue(r.projected)
        self.db.delete(tx);self.db.commit();self.assertEqual(self.read(self.db,1,'2026-12').statuses[0].rollover_amount,D('5000'))
    def test_scheduled_override_preserved(self):
        self.apply(self.c(amount='7000'),month='2027-01');self.apply(self.c(amount='6000'),revision='1')
        self.assertEqual(self.read(self.db,1,'2026-12').configs[0].limit_amount,D('6000'));self.assertEqual(self.read(self.db,1,'2027-01').configs[0].limit_amount,D('7000'))
    def test_flush_failure_rolls_back_all_changes(self):
        with patch.object(self.db,'flush',side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError):self.apply(self.c(amount='6000'),self.c(3,'1000'))
        self.assertEqual(self.db.query(Budget).count(),3);self.assertEqual(self.read(self.db,1,'2026-11').revision,'0')
    def test_validation(self):
        for amount in ('0','-1','1.001','NaN','Infinity','1000000000000'):
            with self.assertRaises(ValidationError):self.c(amount=amount)
        with self.assertRaises(ValidationError):self.c(amount='0',enabled=False,rollover=True)
        with self.assertRaises(ValidationError):self.env['BudgetCreate'](category_id=1,month='2026-11',limit_amount='5000')
    def test_missing_metadata_fails_closed(self):
        self.db.query(BudgetPolicyMetadata).delete();self.db.commit()
        with self.assertRaises(HTTPException) as e:self.read(self.db,1,'2026-11')
        self.assertEqual(e.exception.status_code,503)

if __name__=='__main__':main()
