# File: backend/tests/test_users_api.py
# Purpose: Tests for profile, bank, T&C, KYC
# Version: 1.0.0

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import users as users_api
from backend.auth import jwt_handler
from backend.middleware import rate_limit as rl


class FakeResp:
    def __init__(self, data): self.data = data

class FakeQuery:
    def __init__(self, t):
        self._t=t; self._mode=None; self._payload=None; self._eq={}
        self._order_key=None; self._order_desc=False
    def select(self,*_): self._mode="select"; return self
    def insert(self,p): self._mode="insert"; self._payload=p; return self
    def update(self,p): self._mode="update"; self._payload=p; return self
    def eq(self,k,v): self._eq[k]=v; return self
    def order(self,k,desc=False): self._order_key=k; self._order_desc=desc; return self
    def limit(self,_): return self
    def execute(self):
        if self._mode=="select":
            rows=[r for r in self._t.rows if all(r.get(k)==v for k,v in self._eq.items())]
            if self._order_key:
                rows.sort(key=lambda r: r.get(self._order_key,""), reverse=self._order_desc)
            return FakeResp(rows)
        if self._mode=="insert":
            row=dict(self._payload); row.setdefault("id", f"id-{len(self._t.rows)+1}")
            self._t.rows.append(row); return FakeResp([row])
        if self._mode=="update":
            updated=[]
            for r in self._t.rows:
                if all(r.get(k)==v for k,v in self._eq.items()):
                    r.update(self._payload); updated.append(r)
            return FakeResp(updated)
        return FakeResp([])

class FakeTable:
    def __init__(self): self.rows=[]
    def select(self,*a): return FakeQuery(self).select(*a)
    def insert(self,p): return FakeQuery(self).insert(p)
    def update(self,p): return FakeQuery(self).update(p)

class FakeSupabase:
    def __init__(self):
        self.tables={"users":FakeTable(),"kyc_documents":FakeTable()}
    def table(self,n): return self.tables[n]


UID="11111111-1111-1111-1111-111111111111"

@pytest.fixture
def client(monkeypatch):
    rl.reset_buckets()
    app=FastAPI(); app.include_router(users_api.router)
    sb=FakeSupabase(); app.dependency_overrides[users_api.get_supabase]=lambda:sb
    async def fake_audit(**kw): return {"ok":True}
    monkeypatch.setattr(users_api.audit_logger,"log_action",fake_audit)
    return TestClient(app), sb

def _tok(uid=UID):
    return jwt_handler.create_access_token(uid,"a@b.com")["token"]
def _auth(uid=UID):
    return {"Authorization": f"Bearer {_tok(uid)}"}


def test_me_full_ok(client):
    c,sb=client
    sb.tables["users"].rows.append({"id":UID,"email":"a@b.com","full_name":"A","trust_score":50})
    r=c.get("/api/users/me/full",headers=_auth())
    assert r.status_code==200
    assert r.json()["user"]["email"]=="a@b.com"

def test_me_full_404(client):
    c,_=client
    r=c.get("/api/users/me/full",headers=_auth())
    assert r.status_code==404

def test_update_profile(client):
    c,sb=client
    sb.tables["users"].rows.append({"id":UID,"email":"a@b.com"})
    r=c.put("/api/users/me",json={"full_name":"New Name"},headers=_auth())
    assert r.status_code==200
    assert sb.tables["users"].rows[0]["full_name"]=="New Name"

def test_update_profile_empty(client):
    c,_=client
    r=c.put("/api/users/me",json={},headers=_auth())
    assert r.status_code==400

def test_accept_terms(client):
    c,sb=client
    sb.tables["users"].rows.append({"id":UID,"email":"a@b.com"})
    r=c.post("/api/users/me/accept-terms",json={"version":"1.0.0"},headers=_auth())
    assert r.status_code==200
    assert sb.tables["users"].rows[0]["accepted_terms_version"]=="1.0.0"

def test_update_bank(client):
    c,sb=client
    sb.tables["users"].rows.append({"id":UID,"email":"a@b.com"})
    r=c.put("/api/users/me/bank",json={
        "bank_name":"Meezan","bank_account_holder":"Ali","bank_account_number":"1234567890"
    },headers=_auth())
    assert r.status_code==200
    assert sb.tables["users"].rows[0]["bank_name"]=="Meezan"
    assert sb.tables["users"].rows[0]["bank_verified"] is False

def test_submit_kyc_ok(client):
    c,sb=client
    sb.tables["users"].rows.append({"id":UID,"email":"a@b.com"})
    r=c.post("/api/users/me/kyc",json={
        "doc_type":"cnic_front",
        "file_url":"https://example.com/x.pdf",
        "file_sha256":"a"*64,
    },headers=_auth())
    assert r.status_code==201
    assert sb.tables["kyc_documents"].rows[0]["doc_type"]=="cnic_front"

def test_submit_kyc_bad_type(client):
    c,sb=client
    sb.tables["users"].rows.append({"id":UID,"email":"a@b.com"})
    r=c.post("/api/users/me/kyc",json={
        "doc_type":"bogus",
        "file_url":"https://example.com/x.pdf",
        "file_sha256":"a"*64,
    },headers=_auth())
    assert r.status_code==422

def test_submit_kyc_bad_sha(client):
    c,sb=client
    sb.tables["users"].rows.append({"id":UID,"email":"a@b.com"})
    r=c.post("/api/users/me/kyc",json={
        "doc_type":"passport",
        "file_url":"https://example.com/x.pdf",
        "file_sha256":"short",
    },headers=_auth())
    assert r.status_code==422